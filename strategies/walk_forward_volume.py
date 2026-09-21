from typing import Any, Dict, Tuple, List
import numpy as np
import pandas as pd
import yfinance as yf
from strategies import PERIODS_MAP

TRAIN_WINDOW_MONTHS = 2  # Fenêtre validée sur 2 mois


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
    merged = pd.DataFrame({"Price": price, "Signal_Volume": df_sig["Volume"]}).dropna()
    merged["Pct_Change"] = merged["Price"].pct_change(fill_method=None).fillna(0)
    return merged


def _generate_dynamic_grid(volumes: np.ndarray) -> Tuple[List[int], List[int]]:
    non_zero = volumes[volumes > 0]
    if len(non_zero) == 0:
        return [2000, 30000, 2000], [20000, 150000, 20000]

    p10, p40 = np.percentile(non_zero, 10), np.percentile(non_zero, 40)
    p50, p95 = np.percentile(non_zero, 50), np.percentile(non_zero, 95)

    low_step = max(int((p40 - p10) / 10), 500)
    high_step = max(int((p95 - p50) / 10), 1000)

    return [int(p10), int(p40), low_step], [int(p50), int(p95), high_step]


def _simulate_signals(df_subset: pd.DataFrame, low_thresh: int, high_thresh: int, initial_pos: int = 1) -> np.ndarray:
    volumes = df_subset["Signal_Volume"].values
    n = len(df_subset)
    positions = np.zeros(n, dtype=int)
    current_pos = initial_pos

    for i in range(n):
        vol = volumes[i]
        if vol < low_thresh:
            current_pos = 0
        elif vol > high_thresh:
            current_pos = 1
        positions[i] = current_pos

    return positions


def _optimize_thresholds(train_df: pd.DataFrame, low_range: list, high_range: list) -> Tuple[int, int]:
    pct_changes = train_df["Pct_Change"].values
    best_return = -np.inf
    best_low, best_high = low_range[0], high_range[0]

    for low in range(low_range[0], low_range[1] + 1, low_range[2]):
        for high in range(high_range[0], high_range[1] + 1, high_range[2]):
            if low >= high:
                continue
            positions = _simulate_signals(train_df, low, high, initial_pos=1)
            strat_pos = np.roll(positions, 1)
            strat_pos[0] = 1
            strat_returns = strat_pos * pct_changes
            total_ret = np.prod(1 + strat_returns) - 1

            if total_ret > best_return:
                best_return = total_ret
                best_low = low
                best_high = high

    return best_low, best_high


def _run_walk_forward_period(
    df: pd.DataFrame,
    start_dt: pd.Timestamp,
    end_dt: pd.Timestamp,
    low_range: list,
    high_range: list,
    initial_capital: float,
    risk_free_rate: float
) -> Tuple[float, float]:
    test_df = df.loc[start_dt:end_dt].copy()
    if test_df.empty or len(test_df) < 10:
        return 0.0, 0.0

    test_df["YearMonth"] = test_df.index.to_period("M")
    unique_months = test_df["YearMonth"].unique()

    first_price = test_df["Price"].iloc[0]
    strat_shares = int(initial_capital / first_price)
    strat_cash = initial_capital - (strat_shares * first_price)

    bnh_shares = int(initial_capital / first_price)
    bnh_cash = initial_capital - (bnh_shares * first_price)

    current_pos_state = 1 if strat_shares > 0 else 0
    all_strat_vals = []
    all_bnh_vals = []

    for ym in unique_months:
        month_data = test_df[test_df["YearMonth"] == ym]
        prices = month_data["Price"].values
        month_start_date = month_data.index[0]

        train_start_date = month_start_date - pd.DateOffset(months=TRAIN_WINDOW_MONTHS)
        train_data = df.loc[train_start_date:month_start_date].iloc[:-1]

        if len(train_data) < 10:
            best_low, best_high = low_range[0], high_range[0]
        else:
            best_low, best_high = _optimize_thresholds(train_data, low_range, high_range)

        m_positions = _simulate_signals(month_data, best_low, best_high, initial_pos=current_pos_state)
        strat_pos_m = np.roll(m_positions, 1)
        strat_pos_m[0] = current_pos_state

        for i in range(len(prices)):
            price = prices[i]
            target_pos = strat_pos_m[i]

            if target_pos == 1 and current_pos_state == 0:
                shares_to_buy = int(strat_cash / price)
                if shares_to_buy > 0:
                    strat_cash -= shares_to_buy * price
                    strat_shares += shares_to_buy
                    current_pos_state = 1
            elif target_pos == 0 and current_pos_state == 1:
                strat_cash += strat_shares * price
                strat_shares = 0
                current_pos_state = 0

            all_strat_vals.append(strat_cash + strat_shares * price)
            all_bnh_vals.append(bnh_cash + bnh_shares * price)

        current_pos_state = m_positions[-1]

    strat_daily_s = pd.Series([initial_capital] + all_strat_vals).pct_change(fill_method=None).dropna()
    daily_rf = risk_free_rate / 252.0
    excess_rets = strat_daily_s - daily_rf
    sharpe = float(np.sqrt(252.0) * (excess_rets.mean() / strat_daily_s.std())) if strat_daily_s.std() > 0 else 0.0

    final_strat = all_strat_vals[-1]
    final_bnh = all_bnh_vals[-1]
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

    if ticker == "CACC.PA":
        low_range = [2000, 30000, 2000]
        high_range = [20000, 150000, 20000]
    else:
        low_range, high_range = _generate_dynamic_grid(df_full["Signal_Volume"].values)

    period_details = {}
    sharpes = []
    alphas = []

    for label, num_days in PERIODS_MAP.items():
        sub_df = df_full.iloc[-num_days:] if len(df_full) >= num_days else df_full
        start_dt = sub_df.index[0]
        s, a = _run_walk_forward_period(df_full, start_dt, end_date, low_range, high_range, initial_capital, risk_free_rate)
        sharpes.append(s)
        alphas.append(a)
        period_details[label] = {
            "sharpe": round(float(s), 2),
            "alpha_pts": round(float(a), 2)
        }

    return {
        "strategy_type": "walk_forward_volume_switch",
        "signal_proxy": signal_proxy,
        "parameters": {
            "train_window_months": TRAIN_WINDOW_MONTHS,
            "low_vol_range": low_range,
            "high_vol_range": high_range
        },
        "last_optimization_metric": {
            "mean_sharpe": round(float(np.mean(sharpes)), 2),
            "mean_alpha_pts": round(float(np.mean(alphas)), 2),
            "periods": period_details
        }
    }