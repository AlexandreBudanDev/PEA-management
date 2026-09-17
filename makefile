.PHONY: strategies daily deposit reset backtest

strategies:
	@echo "Calibration des stratégies quantitatives..."
	python3 optimize_strategies.py

daily:
	@echo "Exécution de l'analyse du soir et génération des ordres..."
	python3 pea_daily_engine.py

deposit:
	@echo "Injection de l'apport mensuel et rééquilibrage automatique..."
	python3 deposit.py

reset:
	@echo "Remise à zéro complète du portefeuille sur la base des configs..."
	python3 reset_portfolio.py

backtest:
	@echo "Exécution du backtest sur la période $(if $(period),$(period),1m)..."
	python3 -u backtest.py --period $(if $(period),$(period),1m)