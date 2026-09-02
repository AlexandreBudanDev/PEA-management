import os
from datetime import datetime
import pandas as pd
from jsonutils import load_json, save_json
from strategies import get_strategy_runner

CONFIG_DIR = os.path.join(os.path.dirname(__file__), "config")
ETF_FILE = os.path.join(CONFIG_DIR, "etf.json")
GLOBAL_FILE = os.path.join(CONFIG_DIR, "global.json")
STRATEGIES_FILE = os.path.join(CONFIG_DIR, "strategies.json")


def optimize_all():
    global_cfg = load_json(GLOBAL_FILE, default={})
    etf_cfg = load_json(ETF_FILE, default={})

    initial_total_cap = global_cfg.get("initial_total_capital", 10000.0)
    rf_rate = global_cfg.get("risk_free_rate_annual", 0.02)
    end_date = pd.to_datetime(datetime.now().strftime("%Y-%m-%d"))

    output = {
        "version": "1.0.0",
        "description": "Stratégies d'action et hyperparamètres optimisés par ETF",
        "last_updated": datetime.now().strftime("%Y-%m-%d"),
        "strategies": {}
    }

    print("🚀 Début de l'optimisation modulaire...")

    for code, info in etf_cfg.get("etfs", {}).items():
        strat_key = info.get("strategy")
        signal_proxy = info.get("signal_proxy", code)
        target_weight = info.get("target_weight", 0.25)
        
        # Calcul du capital réel dédié à cet ETF
        allocated_capital = initial_total_cap * target_weight

        print(f"\n▶ Analyse de {code} [{strat_key}] (Poids : {int(target_weight*100)} % -> {allocated_capital:.2f} € | Proxy: {signal_proxy})...")

        optimize_fn = get_strategy_runner(strat_key)
        result = optimize_fn(
            ticker=code,
            signal_proxy=signal_proxy,
            initial_capital=allocated_capital,
            risk_free_rate=rf_rate,
            end_date=end_date
        )

        output["strategies"][code] = result
        metric = result.get("last_optimization_metric", {})
        print(f"✔ {code} calibré (Sharpe : {metric.get('mean_sharpe')}, Alpha : {metric.get('mean_alpha_pts')} pts).")

    save_json(STRATEGIES_FILE, output)
    print(f"\n🎉 Fichier {STRATEGIES_FILE} mis à jour avec succès.")


if __name__ == "__main__":
    optimize_all()