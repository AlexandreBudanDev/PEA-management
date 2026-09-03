import os
import sys
from datetime import datetime
import argparse
import yfinance as yf
import pandas as pd
import warnings
warnings.filterwarnings("ignore")

from jsonutils import load_json, save_json

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
DATA_DIR = os.path.join(BASE_DIR, "data")

GLOBAL_FILE = os.path.join(CONFIG_DIR, "global.json")
ETF_FILE = os.path.join(CONFIG_DIR, "etf.json")
STATE_FILE = os.path.join(DATA_DIR, "state.json")
ACTIONS_FILE = os.path.join(DATA_DIR, "latest_actions.json")


def fetch_latest_price(ticker: str) -> float:
    """Récupère le cours actuel pour initialiser la valeur de la part."""
    df = yf.download(ticker, period="5d", interval="1d", progress=False, auto_adjust=False)
    if not df.empty:
        if isinstance(df.columns, pd.MultiIndex):
            df = df.xs(ticker, level=1, axis=1) if ticker in df.columns.levels[1] else df.droplevel(1, axis=1)
        p = df["Adj Close"].iloc[-1] if "Adj Close" in df.columns else df["Close"].iloc[-1]
        return float(p)
    return 100.0


def reset_portfolio(force_capital: float = None):
    global_cfg = load_json(GLOBAL_FILE, default={})
    etf_cfg = load_json(ETF_FILE, default={})

    capital = force_capital if force_capital is not None else global_cfg.get("initial_total_capital", 10000.0)
    etfs = etf_cfg.get("etfs", {})

    print("\n" + "=" * 70)
    print(f"🔄 RÉINITIALISATION DU PORTEFEUILLE PEA")
    print(f"Capital de départ : {capital:.2f} € | Date : {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print("=" * 70)

    # Reconstruction complète du State
    new_state = {
        "version": "1.0.0",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_cash": round(capital, 2),
        "portfolio_valuation": round(capital, 2),
        "etfs": {}
    }

    initial_orders = []

    for code, info in etfs.items():
        weight = info.get("target_weight", 0.25)
        alloc_cash = capital * weight
        price = fetch_latest_price(code)

        new_state["etfs"][code] = {
            "shares_held": 0,
            "cash_allocated": round(alloc_cash, 2),
            "buy_stage": 0,
            "days_in_cash": 0,
            "last_close_price": round(price, 2),
            "current_valuation": round(alloc_cash, 2)
        }

        # Préparation de l'ordre d'achat initial de mise en place
        parts_initiales = int(alloc_cash / price)
        cout_estime = round(parts_initiales * price, 2)
        reliquat_cash = round(alloc_cash - cout_estime, 2)

        initial_orders.append({
            "ticker": code,
            "name": info.get("name", code),
            "strategy": info.get("strategy"),
            "signal": "🟢 ACHAT INITIAL (Mise en place)",
            "action_type": "BUY" if parts_initiales > 0 else "HOLD",
            "shares_held": 0,
            "shares_to_transact": parts_initiales,
            "current_price": round(price, 2),
            "estimated_cost": cout_estime,
            "current_cash_available": round(alloc_cash, 2),
            "remaining_cash_after": reliquat_cash,
            "drawdown_pct": 0.0,
            "reason": f"Allocation de départ ({int(weight*100)} % = {alloc_cash:.2f} €) -> Achat de {parts_initiales} part(s)."
        })

        print(f"✔ {code:<10} | Alloué : {alloc_cash:>8.2f} € ({int(weight*100):>2} %) | Cours : {price:>6.2f} € -> Ordre : {parts_initiales} part(s)")

    # Rapport d'actions initiales
    initial_actions_report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "has_pending_orders": True,
        "summary": {
            "portfolio_total_value": round(capital, 2),
            "total_cash_available": round(capital, 2),
            "pending_actions_count": len([o for o in initial_orders if o["action_type"] == "BUY"]),
            "total_etfs_tracked": len(etfs)
        },
        "actions": initial_orders
    }

    # Écriture atomique dans ./data
    save_json(STATE_FILE, new_state)
    save_json(ACTIONS_FILE, initial_actions_report)

    print("\n" + "-" * 70)
    print(f"✨ Nouveau fichier d'état généré  : {STATE_FILE}")
    print(f"✨ Nouveaux ordres de départ prêts: {ACTIONS_FILE}")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Remise à zéro du portefeuille PEA")
    parser.add_argument("--capital", type=float, default=None, help="Nouveau capital de départ (optionnel)")
    args = parser.parse_args()

    reset_portfolio(args.capital)