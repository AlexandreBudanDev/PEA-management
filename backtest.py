import os
import sys
import argparse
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
    update_holds,
    generate_reporting
)


def fetch_historical_data(etfs: dict, strategies: dict) -> dict:
    """Télécharge 2 ans de données pour couvrir de longs backtests et les moyennes."""
    start_str = (pd.Timestamp.today() - pd.DateOffset(years=2)).strftime("%Y-%m-%d")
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


def run_backtest(period: str):
    # Correspondance de la période en nombre de jours de bourse approximatifs
    period_days_map = {
        "1m": 22,
        "3m": 65,
        "6m": 130,
        "1y": 252
    }
    num_days = period_days_map.get(period, 22)

    # Création du dossier logs/backtest/
    os.makedirs("logs/backtest", exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = f"logs/backtest/backtest_{period}_{timestamp}.log"
    
    original_stdout = sys.stdout
    
    print(f"🚀 Démarrage du Backtest PEA (Période: {period} = ~{num_days} jours ouvrés)")
    print(f"📄 Les résultats détaillés seront enregistrés dans : {log_file}")
    print("⏳ Traitement en cours...")
    
    etf_cfg = load_json(ETF_FILE, default={})
    strat_cfg = load_json(STRATEGIES_FILE, default={})
    etfs = etf_cfg.get("etfs", {})
    strategies = strat_cfg.get("strategies", {})

    master_data = fetch_historical_data(etfs, strategies)
    if not master_data:
        print("[!] Erreur: Aucune donnée de marché récupérée.")
        return

    first_ticker = list(master_data.keys())[0]
    all_dates = master_data[first_ticker].index
    
    if len(all_dates) < num_days:
        print(f"[!] Pas assez d'historique pour couvrir {period}.")
        return
        
    backtest_dates = all_dates[-num_days:]

    # Redirection de la sortie vers le fichier log
    with open(log_file, "w") as f_log:
        sys.stdout = f_log
        
        print(f"🚀 RAPPORT DE BACKTEST PEA - Période: {period}")
        print(f"Généré le : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 60)

        INITIAL_CAPITAL = 10000.0
        cash_per_etf = INITIAL_CAPITAL / len(etfs)
        
        # ----------------------------------------------------
        # CALCUL DU BENCHMARK PASSIF (BUY & HOLD)
        # ----------------------------------------------------
        first_date = backtest_dates[0]
        last_date = backtest_dates[-1]
        
        benchmark_etf = {}
        benchmark_leftover_cash = 0.0
        for code in etfs:
            start_price = float(master_data[code].loc[:first_date]["Price"].iloc[-1])
            shares = int(cash_per_etf / start_price)
            cost = shares * start_price
            leftover = cash_per_etf - cost
            benchmark_etf[code] = {
                "start_price": start_price,
                "shares": shares,
                "leftover": leftover
            }
            benchmark_leftover_cash += leftover

        benchmark_final_value = benchmark_leftover_cash
        for code in etfs:
            end_price = float(master_data[code].loc[:last_date]["Price"].iloc[-1])
            benchmark_etf[code]["end_price"] = end_price
            benchmark_etf[code]["final_value"] = benchmark_etf[code]["shares"] * end_price + benchmark_etf[code]["leftover"]
            benchmark_final_value += benchmark_etf[code]["shares"] * end_price
        # ----------------------------------------------------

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
            
            etf_data = build_etf_data_for_date(master_data, date)
            if not etf_data:
                continue
                
            intentions = evaluate_intentions(etfs, strategies, virtual_state, etf_data)
            debts_to_repay = recover_debts(virtual_state, intentions)
            execute_sells(intentions, virtual_state, etf_data)
            settle_repayments(debts_to_repay, virtual_state, etf_data)
            execute_buys(intentions, virtual_state, etf_data)
            update_holds(intentions, virtual_state, etf_data)
            
            generate_reporting(etfs, strategies, virtual_state, etf_data, intentions, prev_portfolio_val)

            day_perf = virtual_state['total_daily_pnl_eur']
            sign = "+" if day_perf >= 0 else ""
            
            print(f"[{date.strftime('%Y-%m-%d')}] Val: {virtual_state['portfolio_valuation']:,.2f} € | Perf: {sign}{day_perf:.2f} € | Investi: {virtual_state['total_invested']/virtual_state['portfolio_valuation']*100:.1f}%")

            for code, intent in intentions.items():
                if intent["action_type"] != "HOLD":
                    print(f"    -> {code} : {intent['action_type']} {intent['shares_to_trade']} parts ({intent['reason']})")
                    
            for debt in debts_to_repay:
                 print(f"    -> REMBOURSEMENT : {debt['borrower']} rend à {debt['lender']}")

        print("-" * 75)
        print("📈 BILAN GLOBAL DU BACKTEST")
        print("-" * 75)
        total_profit = virtual_state['portfolio_valuation'] - INITIAL_CAPITAL
        perf_pct = (total_profit / INITIAL_CAPITAL) * 100
        
        bench_profit = benchmark_final_value - INITIAL_CAPITAL
        bench_perf_pct = (bench_profit / INITIAL_CAPITAL) * 100
        
        alpha = total_profit - bench_profit
        alpha_sign = "+" if alpha >= 0 else ""

        print(f"Moteur Stratégie       : {virtual_state['portfolio_valuation']:,.2f} € ({perf_pct:+.2f} %)")
        print(f"Benchmark Passif Panier: {benchmark_final_value:,.2f} € ({bench_perf_pct:+.2f} %)")
        print(f"Différence (Alpha)     : {alpha_sign}{alpha:.2f} € par rapport au Panier Passif")
        print(f"Cash final non investi : {virtual_state['total_cash']:,.2f} €")

        print("\n" + "=" * 75)
        print(f"📊 COMPARATIF PAR ETF (Allocation initiale : {cash_per_etf:,.0f} € / ETF)")
        print("=" * 75)
        print(f"{'ETF':<10} | {'Stratégie':<18} | {'Passif Buy&Hold':<18} | {'Alpha':<12} | {'Variation Cours':<15}")
        print("-" * 80)
        
        for code in etfs:
            start_p = benchmark_etf[code]["start_price"]
            end_p = benchmark_etf[code]["end_price"]
            price_change_pct = ((end_p - start_p) / start_p) * 100 if start_p else 0
            
            strat_val = virtual_state["etfs"][code]["current_valuation"]
            strat_pct = ((strat_val - cash_per_etf) / cash_per_etf) * 100
            
            bench_val = benchmark_etf[code]["final_value"]
            bench_pct = ((bench_val - cash_per_etf) / cash_per_etf) * 100
            
            diff_alpha = strat_val - bench_val
            diff_sign = "+" if diff_alpha >= 0 else ""
            
            print(f"{code:<10} | {strat_val:>8.2f} € ({strat_pct:>+6.2f}%) | {bench_val:>8.2f} € ({bench_pct:>+6.2f}%) | {diff_sign}{diff_alpha:>7.2f} €  | {price_change_pct:>+6.2f}% ({start_p:.2f}€ -> {end_p:.2f}€)")

        print("\n" + "=" * 75)
        print(f"💡 SIMULATION : 100% DU CAPITAL ({INITIAL_CAPITAL:,.0f} €) EN PASSIF SUR UN SEUL ETF")
        print("=" * 75)
        for code in etfs:
            start_p = benchmark_etf[code]["start_price"]
            end_p = benchmark_etf[code]["end_price"]
            shares_100 = int(INITIAL_CAPITAL / start_p)
            leftover_100 = INITIAL_CAPITAL - (shares_100 * start_p)
            val_100 = shares_100 * end_p + leftover_100
            pnl_100 = val_100 - INITIAL_CAPITAL
            pct_100 = (pnl_100 / INITIAL_CAPITAL) * 100
            print(f"   {code:<10} : {val_100:,.2f} € ({pct_100:+.2f} %) | P&L: {pnl_100:+.2f} €")
        print("-" * 75)
        
    # Restauration de la sortie standard
    sys.stdout = original_stdout
    print("✅ Backtest terminé avec succès !")
    print(f"\n📈 BILAN SYNTHÉTIQUE ({period.upper()}) :")
    print(f"  • Moteur Stratégie       : {virtual_state['portfolio_valuation']:,.2f} € ({perf_pct:+.2f} %)")
    print(f"  • Benchmark Passif Panier: {benchmark_final_value:,.2f} € ({bench_perf_pct:+.2f} %)")
    print(f"  • Alpha Global           : {alpha_sign}{alpha:.2f} €")
    print(f"\n📊 Comparatif par ETF (Stratégie vs Passif avec {cash_per_etf:,.0f} €) :")
    for code in etfs:
        s_val = virtual_state["etfs"][code]["current_valuation"]
        s_pct = ((s_val - cash_per_etf) / cash_per_etf) * 100
        b_val = benchmark_etf[code]["final_value"]
        b_pct = ((b_val - cash_per_etf) / cash_per_etf) * 100
        d_alpha = s_val - b_val
        d_sign = "+" if d_alpha >= 0 else ""
        print(f"  • {code:<10} : Strat {s_val:,.2f} € ({s_pct:+.2f}%) vs Passif {b_val:,.2f} € ({b_pct:+.2f}%) -> Alpha: {d_sign}{d_alpha:.2f} €")
    print(f"\n📄 Rapport complet disponible dans : {log_file}")
    
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Moteur de Backtest PEA")
    parser.add_argument("--period", type=str, default="1m", choices=["1m", "3m", "6m", "1y"], help="Période du backtest (1m, 3m, 6m, 1y)")
    args = parser.parse_args()
    
    run_backtest(args.period)
