.PHONY: setup db seed train tune reports test run api scheduler clean

setup: ## venv + deps
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

db: ## create schema (Postgres via DATABASE_URL/.env, else SQLite demo DB)
	.venv/bin/python scripts/init_db.py

seed: ## insert demo data (5 stores x 180 days)
	.venv/bin/python scripts/seed_demo.py

train: ## train/select models (RandomForest vs XGBoost vs LightGBM)
	.venv/bin/python -m app.train

tune: ## train + GridSearchCV tuning
	.venv/bin/python -m app.train --tune

reports: ## generate all PDFs once (+ WhatsApp dry-run sends)
	.venv/bin/python -m app.generate_reports

test: ## end-to-end smoke test on a temp SQLite DB
	.venv/bin/python tests/test_pipeline.py

api: ## FastAPI + dashboard on :8000
	.venv/bin/uvicorn app.api:app --host 0.0.0.0 --port 8000

scheduler: ## daily automation resident (reports 20:00, tuning Sun 02:00)
	.venv/bin/python -m app.scheduler --with-api

run: ## ONE command: init + seed-if-empty + train + reports + serve/schedule
	.venv/bin/python scripts/run_all.py --serve

clean:
	rm -rf .venv store_analytics.db __pycache__ app/__pycache__ scripts/__pycache__
