import os
import sys
from datetime import datetime
import numpy as np
import pandas as pd
import yfinance as yf
import warnings
warnings.filterwarnings("ignore")

from services.config_loader import load_json, save_json, GLOBAL_FILE, ETF_FILE, STRATEGIES_FILE, STATE_FILE, ACTIONS_FILE
from services.market_data import fetch_latest_data
from services.state_manager import init_or_load_state
from services.strategy_evaluator import evaluate_strategy
from services.portfolio import update_position_metrics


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
    total_invested_val = 0.0
    total_daily_pnl_val = 0.0
    total_unrealized_pnl_val = 0.0
    prev_portfolio_val = state.get("portfolio_valuation", 0.0)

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

        df["ATH"] = df["Price"].cummax()
        df["Drawdown"] = (df["Price"] - df["ATH"]) / df["ATH"]
        current_dd = float(df["Drawdown"].iloc[-1])

        daily_pct = float(df["Pct_Change"].iloc[-1]) if "Pct_Change" in df.columns and len(df) > 0 else 0.0
        prev_close = float(df["Price"].iloc[-2]) if len(df) >= 2 else last_price

        signal, action_type, shares_to_trade, estimated_cost, reason = evaluate_strategy(
            strat_type, df, etf_state, params, last_price, last_vol, current_dd
        )

        shares_held = etf_state.get("shares_held", 0)
        cash_avail = etf_state.get("cash_allocated", 0.0)

        etf_state = update_position_metrics(
            etf_state, signal, action_type, shares_to_trade, estimated_cost, last_price, prev_close, daily_pct
        )

        total_portfolio_val += etf_state["current_valuation"]
        total_cash_val += etf_state.get("cash_allocated", 0.0)
        total_invested_val += (etf_state["shares_held"] * last_price)
        total_daily_pnl_val += etf_state.get("daily_pnl_eur", 0.0)
        total_unrealized_pnl_val += etf_state.get("unrealized_pnl_eur", 0.0)

        state["etfs"][code] = etf_state

        remaining_cash_after = etf_state.get("cash_allocated", 0.0)
        new_shares = etf_state.get("shares_held", 0)
        pru = etf_state.get("pru", 0.0)
        daily_pnl_eur = etf_state.get("daily_pnl_eur", 0.0)
        daily_pnl_pct = etf_state.get("daily_pnl_pct", 0.0)
        unrealized_pnl_eur = etf_state.get("unrealized_pnl_eur", 0.0)
        unrealized_pnl_pct = etf_state.get("unrealized_pnl_pct", 0.0)

        action_entry = {
            "ticker": code,
            "name": info.get("name", code),
            "strategy": strat_type,
            "signal": signal,
            "action_type": action_type,
            "shares_held": shares_held,
            "shares_to_transact": shares_to_trade,
            "shares_after_transact": new_shares,
            "pru": round(pru, 4),
            "current_price": round(last_price, 2),
            "estimated_cost": estimated_cost,
            "current_cash_available": round(cash_avail, 2),
            "remaining_cash_after": remaining_cash_after,
            "drawdown_pct": round(current_dd * 100, 2),
            "daily_pnl_eur": daily_pnl_eur,
            "daily_pnl_pct": daily_pnl_pct,
            "unrealized_pnl_eur": unrealized_pnl_eur,
            "unrealized_pnl_pct": unrealized_pnl_pct,
            "reason": reason
        }

        if action_type != "HOLD":
            actions_report["has_pending_orders"] = True
            actions_report["summary"]["pending_actions_count"] += 1

        actions_report["actions"].append(action_entry)

        # Affichage détaillé Fintech
        pnl_sign = "+" if unrealized_pnl_eur >= 0 else ""
        daily_sign = "+" if daily_pnl_eur >= 0 else ""
        daily_pct_sign = "+" if daily_pnl_pct >= 0 else ""
        unrealized_pct_sign = "+" if unrealized_pnl_pct >= 0 else ""

        print(f"\n-> {code} [{info.get('name')}]")
        print(f"   Prix : {last_price:.2f} € | Var. jour : {daily_pct_sign}{daily_pnl_pct:.2f} % ({daily_pnl_eur:+.2f} €)")
        if new_shares > 0:
            print(f"   Parts : {new_shares} | PRU : {pru:.2f} € | PnL latent : {unrealized_pnl_eur:+.2f} € ({unrealized_pct_sign}{unrealized_pnl_pct:.2f} %)")
        else:
            print("   Position : 100 % Cash (0 part)")
        print(f"   Drawdown : {current_dd*100:+.2f} %")
        print(f"   Signal : {signal}")
        print(f"   Action : {action_type} {shares_to_trade} parts ({reason})")

    # Synthèse globale du portefeuille
    total_daily_pnl_pct = round((total_daily_pnl_val / prev_portfolio_val) * 100, 2) if prev_portfolio_val > 0 else 0.0
    total_unrealized_pnl_pct = round((total_unrealized_pnl_val / total_invested_val) * 100, 2) if total_invested_val > 0 else 0.0

    state["total_cash"] = round(total_cash_val, 2)
    state["total_invested"] = round(total_invested_val, 2)
    state["portfolio_valuation"] = round(total_portfolio_val, 2)
    state["total_daily_pnl_eur"] = round(total_daily_pnl_val, 2)
    state["total_daily_pnl_pct"] = total_daily_pnl_pct
    state["total_unrealized_pnl_eur"] = round(total_unrealized_pnl_val, 2)
    state["total_unrealized_pnl_pct"] = total_unrealized_pnl_pct
    state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    actions_report["summary"]["portfolio_total_value"] = state["portfolio_valuation"]
    actions_report["summary"]["total_cash_available"] = state["total_cash"]
    actions_report["summary"]["total_invested"] = state["total_invested"]
    actions_report["summary"]["total_daily_pnl_eur"] = state["total_daily_pnl_eur"]
    actions_report["summary"]["total_daily_pnl_pct"] = state["total_daily_pnl_pct"]
    actions_report["summary"]["total_unrealized_pnl_eur"] = state["total_unrealized_pnl_eur"]
    actions_report["summary"]["total_unrealized_pnl_pct"] = state["total_unrealized_pnl_pct"]

    save_json(STATE_FILE, state)
    save_json(ACTIONS_FILE, actions_report)

    day_pct_sign = "+" if state["total_daily_pnl_pct"] >= 0 else ""
    pnl_pct_sign = "+" if state["total_unrealized_pnl_pct"] >= 0 else ""

    print("\n" + "=" * 75)
    print("📊 SYNTHÈSE DU PORTEFEUILLE PEA")
    print(f"   Valeur totale       : {state['portfolio_valuation']:,.2f} €")
    print(f"   Investi / Cash      : {state['total_invested']:,.2f} € / {state['total_cash']:,.2f} €")
    print(f"   Variation du jour   : {state['total_daily_pnl_eur']:+,.2f} € ({day_pct_sign}{state['total_daily_pnl_pct']:.2f} %)")
    print(f"   Plus-value latente  : {state['total_unrealized_pnl_eur']:+,.2f} € ({pnl_pct_sign}{state['total_unrealized_pnl_pct']:.2f} %)")
    print("=" * 75)
    print(f"✔ État synchronisé dans {STATE_FILE}")
    print(f"✔ Flux complet écrit dans {ACTIONS_FILE} ({len(actions_report['actions'])} ETF)")
    print("=" * 75 + "\n")


if __name__ == "__main__":
    run_daily_engine()