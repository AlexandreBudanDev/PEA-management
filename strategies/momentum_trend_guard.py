import itertools
from typing import Any, Dict
import numpy as np
import pandas as pd
import yfinance as yf
from strategies import PERIODS_MAP

PARAM_GRID = {
    "fast_sma": [40, 50, 60],
    "slow_sma": [180, 200],
    "bear_cash_target": [1.0, 0.5]
}


def _fetch_data(ticker: str, signal_proxy: str, end_date: pd.Timestamp) -> pd.DataFrame:
    start_str = (end_date - pd.DateOffset(years=6)).strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")

    df_exec = yf.download(ticker, start=start_str, end=end_str, progress=False, auto_adjust=False)
    df_sig = df_exec if ticker == signal_proxy else yf.download(
        signal_proxy, start=start_str, end=end_str, progress=False, auto_adjust=False
    )
    if df_exec.empty or df_sig.empty:
        return pd.DataFrame()

    if isinstance(df_exec.columns, pd.MultiIndex):
        df_exec = df_exec.xs(ticker, level=1, axis=1) if ticker in df_exec.columns.levels[1] else df_exec.droplevel(1, axis=1)
    if isinstance(df_sig.columns, pd.MultiIndex):
        df_sig = df_sig.xs(signal_proxy, level=1, axis=1) if signal_proxy in df_sig.columns.levels[1] else df_sig.droplevel(1, axis=1)

    price = df_exec["Adj Close"] if "Adj Close" in df_exec.columns else df_exec["Close"]
    sig_price = df_sig["Adj Close"] if "Adj Close" in df_sig.columns else df_sig["Close"]
    return pd.DataFrame({"Price": price, "Signal_Price": sig_price}).dropna()


def _simulate(df_full: pd.DataFrame, cfg: dict, num_days: int, initial_capital: float, risk_free_rate: float):
    fast_w = cfg["fast_sma"]
    slow_w = cfg["slow_sma"]
    cash_bear = cfg["bear_cash_target"]

    df = df_full.copy()
    # Calcul des moyennes mobiles sur l'historique complet pour un démarrage propre
    df["Fast_SMA"] = df["Signal_Price"].rolling(window=fast_w, min_periods=20).mean()
    df["Slow_SMA"] = df["Signal_Price"].rolling(window=slow_w, min_periods=50).mean()

    # Découpage exact sur le nombre de jours ouvrés demandé
    df_exec = df.iloc[-num_days:].copy() if len(df) >= num_days else df.copy()
    if len(df_exec) < 10:
        return 0.0, 0.0

    p0 = float(df_exec["Price"].iloc[0])
    p_end = float(df_exec["Price"].iloc[-1])

    cash = initial_capital
    shares = 0
    vals = []

    for i in range(len(df_exec)):
        row = df_exec.iloc[i]
        p = float(row["Price"])

        # Décision prise sur la clôture précédente pour éviter tout biais d'anticipation
        prev_row = df_exec.iloc[i - 1] if i > 0 else row
        fast_val = prev_row["Fast_SMA"]
        slow_val = prev_row["Slow_SMA"]
        is_bull = (fast_val >= slow_val) if (not pd.isna(fast_val) and not pd.isna(slow_val)) else True

        cur_val = (shares * p) + cash

        if is_bull:
            if cash >= p:
                parts = int(cash / p)
                if parts > 0:
                    shares += parts
                    cash -= parts * p
        else:
            target_cash = cur_val * cash_bear
            if cash < target_cash and shares > 0:
                needed = target_cash - cash
                parts = min(shares, int(needed / p))
                if parts > 0:
                    shares -= parts
                    cash += parts * p
            elif cash >= p and (1.0 - cash_bear) > 0:
                target_inv = cur_val * (1.0 - cash_bear)
                cur_inv = shares * p
                if cur_inv < target_inv:
                    parts = int((target_inv - cur_inv) / p)
                    if parts > 0:
                        shares += parts
                        cash -= parts * p

        vals.append((shares * p) + cash)

    strat_daily_s = pd.Series([initial_capital] + vals).pct_change(fill_method=None).dropna()
    daily_rf = risk_free_rate / 252.0
    excess_rets = strat_daily_s - daily_rf
    sharpe = float(np.sqrt(252.0) * (excess_rets.mean() / strat_daily_s.std())) if strat_daily_s.std() > 0 else 0.0

    final_strat = vals[-1]
    bnh_shares = int(initial_capital / p0)
    bnh_cash = initial_capital - (bnh_shares * p0)
    final_bnh = (bnh_shares * p_end) + bnh_cash

    alpha = ((final_strat / initial_capital) - (final_bnh / initial_capital)) * 100.0
    return sharpe, alpha


def optimize(
    ticker: str,
    signal_proxy: str,
    initial_capital: float,
    risk_free_rate: float,
    end_date: pd.Timestamp
) -> Dict[str, Any]:
    df_full = _fetch_data(ticker, signal_proxy, end_date)
    if df_full.empty:
        raise ValueError(f"Données de marché introuvables pour {ticker}")

    keys, vals = zip(*PARAM_GRID.items())
    combos = [dict(zip(keys, v)) for v in itertools.product(*vals)]

    best_mean_sharpe = -999.0
    best_cfg = None
    best_period_details = {}
    best_mean_alpha = 0.0

    for cfg in combos:
        period_metrics = {}
        sharpes = []
        alphas = []

        for label, num_days in PERIODS_MAP.items():
            s, a = _simulate(df_full, cfg, num_days, initial_capital, risk_free_rate)
            sharpes.append(s)
            alphas.append(a)
            period_metrics[label] = {
                "sharpe": round(float(s), 2),
                "alpha_pts": round(float(a), 2)
            }

        mean_s = float(np.mean(sharpes))
        mean_a = float(np.mean(alphas))

        if mean_s > best_mean_sharpe:
            best_mean_sharpe = mean_s
            best_mean_alpha = mean_a
            best_cfg = cfg
            best_period_details = period_metrics

    return {
        "strategy_type": "momentum_trend_guard",
        "signal_proxy": signal_proxy,
        "parameters": {
            "fast_sma": best_cfg["fast_sma"],
            "slow_sma": best_cfg["slow_sma"],
            "bear_cash_target": best_cfg["bear_cash_target"]
        },
        "last_optimization_metric": {
            "mean_sharpe": round(best_mean_sharpe, 2),
            "mean_alpha_pts": round(best_mean_alpha, 2),
            "periods": best_period_details
        }
    }
