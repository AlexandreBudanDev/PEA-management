import sys
from datetime import datetime
import warnings
warnings.filterwarnings("ignore")

from services.config_loader import load_json, save_json, GLOBAL_FILE, ETF_FILE, STRATEGIES_FILE, STATE_FILE, ACTIONS_FILE
from services.state_manager import init_or_load_state
from services.execution_phases import (
    phase_0_fetch_data,
    phase_1_evaluate_intentions,
    phase_2_recover_debts,
    phase_3_execute_sells,
    phase_4_settle_repayments,
    phase_5_execute_buys,
    phase_6_cash_sweeping,
    phase_7_update_holds,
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
    # EXÉCUTION DES PHASES DU MOTEUR
    # ---------------------------------------------------------
    etf_data = phase_0_fetch_data(etfs, strategies)
    intentions = phase_1_evaluate_intentions(etfs, strategies, state, etf_data)
    
    debts_to_repay = phase_2_recover_debts(state, intentions)
    
    phase_3_execute_sells(intentions, state, etf_data)
    phase_4_settle_repayments(debts_to_repay, state, etf_data)
    phase_5_execute_buys(intentions, state, etf_data)
    phase_6_cash_sweeping(intentions, state, etf_data)
    phase_7_update_holds(intentions, state, etf_data)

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