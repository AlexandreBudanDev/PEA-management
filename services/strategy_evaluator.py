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
                signal = "🟢 ACHAT PASSIF"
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

    # --- 3. STRATÉGIE MOMENTUM TREND-GUARD (ASIE ÉMERGENTE) ---
    elif strat_type == "momentum_trend_guard":
        fast_window = params.get("fast_sma", 60)
        slow_window = params.get("slow_sma", 200)
        bear_cash_target = params.get("bear_cash_target", 1.0)

        df["Fast_SMA"] = df["Price"].rolling(window=fast_window, min_periods=20).mean()
        df["Slow_SMA"] = df["Price"].rolling(window=slow_window, min_periods=50).mean()

        fast_sma = float(df["Fast_SMA"].iloc[-1]) if not pd.isna(df["Fast_SMA"].iloc[-1]) else last_price
        slow_sma = float(df["Slow_SMA"].iloc[-1]) if not pd.isna(df["Slow_SMA"].iloc[-1]) else last_price

        cur_val = (shares_held * last_price) + cash_avail
        is_bull = (fast_sma >= slow_sma)

        if is_bull:
            # ==========================================
            # 🟢 RÉGIME BULL (Golden Cross : SMA Rapide >= SMA Lente)
            # ==========================================
            if cash_avail >= last_price:
                shares_to_buy = int(cash_avail / last_price)
                if shares_to_buy > 0:
                    signal = "🟢 ACHAT MOMENTUM BULL"
                    action_type = "BUY"
                    shares_to_trade = shares_to_buy
                    estimated_cost = round(shares_to_buy * last_price, 2)
                    reason = f"Régime Bull (SMA {fast_window}: {fast_sma:.2f} € >= SMA {slow_window}: {slow_sma:.2f} €). Investissement 100 %."
            else:
                signal = "⚪ MAINTIEN BULL"
                action_type = "HOLD"
                shares_to_trade = 0
                reason = f"Régime Bull (SMA {fast_window}: {fast_sma:.2f} € >= SMA {slow_window}: {slow_sma:.2f} €). 100% investi."

        else:
            # ==========================================
            # 🔴 RÉGIME BEAR (Death Cross : SMA Rapide < SMA Lente)
            # ==========================================
            target_cash = cur_val * bear_cash_target

            if shares_held > 0 and cash_avail < target_cash:
                needed_cash = target_cash - cash_avail
                shares_to_sell = min(shares_held, int(needed_cash / last_price))
                if shares_to_sell > 0:
                    signal = "🔴 VENTE SÉCURITÉ BEAR"
                    action_type = "SELL"
                    shares_to_trade = shares_to_sell
                    estimated_cost = round(shares_to_sell * last_price, 2)
                    reason = f"Death Cross (SMA {fast_window}: {fast_sma:.2f} € < SMA {slow_window}: {slow_sma:.2f} €). Sécurisation {int(bear_cash_target*100)}% cash."
            elif (1.0 - bear_cash_target) > 0 and cash_avail >= last_price:
                target_invested = cur_val * (1.0 - bear_cash_target)
                cur_invested = shares_held * last_price
                if cur_invested < target_invested:
                    shares_to_buy = int((target_invested - cur_invested) / last_price)
                    if shares_to_buy > 0:
                        signal = "🟢 ACHAT DÉFENSIF BEAR"
                        action_type = "BUY"
                        shares_to_trade = shares_to_buy
                        estimated_cost = round(shares_to_buy * last_price, 2)
                        reason = f"Régime Bear défensif. Maintien exposition cible ({int((1-bear_cash_target)*100)}%)."
            else:
                signal = "⚪ MAINTIEN BEAR"
                action_type = "HOLD"
                shares_to_trade = 0
                reason = f"Régime Bear (SMA {fast_window}: {fast_sma:.2f} € < SMA {slow_window}: {slow_sma:.2f} €). Protection active ({int(bear_cash_target*100)}% cash)."

    return signal, action_type, shares_to_trade, estimated_cost, reason
