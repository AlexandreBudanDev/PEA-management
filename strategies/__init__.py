from typing import Callable
from strategies import buy_and_hold, walk_forward_volume, momentum_trend_guard

STRATEGY_RUNNERS: dict[str, Callable] = {
    "buy_and_hold": buy_and_hold.optimize,
    "walk_forward_volume_switch": walk_forward_volume.optimize,
    "momentum_trend_guard": momentum_trend_guard.optimize,
}


def get_strategy_runner(strategy_key: str) -> Callable:
    """Retourne la fonction optimize() correspondant au mot-clé."""
    if strategy_key not in STRATEGY_RUNNERS:
        raise KeyError(
            f"Stratégie inconnue '{strategy_key}'. Disponibles : {list(STRATEGY_RUNNERS.keys())}"
        )
    return STRATEGY_RUNNERS[strategy_key]