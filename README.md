# PEA Quantitative Optimization & Automation Engine

Moteur d'allocation d'actifs et de signaux quantitatifs pour Plan d'Épargne en Actions (PEA). Le système sépare une gestion indicielle de long terme et une gestion tactique sur les volumes européens.

---

## 1. Architecture du portefeuille (Core / Satellite)

* **Poche Coeur (75 %)** :
  * MSCI World (`EWLD.PA` via proxy `URTH`)
  * Nasdaq 100 (`PUST.PA` via proxy `QQQ`)
  * Asie Émergente (`PAASI.PA` via proxy `EEM`)
* **Poche Satellite (25 %)** :
  * CAC 40 (`CACC.PA`) : bascule dynamique titres/espèces.

---

## 2. Logique algorithmique

* **Walk-Forward 2 mois (CAC 40)** : optimisation glissante des seuils de volume pour déterminer l'exposition totale ou le passage en liquidités.
* **Paliers de Drawdown (Poche Coeur)** : détection des replis sous les plus-hauts historiques (ATH) couplée à un filtre de volume moyen (`Vol_SMA`).
* **Gestion des ordres réels** : dimensionnement sans fractionnement de parts, adapté aux contraintes réglementaires du PEA.

---

## 3. Structure du projet

```text
├── pea_daily_alerts.py         # Script d'exécution quotidienne et alertes
├── backtest_cac40_volume.py    # Moteur de backtest Walk-Forward (CAC 40)
├── optimizer_grid_search.py    # Grille d'optimisation multi-actifs (Alpha / Sharpe)
├── requirements.txt            # Dépendances Python
└── README.md
```

## 4. Installation et exécution

```bash
pip install -r requirements.txt
python3 pea_daily_alerts.py
```
