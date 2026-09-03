import os
import sys
from datetime import datetime
import numpy as np
import pandas as pd
import yfinance as yf
import warnings
warnings.filterwarnings("ignore")

from jsonutils import load_json, save_json

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
DATA_DIR = os.path.join(BASE_DIR, "data")

GLOBAL_FILE = os.path.join(CONFIG_DIR, "global.json")
ETF_FILE = os.path.join(CONFIG_DIR, "etf.json")
STRATEGIES_FILE = os.path.join(CONFIG_DIR, "strategies.json")

STATE_FILE = os.path.join(DATA_DIR, "state.json")
ACTIONS_FILE = os.path.join(DATA_DIR, "latest_actions.json")


def fetch_latest_data(exec_ticker: str, signal_ticker: str) -> pd.DataFrame:
    """Télécharge l'historique récent sur 6 mois pour calculer les signaux."""
    start_str = (pd.Timestamp.today() - pd.DateOffset(months=6)).strftime("%Y-%m-%d")
    df_exec = yf.download(exec_ticker, start=start_str, interval="1d", progress=False, auto_adjust=False)
    
    if exec_ticker == signal_ticker:
        df_sig = df_exec
    else:
        df_sig = yf.download(signal_ticker, start=start_str, interval="1d", progress=False, auto_adjust=False)
        
    if df_exec.empty or df_sig.empty:
        return pd.DataFrame()

    if isinstance(df_exec.columns, pd.MultiIndex):
        df_exec = df_exec.xs(exec_ticker, level=1, axis=1) if exec_ticker in df_exec.columns.levels[1] else df_exec.droplevel(1, axis=1)
    if isinstance(df_sig.columns, pd.MultiIndex):
        df_sig = df_sig.xs(signal_ticker, level=1, axis=1) if signal_ticker in df_sig.columns.levels[1] else df_sig.droplevel(1, axis=1)

    price = df_exec["Adj Close"] if "Adj Close" in df_exec.columns else df_exec["Close"]
    merged = pd.DataFrame({"Price": price, "Signal_Volume": df_sig["Volume"]}).dropna()
    merged["Pct_Change"] = merged["Price"].pct_change(fill_method=None).fillna(0)
    return merged


def init_or_load_state(global_cfg: dict, etf_cfg: dict) -> dict:
    """Charge l'état existant ou initialise un premier portefeuille équilibré."""
    if os.path.exists(STATE_FILE):
        return load_json(STATE_FILE)

    total_cap = global_cfg.get("initial_total_capital", 10000.0)
    state = {
        "version": "1.0.0",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_cash": total_cap,
        "portfolio_valuation": total_cap,
        "etfs": {}
    }

    for code, info in etf_cfg.get("etfs", {}).items():
        weight = info.get("target_weight", 0.25)
        alloc_cash = total_cap * weight
        state["etfs"][code] = {
            "shares_held": 0,
            "cash_allocated": alloc_cash,
            "buy_stage": 0,
            "days_in_cash": 0,
            "last_close_price": 0.0,
            "current_valuation": alloc_cash
        }

    save_json(STATE_FILE, state)
    return state


def run_daily_engine():
    global_cfg = load_json(GLOBAL_FILE, default={})
    etf_cfg = load_json(ETF_FILE, default={})
    strat_cfg = load_json(STRATEGIES_FILE, default={})

    if not strat_cfg.get("strategies"):
        print("[!] Le fichier config/strategies.json est manquant ou vide. Lance d'abord 'make strategies'.")
        sys.exit(1)

    state = init_or_load_state(global_cfg, etf_cfg)
    etfs = etf_cfg.get("etfs", {})
    strategies = strat_cfg.get("strategies", {})

    actions_report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "has_pending_orders": False,
        "summary": {
            "portfolio_total_value": 0.0,
            "total_cash_available": 0.0,
            "pending_actions_count": 0,
            "total_etfs_tracked": len(etfs)
        },
        "actions": []
    }

    total_portfolio_val = 0.0
    total_cash_val = 0.0

    print("\n" + "=" * 75)
    print(f"📡 ANALYSE PEA DU SOIR - {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("=" * 75)

    # Parcours systématique de TOUS les ETF déclarés dans config/etf.json
    for code, info in etfs.items():
        strat_info = strategies.get(code, {})
        strat_type = strat_info.get("strategy_type", info.get("strategy"))
        signal_proxy = strat_info.get("signal_proxy", code)
        params = strat_info.get("parameters", {})

        etf_state = state["etfs"].get(code, {
            "shares_held": 0, "cash_allocated": 0.0, "buy_stage": 0, "days_in_cash": 0
        })

        df = fetch_latest_data(code, signal_proxy)
        if df.empty:
            print(f"[!] Erreur de téléchargement des données de marché pour {code}")
            continue

        last_row = df.iloc[-1]
        last_price = float(last_row["Price"])
        last_vol = float(last_row["Signal_Volume"])

        shares_held = etf_state.get("shares_held", 0)
        cash_avail = etf_state.get("cash_allocated", 0.0)
        buy_stage = etf_state.get("buy_stage", 0)
        days_in_cash = etf_state.get("days_in_cash", 0)

        # Calcul Drawdown
        df["ATH"] = df["Price"].cummax()
        df["Drawdown"] = (df["Price"] - df["ATH"]) / df["ATH"]
        current_dd = float(df["Drawdown"].iloc[-1])

        # Initialisation par défaut : MAINTIEN (HOLD)
        signal = "⚪ MAINTIEN"
        action_type = "HOLD"
        shares_to_trade = 0
        reason = "Position stable. Aucun seuil déclencheur franchi."
        estimated_cost = 0.0

        # --- 1. STRATÉGIE BUY AND HOLD ---
        if strat_type == "buy_and_hold":
            if cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PASSATIF"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Cash disponible ({cash_avail:.2f} €) à réinvestir à 100 %."
            else:
                reason = "Position 100 % investie (Buy & Hold)."

        # --- 2. STRATÉGIE WALK-FORWARD CAC 40 ---
        elif strat_type == "walk_forward_volume_switch":
            train_start = pd.Timestamp.today() - pd.DateOffset(months=params.get("train_window_months", 2))
            train_df = df.loc[train_start:].iloc[:-1]

            low_r = params.get("low_vol_range", [2000, 30000, 2000])
            high_r = params.get("high_vol_range", [20000, 150000, 20000])
            
            best_ret = -np.inf
            best_low, best_high = low_r[0], high_r[0]
            
            for low in range(low_r[0], low_r[1] + 1, low_r[2]):
                for high in range(high_r[0], high_r[1] + 1, high_r[2]):
                    if low >= high:
                        continue
                    vols = train_df["Signal_Volume"].values
                    pos = np.where(vols < low, 0, np.where(vols > high, 1, 1))
                    strat_pos = np.roll(pos, 1)
                    strat_pos[0] = 1
                    ret = np.prod(1 + (strat_pos * train_df["Pct_Change"].values)) - 1
                    if ret > best_ret:
                        best_ret = ret
                        best_low, best_high = low, high

            if last_vol < best_low and shares_held > 0:
                signal = "🔴 VENTE TOTALE (CASH)"
                action_type = "SELL"
                shares_to_trade = shares_held
                estimated_cost = round(shares_held * last_price, 2)
                reason = f"Volume de clôture ({int(last_vol):,}) < Seuil bas ({best_low:,}). Sortie de protection."
            elif last_vol > best_high and cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT TOTAL"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Volume de clôture ({int(last_vol):,}) > Seuil haut ({best_high:,}). Rentrée en position."
            else:
                reason = f"Volume ({int(last_vol):,}) dans le tunnel neutre [{best_low:,} - {best_high:,}]."

        # --- 3. STRATÉGIE HYBRIDE (ATH / DRAWDOWN / PROXY) ---
        elif strat_type == "hybrid_ath_drawdown_volume_proxy":
            df["Vol_SMA"] = df["Signal_Volume"].rolling(window=params.get("vol_sma", 20)).mean()
            vol_sma = float(df["Vol_SMA"].iloc[-1])
            time_stop = params.get("time_stop", 15)
            cash_target = params.get("cash_target", 0.15)
            p1, p2, p3 = params.get("paliers", [-0.05, -0.10, -0.15])
            
            cur_val = (shares_held * last_price) + cash_avail

            # 1. Time Stop
            if cash_avail >= last_price and days_in_cash >= time_stop:
                shares_to_buy = int(cash_avail / last_price)
                signal = "🟢 ACHAT (TIME STOP)"
                action_type = "BUY"
                shares_to_trade = shares_to_buy
                estimated_cost = round(shares_to_buy * last_price, 2)
                reason = f"Time stop atteint ({days_in_cash} jours en cash >= {time_stop}j). Réinvestissement."
            # 2. Prise de bénéfices sur ATH
            elif current_dd >= -0.005 and cash_avail < (cur_val * 0.04) and last_vol < vol_sma:
                needed_cash = (cur_val * cash_target) - cash_avail
                shares_to_sell = int(needed_cash / last_price)
                if shares_to_sell > 0 and shares_to_sell <= shares_held:
                    signal = "🔴 ALLÉGEMENT SUR ATH"
                    action_type = "SELL"
                    shares_to_trade = shares_to_sell
                    estimated_cost = round(shares_to_sell * last_price, 2)
                    reason = f"ATH avec volume sous moyenne SMA ({int(last_vol):,} < {int(vol_sma):,}). Écrémage."
            # 3. Renforts Drawdown
            elif current_dd <= p3 and buy_stage < 3 and cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                signal = "🟢 ACHAT PALIER 3"
                action_type = "BUY"
                shares_to_trade = shares_to_buy
                estimated_cost = round(shares_to_buy * last_price, 2)
                reason = f"Drawdown sévère ({current_dd*100:.1f} % <= {p3*100:.1f} %). Injection 100 % cash restant."
            elif current_dd <= p2 and buy_stage < 2 and cash_avail >= last_price:
                shares_to_buy = int((cash_avail * 0.50) / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PALIER 2"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Correction ({current_dd*100:.1f} % <= {p2*100:.1f} %). Injection 50 % cash."
            elif current_dd <= p1 and buy_stage < 1 and cash_avail >= last_price:
                shares_to_buy = int((cash_avail * 0.33) / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PALIER 1"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Repli initial ({current_dd*100:.1f} % <= {p1*100:.1f} %). Injection 33 % cash."
            else:
                reason = f"Drawdown ({current_dd*100:.1f} %) au-dessus des paliers d'achat."

        # Mise à jour des valorisations
        etf_valuation = round((shares_held * last_price) + cash_avail, 2)
        total_portfolio_val += etf_valuation
        total_cash_val += cash_avail

        etf_state["last_close_price"] = last_price
        etf_state["current_valuation"] = etf_valuation
        if cash_avail > 0:
            etf_state["days_in_cash"] = days_in_cash + 1
        else:
            etf_state["days_in_cash"] = 0

        state["etfs"][code] = etf_state

        remaining_cash_after = cash_avail
        if action_type == "BUY":
            remaining_cash_after = round(cash_avail - estimated_cost, 2)
        elif action_type == "SELL":
            remaining_cash_after = round(cash_avail + estimated_cost, 2)

        action_entry = {
            "ticker": code,
            "name": info.get("name", code),
            "strategy": strat_type,
            "signal": signal,
            "action_type": action_type,
            "shares_held": shares_held,
            "shares_to_transact": shares_to_trade,
            "current_price": round(last_price, 2),
            "estimated_cost": estimated_cost,
            "current_cash_available": round(cash_avail, 2),
            "remaining_cash_after": remaining_cash_after,
            "drawdown_pct": round(current_dd * 100, 2),
            "reason": reason
        }

        if action_type != "HOLD":
            actions_report["has_pending_orders"] = True
            actions_report["summary"]["pending_actions_count"] += 1

        # TOUS les ETF (y compris en HOLD) sont enregistrés dans le tableau
        actions_report["actions"].append(action_entry)

        print(f"\n-> {code} [{info.get('name')}]")
        print(f"   Prix : {last_price:.2f} € | Drawdown : {current_dd*100:+.2f} %")
        print(f"   Signal : {signal}")
        print(f"   Action : {action_type} {shares_to_trade} parts ({reason})")

    state["total_cash"] = round(total_cash_val, 2)
    state["portfolio_valuation"] = round(total_portfolio_val, 2)
    state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    actions_report["summary"]["portfolio_total_value"] = state["portfolio_valuation"]
    actions_report["summary"]["total_cash_available"] = state["total_cash"]

    save_json(STATE_FILE, state)
    save_json(ACTIONS_FILE, actions_report)

    print("\n" + "=" * 75)
    print(f"✔ État synchronisé dans {STATE_FILE}")
    print(f"✔ Flux complet écrit dans {ACTIONS_FILE} ({len(actions_report['actions'])} ETF)")
    print("=" * 75 + "\n")


if __name__ == "__main__":
    run_daily_engine()