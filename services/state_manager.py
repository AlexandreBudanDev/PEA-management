import os
from datetime import datetime
from services.config_loader import load_json, save_json, STATE_FILE


def init_or_load_state(global_cfg: dict, etf_cfg: dict) -> dict:
    """Charge l'état existant ou initialise un premier portefeuille équilibré."""
    if os.path.exists(STATE_FILE):
        return load_json(STATE_FILE)

    total_cap = global_cfg.get("initial_total_capital", 10000.0)
    state = {
        "version": "1.0.0",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_cash": total_cap,
        "portfolio_valuation": total_cap,
        "etfs": {}
    }

    for code, info in etf_cfg.get("etfs", {}).items():
        weight = info.get("target_weight", 0.25)
        alloc_cash = total_cap * weight
        state["etfs"][code] = {
            "shares_held": 0,
            "cash_allocated": alloc_cash,
            "pru": 0.0,
            "buy_stage": 0,
            "days_in_cash": 0,
            "last_close_price": 0.0,
            "current_valuation": alloc_cash,
            "unrealized_pnl_eur": 0.0,
            "unrealized_pnl_pct": 0.0,
            "daily_pnl_eur": 0.0,
            "daily_pnl_pct": 0.0
        }

    save_json(STATE_FILE, state)
    return state
