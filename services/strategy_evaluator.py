import pandas as pd
import numpy as np


def calculate_risk_factor(df: pd.DataFrame) -> float:
    """Calcule la volatilité (écart-type des rendements) sur les 20 derniers jours."""
    if "Pct_Change" not in df.columns or len(df) < 20:
        return 999.0  # Valeur de repli si pas assez de data
    return float(df["Pct_Change"].tail(20).std())


def evaluate_strategy(strat_type: str, df: pd.DataFrame, etf_state: dict, params: dict, last_price: float, last_vol: float, current_dd: float) -> tuple:
    """
    Évalue la stratégie pour un ETF donné.
    Retourne : (signal, action_type, shares_to_trade, estimated_cost, reason)
    """
    shares_held = etf_state.get("shares_held", 0)
    cash_avail = etf_state.get("cash_allocated", 0.0)
    buy_stage = etf_state.get("buy_stage", 0)
    days_in_cash = etf_state.get("days_in_cash", 0)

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
        
        if len(train_df) > 0 and "Pct_Change" in train_df.columns:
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
    # --- 3. STRATÉGIE HYBRIDE DOUBLE RÉGIME (BULL / BEAR AVEC FILTRE DE TENDANCE) ---
    elif strat_type == "hybrid_ath_drawdown_volume_proxy":
        trend_window = params.get("trend_sma", 200)
        df["Trend_SMA"] = df["Price"].rolling(window=trend_window, min_periods=30).mean()
        trend_sma = float(df["Trend_SMA"].iloc[-1]) if not pd.isna(df["Trend_SMA"].iloc[-1]) else last_price
        
        time_stop = params.get("time_stop", 30)
        bear_cash_target = params.get("bear_cash_target", 0.50)
        p1, p2, p3 = params.get("paliers", [-0.05, -0.10, -0.15])
        
        cur_val = (shares_held * last_price) + cash_avail
        is_bull = (last_price >= trend_sma)

        if is_bull:
            # ==========================================
            # 🟢 RÉGIME BULL : Tendance haussière saine
            # ==========================================
            # Règle clé : Ne JAMAIS vendre sur ATH (Let winners run).
            # Tout cash disponible est réinvesti pour profiter du momentum.
            if cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT TENDANCE BULL"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Régime Bull (Cours {last_price:.2f} € >= SMA {trend_sma:.2f} €). Réinvestissement dynamique."
            else:
                signal = "⚪ MAINTIEN BULL"
                action_type = "HOLD"
                shares_to_trade = 0
                reason = f"Régime Bull (Cours {last_price:.2f} € >= SMA {trend_sma:.2f} €). Pleinement investi."

        else:
            # ==========================================
            # 🔴 RÉGIME BEAR : Tendance baissière / repli
            # ==========================================
            target_cash = cur_val * bear_cash_target
            
            # 1. Sortie de protection si cassure sous la SMA et pas encore assez de cash sécurisé
            if shares_held > 0 and cash_avail < (target_cash * 0.8) and current_dd > p1:
                needed_cash = target_cash - cash_avail
                shares_to_sell = int(needed_cash / last_price)
                if shares_to_sell > 0 and shares_to_sell <= shares_held:
                    signal = "🔴 ALLÉGEMENT SÉCURITÉ BEAR"
                    action_type = "SELL"
                    shares_to_trade = shares_to_sell
                    estimated_cost = round(shares_to_sell * last_price, 2)
                    reason = f"Cassure sous SMA ({last_price:.2f} € < {trend_sma:.2f} €). Sécurisation de {int(bear_cash_target*100)}% de cash."

            # 2. Réinjections par paliers contrariens (DCA sur creux)
            elif current_dd <= p3 and buy_stage < 3 and cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PALIER 3"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Drawdown sévère en Bear ({current_dd*100:.1f} % <= {p3*100:.1f} %). Injection 100 % cash restant."
            elif current_dd <= p2 and buy_stage < 2 and cash_avail >= last_price:
                shares_to_buy = int((cash_avail * 0.50) / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PALIER 2"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Correction marquée en Bear ({current_dd*100:.1f} % <= {p2*100:.1f} %). Injection 50 % cash."
            elif current_dd <= p1 and buy_stage < 1 and cash_avail >= last_price:
                shares_to_buy = int((cash_avail * 0.33) / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT PALIER 1"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Repli initial en Bear ({current_dd*100:.1f} % <= {p1*100:.1f} %). Injection 33 % cash."
            elif cash_avail >= last_price and days_in_cash >= time_stop:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT REBOND (TIME STOP)"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Stabilisation en cash ({days_in_cash}j >= {time_stop}j). Réinjection progressive."
            else:
                signal = "⚪ MAINTIEN BEAR"
                action_type = "HOLD"
                shares_to_trade = 0
                reason = f"Régime Bear (Cours {last_price:.2f} € < SMA {trend_sma:.2f} €). En attente de palier ou retournement."

    return signal, action_type, shares_to_trade, estimated_cost, reason
