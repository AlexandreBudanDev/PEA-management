from typing import Any, Dict
import numpy as np
import pandas as pd
import yfinance as yf

PERIODS_MAP = {
    "1Y": 1,
    "2Y": 2,
    "3Y": 3,
    "5Y": 5
}


def optimize(
    ticker: str,
    signal_proxy: str,
    initial_capital: float,
    risk_free_rate: float,
    end_date: pd.Timestamp
) -> Dict[str, Any]:
    start_str = (end_date - pd.DateOffset(years=6)).strftime("%Y-%m-%d")
    df = yf.download(ticker, start=start_str, end=end_date.strftime("%Y-%m-%d"), progress=False, auto_adjust=False)

    if isinstance(df.columns, pd.MultiIndex):
        df = df.xs(ticker, level=1, axis=1) if ticker in df.columns.levels[1] else df.droplevel(1, axis=1)

    price_series = df["Adj Close"] if "Adj Close" in df.columns else df["Close"]

    period_details = {}
    sharpes = []

    for label, years in PERIODS_MAP.items():
        start_dt = end_date - pd.DateOffset(years=years)
        sub_prices = price_series.loc[start_dt:end_date]
        if len(sub_prices) < 2:
            continue

        first_p = sub_prices.iloc[0]
        shares = int(initial_capital / first_p)
        cash_left = initial_capital - (shares * first_p)

        port_values = (shares * sub_prices) + cash_left
        sub_pct = port_values.pct_change(fill_method=None).dropna()

        daily_rf = risk_free_rate / 252.0
        excess = sub_pct - daily_rf
        s = float(np.sqrt(252.0) * (excess.mean() / sub_pct.std())) if sub_pct.std() > 0 else 0.0
        sharpes.append(s)
        period_details[label] = {
            "sharpe": round(s, 2),
            "alpha_pts": 0.0
        }

    return {
        "strategy_type": "buy_and_hold",
        "signal_proxy": signal_proxy,
        "parameters": {
            "rebalance_trigger": "none",
            "stay_invested_pct": 1.0
        },
        "last_optimization_metric": {
            "mean_sharpe": round(float(np.mean(sharpes)), 2),
            "mean_alpha_pts": 0.0,
            "periods": period_details
        }
    }