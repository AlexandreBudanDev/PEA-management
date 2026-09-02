import itertools
from typing import Any, Dict
import numpy as np
import pandas as pd
import yfinance as yf

PARAM_GRID = {
    "vol_sma": [20, 30, 40, 50],
    "time_stop": [15, 30, 45],
    "cash_target": [0.10, 0.15, 0.20],
    "paliers": [
        [-0.04, -0.08, -0.12],
        [-0.05, -0.10, -0.15],
        [-0.07, -0.15, -0.20]
    ]
}

PERIODS_MAP = {
    "1Y": 1,
    "2Y": 2,
    "3Y": 3,
    "5Y": 5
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
    return pd.DataFrame({"Price": price, "Signal_Volume": df_sig["Volume"]}).dropna()


def _simulate(df_full: pd.DataFrame, cfg: dict, years: int, end_date: pd.Timestamp, initial_capital: float, risk_free_rate: float):
    df = df_full.copy()
    df["Vol_SMA"] = df["Signal_Volume"].rolling(window=cfg["vol_sma"]).mean()

    start_test = end_date - pd.DateOffset(years=years)
    df_exec = df.loc[start_test:end_date].copy()
    if len(df_exec) < 10:
        return 0.0, 0.0

    df_exec["ATH"] = df_exec["Price"].cummax()
    df_exec["Drawdown"] = (df_exec["Price"] - df_exec["ATH"]) / df_exec["ATH"]

    first_price = df_exec["Price"].iloc[0]
    # Calcul initial en parts entières réelles
    shares = int(initial_capital / first_price)
    cash = initial_capital - (shares * first_price)

    buy_stage, days_in_cash = 0, 0
    p1, p2, p3 = cfg["paliers"]
    vals = []

    for _, row in df_exec.iterrows():
        p, dd, v, vm = row["Price"], row["Drawdown"], row["Signal_Volume"], row["Vol_SMA"]
        cur_val = shares * p + cash
        days_in_cash = (days_in_cash + 1) if cash > 0 else 0

        # Règle Time Stop
        if cash > 0 and days_in_cash >= cfg["time_stop"]:
            parts_to_buy = int(cash / p)
            if parts_to_buy > 0:
                shares += parts_to_buy
                cash -= parts_to_buy * p
            buy_stage, days_in_cash = 0, 0

        # Écrémage conditionnel sur ATH
        elif dd == 0 and cash < (cur_val * 0.04) and v < vm:
            target_cash = cur_val * cfg["cash_target"]
            needed_cash = target_cash - cash
            parts_to_sell = int(needed_cash / p)
            if parts_to_sell > 0 and parts_to_sell <= shares:
                shares -= parts_to_sell
                cash += parts_to_sell * p
                days_in_cash = 0

        # Réinjections par paliers en parts entières
        elif dd <= p3 and buy_stage < 3 and cash >= p:
            parts = int(cash / p)
            if parts > 0:
                shares += parts
                cash -= parts * p
                buy_stage = 3
        elif dd <= p2 and buy_stage < 2 and cash >= p:
            parts = int((cash * 0.50) / p)
            if parts > 0:
                shares += parts
                cash -= parts * p
                buy_stage = 2
        elif dd <= p1 and buy_stage < 1 and cash >= p:
            parts = int((cash * 0.33) / p)
            if parts > 0:
                shares += parts
                cash -= parts * p
                buy_stage = 1

        vals.append(shares * p + cash)

    strat_daily_s = pd.Series([initial_capital] + vals).pct_change(fill_method=None).dropna()
    daily_rf = risk_free_rate / 252.0
    excess_rets = strat_daily_s - daily_rf
    sharpe = float(np.sqrt(252.0) * (excess_rets.mean() / strat_daily_s.std())) if strat_daily_s.std() > 0 else 0.0

    final_strat = vals[-1]
    # B&H témoin également contraint aux parts entières
    bnh_shares = int(initial_capital / first_price)
    bnh_cash = initial_capital - (bnh_shares * first_price)
    final_bnh = (bnh_shares * df_exec["Price"].iloc[-1]) + bnh_cash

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

        for label, years in PERIODS_MAP.items():
            s, a = _simulate(df_full, cfg, years, end_date, initial_capital, risk_free_rate)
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
        "strategy_type": "hybrid_ath_drawdown_volume_proxy",
        "signal_proxy": signal_proxy,
        "parameters": {
            "vol_sma": best_cfg["vol_sma"],
            "time_stop": best_cfg["time_stop"],
            "cash_target": best_cfg["cash_target"],
            "cash_reload_threshold": 0.04,
            "paliers": best_cfg["paliers"]
        },
        "last_optimization_metric": {
            "mean_sharpe": round(best_mean_sharpe, 2),
            "mean_alpha_pts": round(best_mean_alpha, 2),
            "periods": best_period_details
        }
    }