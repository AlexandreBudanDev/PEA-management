.PHONY: strategies run alerts

strategies:
	@echo "Lancement de l'optimisation des stratégies ETF..."
	python3 optimize_strategies.py

alerts:
	@echo "Exécution des alertes PEA..."
	python3 pea_daily_alerts.py