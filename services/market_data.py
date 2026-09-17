import pandas as pd
import yfinance as yf


def fetch_latest_data(exec_ticker: str, signal_ticker: str) -> pd.DataFrame:
    """Télécharge l'historique sur 2 ans pour calculer la SMA 200 et les signaux."""
    start_str = (pd.Timestamp.today() - pd.DateOffset(years=2)).strftime("%Y-%m-%d")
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


def fetch_current_prices(tickers: list) -> dict:
    """Récupère le dernier cours de clôture pour chaque ETF (utilisé par deposit.py)."""
    prices = {}
    for ticker in tickers:
        df = yf.download(ticker, period="5d", interval="1d", progress=False, auto_adjust=False)
        if not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                df = df.xs(ticker, level=1, axis=1) if ticker in df.columns.levels[1] else df.droplevel(1, axis=1)
            p = df["Adj Close"].iloc[-1] if "Adj Close" in df.columns else df["Close"].iloc[-1]
            prices[ticker] = float(p)
    return prices


def fetch_latest_price(ticker: str) -> float:
    """Récupère le cours actuel pour un seul ticker (utilisé par reset_portfolio.py)."""
    df = yf.download(ticker, period="5d", interval="1d", progress=False, auto_adjust=False)
    if not df.empty:
        if isinstance(df.columns, pd.MultiIndex):
            df = df.xs(ticker, level=1, axis=1) if ticker in df.columns.levels[1] else df.droplevel(1, axis=1)
        p = df["Adj Close"].iloc[-1] if "Adj Close" in df.columns else df["Close"].iloc[-1]
        return float(p)
    return 100.0
