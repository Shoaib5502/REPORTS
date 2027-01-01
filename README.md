# REPORTS — Store Analytics Automation

Complete end-to-end system in [`store_analytics_automation/`](store_analytics_automation/README.md):
relational DB (PostgreSQL/MySQL, SQLite for demo) → Python ETL & feature
engineering → ML forecasts (visits, purchases, theft probability, staffing,
cashier performance; RandomForest/XGBoost/LightGBM + weekly GridSearchCV
fine-tuning) → company/store/cashier PDF reports → FastAPI download dashboard →
isolated daily WhatsApp delivery per store (company report to HQ only) via
APScheduler/cron.

## Run it (one command)
```bash
cd store_analytics_automation
bash start.sh          # setup + demo data + train + reports + API/scheduler
# dashboard: http://localhost:8000/   API docs: http://localhost:8000/docs
```

See [`store_analytics_automation/README.md`](store_analytics_automation/README.md)
for full setup (Docker/PostgreSQL option), data loading, WhatsApp QR/group
setup, configuration, endpoints, tests (`make test`) and data limitations.
