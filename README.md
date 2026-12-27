# 📊 PEA Quantitative Optimization & Automation Engine

Moteur d'allocation d'actifs, d'aide à la décision et de trading quantitatif conçu pour un Plan d'Épargne en Actions (PEA) français (quel que soit le courtier).

Le projet combine une gestion de portefeuille **Core / Satellite** et propose une architecture modulaire découplant les configurations d'actifs (`config/`), les stratégies d'arbitrage (`strategies/`), la persistance d'état (`data/`) et l'exécution quotidienne.

---

## 🏗️ Architecture d'Allocation (Core / Satellite)

Le moteur gère deux poches d'investissement distinctes :

* **Poche Cœur (Core — Passive & Hybride)** :
  * **Exposition indicielle mondiale (Buy & Hold)** : Maintien continu à 100 % investi pour capter l'effet des intérêts composés à long terme.
  * **Exposition croissance / thématique (Gestion Hybride Drawdown/Volume)** : Détection des creux sous les sommets historiques (ATH) avec filtres de volume pour réinvestir par paliers progressifs.
* **Poche Satellite (Tactique)** :
  * **Exposition cyclique (Bascule Titres / Cash)** : Allocation dynamique pilotée par optimisation glissante Walk-Forward sur les variations de volume de l'actif.

---

## 🚀 Fonctionnalités Clés

1. **Contraintes PEA & Parts Entières** : Calcul d'ordres fondé strictement sur des nombres entiers d'actifs (`int`), sans fractionnement d'actions, avec conservation automatique du reliquat de trésorerie.
2. **Architecture Modulaire** : Chaque stratégie est un module fonctionnel indépendant, facilement testable et interchangeable via un registre central.
3. **Calibration Multi-Périodes (Walk-Forward & Grid Search)** : Recherche d'hyperparamètres sur 1Y, 2Y, 3Y et 5Y simultanément pour éviter le surapprentissage (*overfitting*) et le biais d'anticipation (*look-ahead bias*).
4. **Smart Rebalancing (Apport Mensuel)** : Allocation des versements périodiques orientée en priorité vers les lignes les plus sous-pondérées par rapport aux cibles théoriques (`target_weight`), évitant les arbitrages fiscaux superflus.
5. **Persistance & Écritures Atomiques** : Suivi de l'état du portefeuille (`data/state.json`) et génération quotidienne du journal d'ordres (`data/latest_actions.json`).

---

## 📁 Structure du Projet

```text
├── config/
│   ├── global.example.json      # Modèle de configuration globale (capital, courtier, apport)
│   └── etf.example.json         # Modèle de déclaration des actifs et des stratégies
├── data/                        # État du portefeuille et ordres du jour (générés, hors Git)
├── logs/                        # Journaux d'exécution (hors Git)
├── services/
│   ├── config_loader.py         # Lecture et écriture atomique des JSON
│   ├── execution_phases.py      # Les phases du moteur quotidien
│   ├── market_data.py           # Récupération des cours
│   ├── portfolio.py             # Calculs de portefeuille
│   ├── state_manager.py         # Persistance de l'état
│   └── strategy_evaluator.py    # Évaluation des signaux
├── strategies/
│   ├── __init__.py              # Registre des stratégies disponibles
│   ├── buy_and_hold.py          # Investissement passif
│   ├── momentum_trend_guard.py  # Suivi de tendance (moyennes mobiles 60/200)
│   └── walk_forward_volume.py   # Optimisation glissante sur volumes
├── backtest.py                  # Simulation historique et comparaison à un portefeuille passif
├── optimize_strategies.py       # Calibration des hyperparamètres
├── pea_daily_engine.py          # Moteur quotidien d'analyse et de signaux
├── deposit.py                   # Affectation des versements périodiques
├── reset_portfolio.py           # Réinitialisation du portefeuille
├── makefile                     # Raccourcis d'automatisation
└── requirements.txt             # Dépendances Python
```

## ⚙️ Installation & Démarrage Rapide

### 1. Prérequis
* Python 3.10+ (compatible Linux, macOS, WSL)
* Un environnement virtuel dédié (`venv` recommandé)

### 2. Installation des dépendances
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Création des fichiers de configuration

**Initialisez vos configurations locales à partir des gabarits fournis** :
```Bash
cp config/global.example.json config/global.json
cp config/etf.example.json config/etf.json
```
Éditez ces fichiers pour renseigner votre capital de départ, votre versement périodique et vos actifs cibles.

## 🛠️ Utilisation (`Makefile`)

| Commande | Action |
|---|---|
| `make strategies` | Calibre l'ensemble des stratégies sur les historiques de marché et met à jour `config/strategies.json`. |
| `make reset` | Réinitialise `data/state.json` et prépare les ordres d'achat d'initialisation dans `data/latest_actions.json`. |
| `make daily` | Analyse la dernière clôture de marché, actualise les valorisations et génère les ordres dans `data/latest_actions.json`. |
| `make backtest period=3y` | Simule les stratégies sur une période passée et les compare à un portefeuille passif. |
| `make deposit` | Calcule la meilleure affectation du versement périodique pour rééquilibrer le portefeuille en parts entières. |

---

## 🔄 Cycle de Fonctionnement Type

1. **Initialisation (Jour 1)** :
```bash
make strategies
make reset
```
2. **Routine Quotidienne (Soir après clôture ou Matin avant ouverture)** :
```Bash
make daily
```
Consultez le fichier data/latest_actions.json pour identifier les ordres à passer chez votre courtier.

3. **Lors de chaque apport d'épargne** :
```Bash
make deposit
```

---

## 🐳 Déploiement & Automatisation via Docker

Le projet intègre une image Docker automatisée avec un planificateur `cron` interne. Les tâches planifiées sont préconfigurées pour s'exécuter sur le fuseau horaire de Paris (`Europe/Paris`) :
* **Tous les soirs à 00h00** : exécution automatique de `make daily`
* **Tous les 1ers du mois à 00h00** : exécution automatique de `make deposit`

### 1. Prérequis
* [Docker](https://docs.docker.com/get-docker/) et [Docker Compose](https://docs.docker.com/compose/) installés sur votre serveur/machine.
* Fichiers de configuration initialisés (`config/global.json`, `config/etf.json`, `config/strategies.json`).
* Fichier `.env` configuré à la racine pour les notifications (voir `.env.example`).

### 2. Démarrage du conteneur en arrière-plan

Pour construire l'image et lancer le conteneur en mode détaché :

```bash
docker compose up -d --build
```

### 3. Gestion & Commandes utiles
* Vérifier l'état du conteneur :

```Bash
docker compose ps
```

* Consulter les logs de la crontab :

```Bash
tail -f logs/cron.log
```

* Afficher les logs système du conteneur :

```Bash
docker compose logs -f
```

* Exécuter une commande manuellement à l'intérieur du conteneur :

```Bash
# Lancer une passe journalière immédiate
docker compose exec pea-engine make daily

# Recalibrer les stratégies
docker compose exec pea-engine make strategies

# Réinitialiser le portefeuille
docker compose exec pea-engine make reset
```

* Arrêter le conteneur :

```Bash
docker compose down
```
**Note sur la persistance : Les dossiers config/, data/ et logs/ sont montés sous forme de volumes. Toutes les valorisations, les historiques d'ordres (data/latest_actions.json) et l'état du compte (data/state.json) sont conservés sur votre machine hôte même après l'arrêt ou la reconstruction du conteneur.**