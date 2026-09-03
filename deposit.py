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


def fetch_current_prices(tickers: list) -> dict:
    """Récupère le dernier cours de clôture pour chaque ETF."""
    prices = {}
    for ticker in tickers:
        df = yf.download(ticker, period="5d", interval="1d", progress=False, auto_adjust=False)
        if not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                df = df.xs(ticker, level=1, axis=1) if ticker in df.columns.levels[1] else df.droplevel(1, axis=1)
            p = df["Adj Close"].iloc[-1] if "Adj Close" in df.columns else df["Close"].iloc[-1]
            prices[ticker] = float(p)
    return prices


def process_deposit(deposit_amount: float):
    global_cfg = load_json(GLOBAL_FILE, default={})
    etf_cfg = load_json(ETF_FILE, default={})
    
    if not os.path.exists(STATE_FILE):
        print("[!] Le fichier data/state.json est introuvable. Exécute 'make daily' d'abord.")
        sys.exit(1)

    state = load_json(STATE_FILE)
    etfs = etf_cfg.get("etfs", {})
    tickers = list(etfs.keys())

    print(f"\n📥 INJECTION D'APPORT PEA : +{deposit_amount:.2f} €")
    print("=" * 70)

    # 1. Mise à jour des cours actuels
    prices = fetch_current_prices(tickers)
    total_val_before = 0.0

    for code, info in etfs.items():
        st = state["etfs"].get(code, {"shares_held": 0, "cash_allocated": 0.0})
        p = prices.get(code, st.get("last_close_price", 1.0))
        st["last_close_price"] = p
        st["current_valuation"] = round((st["shares_held"] * p) + st["cash_allocated"], 2)
        state["etfs"][code] = st
        total_val_before += st["current_valuation"]

    target_total_val = total_val_before + deposit_amount

    # 2. Calcul du déficit d'allocation (Target Gap)
    gaps = []
    for code, info in etfs.items():
        st = state["etfs"][code]
        w = info.get("target_weight", 0.25)
        ideal_val = target_total_val * w
        deficit = ideal_val - st["current_valuation"]
        gaps.append({
            "code": code,
            "name": info.get("name", code),
            "target_weight": w,
            "current_val": st["current_valuation"],
            "ideal_val": ideal_val,
            "deficit": deficit,
            "price": prices[code]
        })

    # Tri par déficit décroissant (les plus sous-pondérés en premier)
    gaps.sort(key=lambda x: x["deficit"], reverse=True)

    remaining_deposit = deposit_amount
    allocated_orders = []

    # 3. Attribution des parts entières
    for item in gaps:
        code = item["code"]
        price = item["price"]
        st = state["etfs"][code]

        # Calcul des parts achetables avec le budget restant
        shares_to_buy = int(min(max(item["deficit"], 0), remaining_deposit) / price)

        # Si le déficit seul ne permet pas d'acheter 1 part mais qu'on a le budget
        if shares_to_buy == 0 and remaining_deposit >= price and item["deficit"] > 0:
            shares_to_buy = int(remaining_deposit / price)

        if shares_to_buy > 0:
            cost = shares_to_buy * price
            remaining_deposit -= cost
            st["shares_held"] += shares_to_buy
            st["current_valuation"] = round((st["shares_held"] * price) + st["cash_allocated"], 2)

            allocated_orders.append({
                "ticker": code,
                "name": item["name"],
                "shares_to_buy": shares_to_buy,
                "price": price,
                "cost": round(cost, 2)
            })

    # Le reliquat non convertible en parts est affecté à la poche cash de l'ETF le plus sous-pondéré
    top_underallocated = gaps[0]["code"]
    state["etfs"][top_underallocated]["cash_allocated"] = round(
        state["etfs"][top_underallocated]["cash_allocated"] + remaining_deposit, 2
    )

    # Mise à jour globale du state
    total_val_after = sum(st["current_valuation"] for st in state["etfs"].values())
    total_cash_after = sum(st["cash_allocated"] for st in state["etfs"].values())

    state["portfolio_valuation"] = round(total_val_after, 2)
    state["total_cash"] = round(total_cash_after, 2)
    state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    save_json(STATE_FILE, state)

    # 4. Génération des ordres dans latest_actions.json
    actions_report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "has_pending_orders": len(allocated_orders) > 0,
        "summary": {
            "portfolio_total_value": state["portfolio_valuation"],
            "total_cash_available": state["total_cash"],
            "deposit_injected": deposit_amount,
            "reliquat_in_cash": round(remaining_deposit, 2)
        },
        "actions": []
    }

    for order in allocated_orders:
        actions_report["actions"].append({
            "ticker": order["ticker"],
            "name": order["name"],
            "signal": "🟢 ACHAT (APPORT MENSUEL)",
            "action_type": "BUY",
            "shares_to_transact": order["shares_to_buy"],
            "current_price": round(order["price"], 2),
            "estimated_cost": order["cost"],
            "reason": f"Rééquilibrage suite apport mensuel ({order['shares_to_buy']} part(s))."
        })
        print(f"✔ Ordre préparé : ACHETER {order['shares_to_buy']} part(s) de {order['ticker']} (~{order['cost']:.2f} €)")

    if remaining_deposit > 0:
        print(f"ℹ Reliquat non investi : {remaining_deposit:.2f} € (crédité sur le cash de {top_underallocated})")

    save_json(ACTIONS_FILE, actions_report)
    print(f"\n✔ data/state.json mis à jour")
    print(f"✔ data/latest_actions.json prêt pour exécution sur le courtier\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Injection d'un apport mensuel avec Smart Rebalancing")
    parser.add_argument("--amount", type=float, default=None, help="Montant de l'apport (par défaut: valeur de global.json)")
    args = parser.parse_args()

    cfg = load_json(GLOBAL_FILE, default={})
    amt = args.amount if args.amount is not None else cfg.get("monthly_deposit", 150.0)
    process_deposit(amt)