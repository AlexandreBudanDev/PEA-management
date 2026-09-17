import pandas as pd
import yfinance as yf
from datetime import datetime

from services.config_loader import load_json, GLOBAL_FILE, ETF_FILE, STRATEGIES_FILE
from services.strategy_evaluator import calculate_risk_factor
from services.execution_phases import (
    evaluate_intentions,
    recover_debts,
    execute_sells,
    settle_repayments,
    execute_buys,
    cash_sweeping,
    update_holds,
    generate_reporting
)


def fetch_historical_data(etfs: dict, strategies: dict) -> dict:
    """Télécharge 7 mois de données pour avoir assez de recul pour calculer l'historique."""
    start_str = (pd.Timestamp.today() - pd.DateOffset(months=7)).strftime("%Y-%m-%d")
    master_data = {}
    
    for code, info in etfs.items():
        signal_proxy = strategies.get(code, {}).get("signal_proxy", code)
        
        df_exec = yf.download(code, start=start_str, interval="1d", progress=False, auto_adjust=False)
        if code == signal_proxy:
            df_sig = df_exec
        else:
            df_sig = yf.download(signal_proxy, start=start_str, interval="1d", progress=False, auto_adjust=False)
            
        if df_exec.empty or df_sig.empty:
            continue
            
        if isinstance(df_exec.columns, pd.MultiIndex):
            df_exec = df_exec.xs(code, level=1, axis=1) if code in df_exec.columns.levels[1] else df_exec.droplevel(1, axis=1)
        if isinstance(df_sig.columns, pd.MultiIndex):
            df_sig = df_sig.xs(signal_proxy, level=1, axis=1) if signal_proxy in df_sig.columns.levels[1] else df_sig.droplevel(1, axis=1)

        price = df_exec["Adj Close"] if "Adj Close" in df_exec.columns else df_exec["Close"]
        merged = pd.DataFrame({"Price": price, "Signal_Volume": df_sig["Volume"]}).dropna()
        merged["Pct_Change"] = merged["Price"].pct_change(fill_method=None).fillna(0)
        
        master_data[code] = merged

    return master_data


def build_etf_data_for_date(master_data: dict, current_date: pd.Timestamp) -> dict:
    """Simule la donnée vue par le moteur à la date T (pas de vision dans le futur)."""
    etf_data = {}
    
    for code, full_df in master_data.items():
        # Troncature au jour courant
        sliced_df = full_df.loc[:current_date].copy()
        
        if len(sliced_df) < 2:
            continue
            
        sliced_df["ATH"] = sliced_df["Price"].cummax()
        sliced_df["Drawdown"] = (sliced_df["Price"] - sliced_df["ATH"]) / sliced_df["ATH"]
        
        risk = calculate_risk_factor(sliced_df)
        
        etf_data[code] = {
            "df": sliced_df,
            "last_price": float(sliced_df["Price"].iloc[-1]),
            "prev_close": float(sliced_df["Price"].iloc[-2]),
            "last_vol": float(sliced_df["Signal_Volume"].iloc[-1]),
            "current_dd": float(sliced_df["Drawdown"].iloc[-1]),
            "daily_pct": float(sliced_df["Pct_Change"].iloc[-1]),
            "risk": risk
        }
    return etf_data


def run_backtest():
    print("🚀 Démarrage du Backtest PEA (Dernier mois de trading)")
    
    etf_cfg = load_json(ETF_FILE, default={})
    strat_cfg = load_json(STRATEGIES_FILE, default={})
    etfs = etf_cfg.get("etfs", {})
    strategies = strat_cfg.get("strategies", {})

    print("📥 Téléchargement de l'historique (7 mois)...")
    master_data = fetch_historical_data(etfs, strategies)
    if not master_data:
        print("[!] Erreur: Aucune donnée de marché récupérée.")
        return

    # Identification des 20 derniers jours ouvrés à partir du premier ETF
    first_ticker = list(master_data.keys())[0]
    all_dates = master_data[first_ticker].index
    backtest_dates = all_dates[-22:] # Un peu plus d'un mois de trading

    # Initialisation d'un portefeuille virtuel (ex: 10000 € au total)
    INITIAL_CAPITAL = 10000.0
    cash_per_etf = INITIAL_CAPITAL / len(etfs)
    
    virtual_state = {
        "total_cash": INITIAL_CAPITAL,
        "total_invested": 0.0,
        "portfolio_valuation": INITIAL_CAPITAL,
        "total_daily_pnl_eur": 0.0,
        "total_daily_pnl_pct": 0.0,
        "total_unrealized_pnl_eur": 0.0,
        "total_unrealized_pnl_pct": 0.0,
        "internal_debts": [],
        "etfs": {}
    }
    for code in etfs:
        virtual_state["etfs"][code] = {
            "shares_held": 0,
            "cash_allocated": cash_per_etf,
            "pru": 0.0,
            "buy_stage": 0,
            "days_in_cash": 0,
            "daily_pnl_eur": 0.0,
            "daily_pnl_pct": 0.0,
            "unrealized_pnl_eur": 0.0,
            "unrealized_pnl_pct": 0.0,
            "current_valuation": cash_per_etf
        }

    print(f"\n💰 Capital initial : {INITIAL_CAPITAL} €")
    print("-" * 60)

    # BOUCLE TEMPORELLE
    for date in backtest_dates:
        prev_portfolio_val = virtual_state["portfolio_valuation"]
        
        # 1. On donne au moteur que ce qu'il a le droit de voir à cette date
        etf_data = build_etf_data_for_date(master_data, date)
        if not etf_data:
            continue
            
        # 2. Exécution des phases métier sur l'état virtuel
        intentions = evaluate_intentions(etfs, strategies, virtual_state, etf_data)
        debts_to_repay = recover_debts(virtual_state, intentions)
        execute_sells(intentions, virtual_state, etf_data)
        settle_repayments(debts_to_repay, virtual_state, etf_data)
        execute_buys(intentions, virtual_state, etf_data)
        cash_sweeping(intentions, virtual_state, etf_data)
        update_holds(intentions, virtual_state, etf_data)
        
        # 3. Reporting silencieux pour avoir l'update de valorisation
        generate_reporting(etfs, strategies, virtual_state, etf_data, intentions, prev_portfolio_val)

        day_perf = virtual_state['total_daily_pnl_eur']
        sign = "+" if day_perf >= 0 else ""
        
        # Affichage d'un résumé journalier
        print(f"[{date.strftime('%Y-%m-%d')}] Valorisation : {virtual_state['portfolio_valuation']:,.2f} € | Perf jour : {sign}{day_perf:.2f} € | Investi: {virtual_state['total_invested']/virtual_state['portfolio_valuation']*100:.1f}%")

        # Résumé des ordres du jour (si il y en a eu)
        for code, intent in intentions.items():
            if intent["action_type"] != "HOLD":
                print(f"    -> {code} : {intent['action_type']} {intent['shares_to_trade']} parts ({intent['reason']})")
                
        # Impression s'il y a eu des remboursements
        for debt in debts_to_repay:
             print(f"    -> REMBOURSEMENT : {debt['borrower']} rend à {debt['lender']}")

    print("-" * 60)
    print("📈 BILAN DU BACKTEST")
    total_profit = virtual_state['portfolio_valuation'] - INITIAL_CAPITAL
    perf_pct = (total_profit / INITIAL_CAPITAL) * 100
    print(f"Capital final : {virtual_state['portfolio_valuation']:,.2f} €")
    print(f"Plus-value    : {total_profit:+.2f} € ({perf_pct:+.2f} %)")
    print(f"Cash restant  : {virtual_state['total_cash']:,.2f} €")
    
if __name__ == "__main__":
    run_backtest()
