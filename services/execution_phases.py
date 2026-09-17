from datetime import datetime
from services.market_data import fetch_latest_data
from services.strategy_evaluator import evaluate_strategy, calculate_risk_factor
from services.portfolio import update_position_metrics


def fetch_data(etfs: dict, strategies: dict) -> dict:
    """
    Phase 0 : Récupération des données et évaluation des risques.
    Télécharge les données de marché (via yfinance) pour chaque ETF,
    calcule son drawdown actuel et évalue son facteur de risque (volatilité).
    """
    etf_data = {}
    for code, info in etfs.items():
        strat_info = strategies.get(code, {})
        signal_proxy = strat_info.get("signal_proxy", code)
        
        df = fetch_latest_data(code, signal_proxy)
        if df.empty:
            print(f"[!] Erreur de téléchargement des données de marché pour {code}")
            continue
            
        df["ATH"] = df["Price"].cummax()
        df["Drawdown"] = (df["Price"] - df["ATH"]) / df["ATH"]
        
        # Le facteur de risque sert plus tard pour déterminer vers quel ETF faire le "Cash Sweeping"
        risk = calculate_risk_factor(df)
        
        etf_data[code] = {
            "df": df,
            "last_price": float(df["Price"].iloc[-1]),
            "prev_close": float(df["Price"].iloc[-2]) if len(df) >= 2 else float(df["Price"].iloc[-1]),
            "last_vol": float(df["Signal_Volume"].iloc[-1]),
            "current_dd": float(df["Drawdown"].iloc[-1]),
            "daily_pct": float(df["Pct_Change"].iloc[-1]) if "Pct_Change" in df.columns and len(df) > 0 else 0.0,
            "risk": risk
        }
    return etf_data


def evaluate_intentions(etfs: dict, strategies: dict, state: dict, etf_data: dict) -> dict:
    """
    Phase 1 : Calcul des intentions natives.
    Fait tourner l'algorithme de stratégie de chaque ETF pour déterminer s'il
    doit acheter (BUY), vendre (SELL) ou attendre (HOLD).
    Pour ce calcul, le cash prêté à d'autres ETF est compté virtuellement.
    """
    intentions = {}
    for code, info in etfs.items():
        if code not in etf_data:
            continue
            
        strat_type = strategies.get(code, {}).get("strategy_type", info.get("strategy"))
        params = strategies.get(code, {}).get("parameters", {})
        
        etf_state = state["etfs"].get(code, {
            "shares_held": 0, "cash_allocated": 0.0, "buy_stage": 0, "days_in_cash": 0
        })
        
        # Calcul du cash virtuel (cash réel + l'argent prêté à d'autres ETF via Cash Sweeping)
        real_cash = etf_state.get("cash_allocated", 0.0)
        virtual_cash = real_cash
        for debt in state.get("internal_debts", []):
            if debt["lender"] == code and debt["borrower"] in etf_data:
                borrower_price = etf_data[debt["borrower"]]["last_price"]
                virtual_cash += debt["shares_held_for_debt"] * borrower_price
                
        # On injecte temporairement le cash virtuel pour évaluer l'algorithme
        etf_state["cash_allocated"] = virtual_cash
        
        d = etf_data[code]
        signal, action_type, shares_to_trade, estimated_cost, reason = evaluate_strategy(
            strat_type, d["df"], etf_state, params, d["last_price"], d["last_vol"], d["current_dd"]
        )
        
        # On remet le cash réel pour éviter la triche comptable
        etf_state["cash_allocated"] = real_cash
        
        intentions[code] = {
            "signal": signal,
            "action_type": action_type,
            "shares_to_trade": shares_to_trade,
            "reason": reason
        }
    return intentions


def recover_debts(state: dict, intentions: dict) -> list:
    """
    Phase 2 : Appels de marges (Recouvrement des dettes inter-ETF).
    Vérifie si un ETF qui avait prêté son argent inactif veut maintenant acheter.
    Si c'est le cas, on force l'emprunteur à vendre les parts achetées avec ce prêt
    pour générer le cash de remboursement.
    """
    internal_debts = state.get("internal_debts", [])
    active_debts = []
    debts_to_repay = []
    
    for debt in internal_debts:
        lender = debt["lender"]
        borrower = debt["borrower"]
        shares = debt["shares_held_for_debt"]
        
        # Si le prêteur veut acheter nativement
        if lender in intentions and intentions[lender]["action_type"] == "BUY":
            if borrower in intentions:
                b_intent = intentions[borrower]
                # L'emprunteur est forcé de vendre
                if b_intent["action_type"] == "SELL":
                    b_intent["shares_to_trade"] += shares
                    b_intent["reason"] += f" (+ Vente forcée de {shares} parts pour rembourser {lender}.)"
                else:
                    b_intent["action_type"] = "SELL"
                    b_intent["shares_to_trade"] = shares
                    b_intent["signal"] = f"🔴 VENTE FORCÉE (REMBOURSEMENT)"
                    b_intent["reason"] = f"Remboursement de la dette envers {lender} ({shares} parts)."
                debts_to_repay.append(debt)
            else:
                active_debts.append(debt)
        else:
            # Le prêt court toujours
            active_debts.append(debt)
            
    state["internal_debts"] = active_debts
    return debts_to_repay


def execute_sells(intentions: dict, state: dict, etf_data: dict):
    """
    Phase 3 : Exécution de toutes les ventes (Natives + Forcées).
    Les ETFs qui vendent transforment leurs parts en cash.
    """
    for code in list(intentions.keys()):
        intent = intentions[code]
        if intent["action_type"] == "SELL" and intent["shares_to_trade"] > 0:
            etf_state = state["etfs"][code]
            d = etf_data[code]
            cost = intent["shares_to_trade"] * d["last_price"]
            
            state["etfs"][code] = update_position_metrics(
                etf_state, intent["signal"], "SELL", intent["shares_to_trade"], cost,
                d["last_price"], d["prev_close"], d["daily_pct"]
            )
            intent["executed"] = True
            state["etfs"][code]["buy_stage"] = 0
            state["etfs"][code]["days_in_cash"] = 0


def settle_repayments(debts_to_repay: list, state: dict, etf_data: dict):
    """
    Phase 4 : Transferts de trésorerie.
    On déplace formellement le cash de la poche de l'emprunteur vers la poche du prêteur.
    L'ETF prêteur retrouve ainsi son pouvoir d'achat pour exécuter son propre ordre.
    """
    for debt in debts_to_repay:
        lender = debt["lender"]
        borrower = debt["borrower"]
        shares = debt["shares_held_for_debt"]
        
        if borrower in etf_data:
            recovered_cash = shares * etf_data[borrower]["last_price"]
            state["etfs"][borrower]["cash_allocated"] -= recovered_cash
            state["etfs"][lender]["cash_allocated"] += recovered_cash
            print(f"[!] DETTE RECOUVREE : {borrower} rend {recovered_cash:.2f} € à {lender} suite à la vente de {shares} parts.")


def execute_buys(intentions: dict, state: dict, etf_data: dict):
    """
    Phase 5 : Exécution de tous les achats.
    Puisque les dettes sont réglées, le pouvoir d'achat affiché est réel.
    """
    for code in list(intentions.keys()):
        intent = intentions[code]
        if intent["action_type"] == "BUY":
            etf_state = state["etfs"][code]
            d = etf_data[code]
            
            # Recalcul de sûreté au cas où le cash récupéré d'une dette aurait varié à la baisse
            affordable_shares = int(etf_state["cash_allocated"] / d["last_price"])
            shares_to_buy = min(intent["shares_to_trade"], affordable_shares)
            
            if shares_to_buy > 0:
                cost = shares_to_buy * d["last_price"]
                state["etfs"][code] = update_position_metrics(
                    etf_state, intent["signal"], "BUY", shares_to_buy, cost,
                    d["last_price"], d["prev_close"], d["daily_pct"]
                )
                intent["shares_to_trade"] = shares_to_buy
                intent["executed"] = True

                # Persistance du palier d'achat (buy_stage)
                sig = intent.get("signal", "")
                if "PALIER 3" in sig:
                    state["etfs"][code]["buy_stage"] = 3
                elif "PALIER 2" in sig:
                    state["etfs"][code]["buy_stage"] = 2
                elif "PALIER 1" in sig:
                    state["etfs"][code]["buy_stage"] = 1
                elif "BULL" in sig or "TIME STOP" in sig:
                    state["etfs"][code]["buy_stage"] = 0
            else:
                intent["action_type"] = "HOLD"
                intent["shares_to_trade"] = 0
                intent["reason"] = "Fonds insuffisants pour exécuter l'achat."


def cash_sweeping(intentions: dict, state: dict, etf_data: dict):
    """
    Phase 6 : Optimisation de la trésorerie (Cash Sweeping inter-ETF).
    Cherche l'ETF avec le profil le moins risqué pour y investir la totalité
    du cash dormant (provenant d'autres ETF qui n'achètent pas).
    """
    valid_borrowers = [
        c for c in etf_data.keys() 
        if intentions.get(c, {}).get("action_type") != "SELL"
    ]
    
    if valid_borrowers:
        # Sélection du "meilleur" emprunteur basé sur la volatilité la plus faible
        best_borrower = min(valid_borrowers, key=lambda c: etf_data[c]["risk"])
        borrower_price = etf_data[best_borrower]["last_price"]
        
        for code, intent in intentions.items():
            if intent["action_type"] != "BUY" and code != best_borrower:
                lender_cash = state["etfs"][code]["cash_allocated"]
                if lender_cash >= borrower_price:
                    # L'emprunteur peut s'offrir des parts
                    shares_to_sweep = int(lender_cash / borrower_price)
                    cost = shares_to_sweep * borrower_price
                    
                    # Transfert du cash
                    state["etfs"][code]["cash_allocated"] -= cost
                    state["etfs"][best_borrower]["cash_allocated"] += cost
                    
                    # Achat au nom de l'emprunteur
                    state["etfs"][best_borrower] = update_position_metrics(
                        state["etfs"][best_borrower], 
                        f"🔵 SWEEPING ACHAT (pour {code})", "BUY", shares_to_sweep, cost,
                        borrower_price, etf_data[best_borrower]["prev_close"], etf_data[best_borrower]["daily_pct"]
                    )
                    
                    # Enregistrement officiel de la dette dans le portefeuille
                    state["internal_debts"].append({
                        "lender": code,
                        "borrower": best_borrower,
                        "amount_eur": cost,
                        "shares_held_for_debt": shares_to_sweep
                    })
                    
                    print(f"[!] CASH SWEEPING : {code} prête {cost:.2f} € à {best_borrower} (achat de {shares_to_sweep} parts).")
                    
                    # Mise à jour du rapport de transaction pour l'utilisateur
                    b_intent = intentions[best_borrower]
                    if b_intent["action_type"] == "HOLD":
                        b_intent["action_type"] = "BUY"
                        b_intent["signal"] = "🔵 SWEEPING ACHAT"
                        b_intent["shares_to_trade"] = shares_to_sweep
                        b_intent["reason"] = f"Achat via cash inactif de {code}."
                    else:
                        b_intent["shares_to_trade"] += shares_to_sweep
                        b_intent["reason"] += f" (+ Sweeping {shares_to_sweep} parts pour {code})."


def update_holds(intentions: dict, state: dict, etf_data: dict):
    """
    Phase 7 : Mise à jour financière des positions conservées.
    Même sans transactions, les portefeuilles fluctuent et il faut recalculer
    les PnL (plus/moins-values latentes et journalières).
    """
    for code in list(intentions.keys()):
        intent = intentions[code]
        if intent["action_type"] == "HOLD" and not intent.get("executed"):
            etf_state = state["etfs"][code]
            d = etf_data[code]
            state["etfs"][code] = update_position_metrics(
                etf_state, intent["signal"], "HOLD", 0, 0.0,
                d["last_price"], d["prev_close"], d["daily_pct"]
            )


def generate_reporting(etfs: dict, strategies: dict, state: dict, etf_data: dict, intentions: dict, prev_portfolio_val: float) -> dict:
    """
    Génère le dictionnaire JSON de bilan de la journée et met à jour
    le grand total du portefeuille.
    """
    actions_report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "has_pending_orders": False,
        "summary": {
            "portfolio_total_value": 0.0,
            "total_cash_available": 0.0,
            "pending_actions_count": 0,
            "total_etfs_tracked": len(etfs)
        },
        "actions": []
    }
    
    total_portfolio_val = 0.0
    total_cash_val = 0.0
    total_invested_val = 0.0
    total_daily_pnl_val = 0.0
    total_unrealized_pnl_val = 0.0

    for code, info in etfs.items():
        if code not in etf_data:
            continue
        
        etf_state = state["etfs"][code]
        d = etf_data[code]
        intent = intentions[code]
        
        total_portfolio_val += etf_state["current_valuation"]
        total_cash_val += etf_state.get("cash_allocated", 0.0)
        total_invested_val += (etf_state["shares_held"] * d["last_price"])
        total_daily_pnl_val += etf_state.get("daily_pnl_eur", 0.0)
        total_unrealized_pnl_val += etf_state.get("unrealized_pnl_eur", 0.0)
        
        action_entry = {
            "ticker": code,
            "name": info.get("name", code),
            "strategy": strategies.get(code, {}).get("strategy_type", info.get("strategy")),
            "signal": intent["signal"],
            "action_type": intent["action_type"],
            "shares_held": etf_state.get("shares_held", 0),
            "shares_to_transact": intent["shares_to_trade"],
            "shares_after_transact": etf_state.get("shares_held", 0),
            "pru": round(etf_state.get("pru", 0.0), 4),
            "current_price": round(d["last_price"], 2),
            "estimated_cost": intent["shares_to_trade"] * d["last_price"],
            "current_cash_available": round(etf_state.get("cash_allocated", 0.0), 2),
            "remaining_cash_after": round(etf_state.get("cash_allocated", 0.0), 2),
            "drawdown_pct": round(d["current_dd"] * 100, 2),
            "daily_pnl_eur": etf_state.get("daily_pnl_eur", 0.0),
            "daily_pnl_pct": etf_state.get("daily_pnl_pct", 0.0),
            "unrealized_pnl_eur": etf_state.get("unrealized_pnl_eur", 0.0),
            "unrealized_pnl_pct": etf_state.get("unrealized_pnl_pct", 0.0),
            "reason": intent["reason"]
        }

        if intent["action_type"] != "HOLD":
            actions_report["has_pending_orders"] = True
            actions_report["summary"]["pending_actions_count"] += 1

        actions_report["actions"].append(action_entry)

        pnl_sign = "+" if action_entry["unrealized_pnl_eur"] >= 0 else ""
        daily_sign = "+" if action_entry["daily_pnl_eur"] >= 0 else ""
        daily_pct_sign = "+" if action_entry["daily_pnl_pct"] >= 0 else ""
        unrealized_pct_sign = "+" if action_entry["unrealized_pnl_pct"] >= 0 else ""

        print(f"\n-> {code} [{info.get('name')}]")
        print(f"   Prix : {d['last_price']:.2f} € | Var. jour : {daily_pct_sign}{action_entry['daily_pnl_pct']:.2f} % ({action_entry['daily_pnl_eur']:+.2f} €)")
        if action_entry["shares_held"] > 0:
            print(f"   Parts : {action_entry['shares_held']} | PRU : {action_entry['pru']:.2f} € | PnL latent : {action_entry['unrealized_pnl_eur']:+.2f} € ({unrealized_pct_sign}{action_entry['unrealized_pnl_pct']:.2f} %)")
        else:
            print("   Position : 100 % Cash (0 part)")
        print(f"   Drawdown : {action_entry['drawdown_pct']:+.2f} %")
        print(f"   Signal : {intent['signal']}")
        print(f"   Action : {intent['action_type']} {intent['shares_to_trade']} parts ({intent['reason']})")


    total_daily_pnl_pct = round((total_daily_pnl_val / prev_portfolio_val) * 100, 2) if prev_portfolio_val > 0 else 0.0
    total_unrealized_pnl_pct = round((total_unrealized_pnl_val / total_invested_val) * 100, 2) if total_invested_val > 0 else 0.0

    state["total_cash"] = round(total_cash_val, 2)
    state["total_invested"] = round(total_invested_val, 2)
    state["portfolio_valuation"] = round(total_portfolio_val, 2)
    state["total_daily_pnl_eur"] = round(total_daily_pnl_val, 2)
    state["total_daily_pnl_pct"] = total_daily_pnl_pct
    state["total_unrealized_pnl_eur"] = round(total_unrealized_pnl_val, 2)
    state["total_unrealized_pnl_pct"] = total_unrealized_pnl_pct
    state["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    actions_report["summary"]["portfolio_total_value"] = state["portfolio_valuation"]
    actions_report["summary"]["total_cash_available"] = state["total_cash"]
    actions_report["summary"]["total_invested"] = state["total_invested"]
    actions_report["summary"]["total_daily_pnl_eur"] = state["total_daily_pnl_eur"]
    actions_report["summary"]["total_daily_pnl_pct"] = state["total_daily_pnl_pct"]
    actions_report["summary"]["total_unrealized_pnl_eur"] = state["total_unrealized_pnl_eur"]
    actions_report["summary"]["total_unrealized_pnl_pct"] = state["total_unrealized_pnl_pct"]

    return actions_report
