import sys
from datetime import datetime
import warnings
warnings.filterwarnings("ignore")

from services.config_loader import load_json, save_json, GLOBAL_FILE, ETF_FILE, STRATEGIES_FILE, STATE_FILE, ACTIONS_FILE
from services.state_manager import init_or_load_state
from services.execution_phases import (
    fetch_data,
    evaluate_intentions,
    recover_debts,
    execute_sells,
    settle_repayments,
    execute_buys,
    cash_sweeping,
    update_holds,
    generate_reporting
)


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

    print("\n" + "=" * 75)
    print(f"📡 ANALYSE PEA DU SOIR - {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("=" * 75)

    prev_portfolio_val = state.get("portfolio_valuation", 0.0)

    # ---------------------------------------------------------
    # EXÉCUTION DU MOTEUR D'ANALYSE ET DE TRANSACTION
    # ---------------------------------------------------------
    # Phase 0 : Récupération des données et évaluation des risques
    etf_data = fetch_data(etfs, strategies)
    
    # Phase 1 : Calcul des intentions natives de chaque ETF
    intentions = evaluate_intentions(etfs, strategies, state, etf_data)
    
    # Phase 2 : Appels de marges (recouvrement des dettes)
    debts_to_repay = recover_debts(state, intentions)
    
    # Phase 3 : Exécution des ventes
    execute_sells(intentions, state, etf_data)
    
    # Phase 4 : Transferts de trésorerie pour les dettes
    settle_repayments(debts_to_repay, state, etf_data)
    
    # Phase 5 : Exécution des achats
    execute_buys(intentions, state, etf_data)
    
    # Phase 6 : Optimisation de la trésorerie (balayage inactif)
    cash_sweeping(intentions, state, etf_data)
    
    # Phase 7 : Mise à jour des positions conservées
    update_holds(intentions, state, etf_data)

    # ---------------------------------------------------------
    # REPORTING & SYNTHÈSE
    # ---------------------------------------------------------
    actions_report = generate_reporting(etfs, strategies, state, etf_data, intentions, prev_portfolio_val)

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