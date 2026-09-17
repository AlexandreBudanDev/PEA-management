def update_position_metrics(
    etf_state: dict,
    signal: str,
    action_type: str,
    shares_to_trade: int,
    estimated_cost: float,
    last_price: float,
    prev_close_price: float,
    daily_pct: float
) -> dict:
    """
    Met à jour les métriques financières de la position (PRU, PnL, cash).
    """
    shares_held = etf_state.get("shares_held", 0)
    cash_avail = etf_state.get("cash_allocated", 0.0)
    days_in_cash = etf_state.get("days_in_cash", 0)

    # Récupération du PRU existant (avec fallback propre)
    old_pru = float(etf_state.get("pru", 0.0))
    if old_pru <= 0.0 and shares_held > 0:
        old_pru = float(etf_state.get("last_close_price", last_price))

    # Mise à jour de l'état avec l'action du jour
    if action_type == "BUY":
        new_shares = shares_held + shares_to_trade
        etf_state["shares_held"] = new_shares
        etf_state["cash_allocated"] = round(cash_avail - estimated_cost, 2)
        if new_shares > 0:
            total_invested_cost = (shares_held * old_pru) + (shares_to_trade * last_price)
            pru = round(total_invested_cost / new_shares, 4)
        else:
            pru = 0.0

        if "PALIER 1" in signal:
            etf_state["buy_stage"] = 1
        elif "PALIER 2" in signal:
            etf_state["buy_stage"] = 2
        elif "PALIER 3" in signal:
            etf_state["buy_stage"] = 3
        else:
            etf_state["buy_stage"] = 0
            
    elif action_type == "SELL":
        new_shares = shares_held - shares_to_trade
        etf_state["shares_held"] = new_shares
        etf_state["cash_allocated"] = round(cash_avail + estimated_cost, 2)
        pru = old_pru if new_shares > 0 else 0.0
        if etf_state["shares_held"] == 0:
            etf_state["buy_stage"] = 0
            
    else:
        new_shares = shares_held
        pru = old_pru if new_shares > 0 else 0.0

    new_cash = etf_state.get("cash_allocated", 0.0)

    # Calcul de la plus-value latente (Unrealized PnL)
    if new_shares > 0 and pru > 0:
        unrealized_pnl_eur = round((last_price - pru) * new_shares, 2)
        unrealized_pnl_pct = round(((last_price - pru) / pru) * 100, 2)
        if abs(unrealized_pnl_eur) < 0.005:
            unrealized_pnl_eur = 0.0
        if abs(unrealized_pnl_pct) < 0.005:
            unrealized_pnl_pct = 0.0
    else:
        unrealized_pnl_eur = 0.0
        unrealized_pnl_pct = 0.0

    # Calcul de la variation journalière
    daily_pnl_eur = round(shares_held * (last_price - prev_close_price), 2)
    daily_pnl_pct = round(daily_pct * 100, 2)

    # Mise à jour des valorisations
    invested_val = round(new_shares * last_price, 2)
    etf_valuation = round(invested_val + new_cash, 2)

    etf_state["pru"] = round(pru, 4)
    etf_state["last_close_price"] = last_price
    etf_state["current_valuation"] = etf_valuation
    etf_state["unrealized_pnl_eur"] = unrealized_pnl_eur
    etf_state["unrealized_pnl_pct"] = unrealized_pnl_pct
    etf_state["daily_pnl_eur"] = daily_pnl_eur
    etf_state["daily_pnl_pct"] = daily_pnl_pct

    if new_cash > 0:
        etf_state["days_in_cash"] = days_in_cash + 1
    else:
        etf_state["days_in_cash"] = 0

    return etf_state
