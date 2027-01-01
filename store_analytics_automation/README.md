# Store Analytics Automation — End-to-End System

Daily store operations → ETL & features → ML forecasts → multi-level PDF reports →
per-store WhatsApp delivery (HQ gets the company report only), fully scheduled.

**Source data (your 4 inputs):**
1. `store_daily_operations` — Date, Store_id, open/close date-time, delivery received,
   Theft(type: customer/cashier/crime/fight/None), customer_purchase(count),
   customer_not_purchase(count), total_customer_visit(count)
2. `store_cashier_summary` — Store_id, Date, Cashiers_count_in_store(day),
   Paperwork_count(all cashiers), Counting_cash_count(all cashiers)
3. `cashier_shifts` — Store_id, Cashier_id, login/logout, Paperwork_count,
   Counting_cash_count (per cashier)
4. `theft_incidents` — Store_id, Theft_date_actime, Theft_type

Plus optional `hourly_customer_flow` (hourly visits/purchases) — if populated, the
system reports true peak hours/hourly conversion; if empty it uses daily
visits-per-open-hour and clearly labels proxies. See **Data limits** below.

---

## Quick start

### Option A — one command (zero infrastructure, SQLite demo DB)
```bash
cd store_analytics_automation
bash start.sh            # first run creates .venv, installs deps, .env;
                         # seeds demo data if DB empty, trains models,
                         # generates reports, then serves API + scheduler
bash start.sh --once     # same pipeline once, then exit
```
Dashboard + API: http://localhost:8000/ (docs at /docs)

### Option B — manual steps
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # defaults to local SQLite demo DB
python scripts/init_db.py       # create tables
python scripts/seed_demo.py     # demo data: 5 stores × 180 days (skip with real data)
python -m app.train             # model selection + training (RF vs XGBoost vs LightGBM)
python -m app.generate_reports  # all PDFs once
uvicorn app.api:app --host 0.0.0.0 --port 8000
```

### Option C — PostgreSQL (production) via Docker
```bash
docker compose up -d db         # Postgres 16 on :5432 (storeanalytics/storeapp)
# uncomment DATABASE_URL in .env (postgresql+psycopg://...)
python scripts/init_db.py       # or apply sql/schema.sql with psql
python scripts/run_all.py --no-seed --serve
# or everything containerised:  docker compose up -d --build app
```
MySQL works identically: set `DATABASE_URL=mysql+pymysql://...` (see
`sql/schema_mysql.sql`, install `PyMySQL` from requirements).

### Single command for daily automation (after setup)
```bash
python -m app.scheduler                 # resident: reports daily at REPORT_TIME
                                        # (default 20:00 Asia/Kolkata), tuning Sun 02:00
python -m app.scheduler --with-api      # + FastAPI on :8000 in the same process
python -m app.scheduler --now           # run today's cycle once and exit (cron-friendly)
python -m app.scheduler --tune-now      # GridSearchCV fine-tune once and exit
make run                                # identical to run_all.py --serve
```
System-cron alternative: `scripts/crontab.example`. Airflow: two tasks calling
`daily_job` / `weekly_tune_job` from `app.scheduler` (docstring there).

---

## Architecture & folder structure
```
store_analytics_automation/
├── app/
│   ├── config.py       env config (DATABASE_URL, schedule, WhatsApp, API token)
│   ├── db.py           SQLAlchemy schema (Postgres/MySQL/SQLite) + persistence helpers
│   ├── etl.py          cleaning + dedupe + normalisation + feature engineering
│   ├── analytics.py    sections 1–10 computations, alerts, rule-based assertions
│   ├── train.py        model selection, Scaling pipelines, GridSearchCV tuning, joblib bundles
│   ├── predict.py      next-day predictions per store + per-cashier efficiency forecast
│   ├── reports.py      company/store/cashier PDFs (ReportLab) + charts (Matplotlib/Seaborn)
│   ├── whatsapp.py     disabled/baileys/cloud/twilio adapters + store→group mapping store
│   ├── scheduler.py    APScheduler daily delivery + weekly tuning (+ --now/--with-api)
│   ├── api.py          FastAPI: dashboard, PDF downloads, analytics JSON, WhatsApp admin
│   └── generate_reports.py
├── scripts/            init_db.py · seed_demo.py · run_all.py · crontab.example
├── sql/                schema.sql (PostgreSQL) · schema_mysql.sql · example_mapping.sql
├── whatsapp-bridge/    Node/Baileys bridge: QR login, create groups, send docs (see its README)
├── models/             *.joblib bundles + metrics.json
├── reports/
│   ├── company/company_report.pdf                  (HQ only)
│   ├── stores/<store_id>/store_report.pdf          (that store only)
│   └── cashiers/<cashier_id>/cashier_report.pdf    (that cashier only)
├── tests/test_pipeline.py   end-to-end smoke test (temp DB, never touches real data)
├── docker-compose.yml · Dockerfile · Makefile · start.sh · .env.example
```

## 1 · Database
PostgreSQL (`sql/schema.sql`, docker-compose `db`) or MySQL (`sql/schema_mysql.sql`)
production DDL; the app itself provisions identical tables via SQLAlchemy
(`app/db.py`) so SQLite runs with no server. All source tables have primary keys,
foreign keys to `stores`, UNIQUE(store, date) keys, CHECK-validated theft types
(customer/cashier/crime/fight/None) and indexes on (store, date), (cashier, date)
and incident time. Generated tables store WhatsApp mappings (`store_whatsapp_map`,
with a special `HQ` row), alerts, predictions and model metrics.

**Loading your real data:** insert/upsert rows into the four source tables
matching the column names in `sql/schema.sql` (extend your existing extracts to
those names if needed). `stores.expected_open_time/close_time` (HH:MM) are
optional but power exact late-open/early-close detection; otherwise the store’s
own median open/close hour is the reference.

## 2 · ETL, cleaning & features (`app/etl.py`)
Cleaning: exact+key deduplication, timestamp parsing to UTC, store-name
normalisation (trim/collapse/case-unification), theft-type normalisation,
non-numeric/negative counts coerced, missing open-hours backfilled with the
store median (flagged), visit totals reconciled to purchases+non-purchases.
Unified store-day dataset merges operations + summary; shifts and incidents are
enriched and joined (cashiers on duty per incident via login/logout overlap).

Features: open hours & open/close hour, weekday/month/day-of-year/weekend,
**conversion rate**, non-purchase rate, visits & purchases per open hour,
paperwork/cash-count/visits per cashier, per hour, paperwork:cash ratio and a
**cash-discrepancy proxy score**, **theft frequency (7d/30d)**, heuristic
**theft-risk score**, **store performance score** (transparent 55/30/15 composite),
late-open/early-close flags, **peak customer hour** (real if hourly flow exists,
else flagged proxy), lag-1 & rolling-7/30 features (leakage-free forecasting),
and per-shift **cashier efficiency score** (paperwork/hr + cash/hr percentile
composite), punctuality (login delay, early logout, missing login/logout),
idle-shift and discrepancy flags, plus per-cashier trailing history.

## 3–4 · ML training, prediction & weekly fine-tuning (`app/train.py`, `app/predict.py`)
Five joblib bundles in `models/` (each a `StandardScaler → estimator` Pipeline
with features + metrics + timestamp):
| Target | Kind | Used for |
|---|---|---|
| `total_customer_visit` | regression | expected visits |
| `customer_purchase` | regression | expected purchases (“sales volume”) + expected non-purchases & conversion derived |
| `theft_flag` | classifier | **theft probability** per store-day |
| `cashiers_count_in_store` | regression | **staffing requirements** |
| `cashier_efficiency` | regression | predicted next-shift **cashier performance** from trailing history |

Per target, RandomForest / XGBoost / LightGBM (whichever are installed) are
compared on a held-out split (time-ordered where possible); the best is saved
(RMSE/MAE; accuracy/ROC-AUC for theft — recorded in `models/metrics.json` and
the `model_metrics` table, also at `GET /models/metrics`). `--tune` (run
automatically every Sunday 02:00 by the scheduler) GridSearchCV-tunes the
champion family only and keeps it only if it beats the untuned champion.
`predict.py` builds tomorrow’s row (calendar + lags + typical open hours),
predicts for every store and cashier, and persists to `predictions`.

## 5 · Reports — what each level contains (`app/reports.py`, `app/analytics.py`)
- **Company (HQ only)** — executive KPIs; full store rankings (performance,
  conversion, theft-risk, efficiency), Top-10/Bottom-10; theft by type/hour/
  weekday/month + store×hour hotspots + high-risk stores + visits↔theft
  correlation; conversion by weekday/month (seasonality), conversion↔staffing
  and ↔theft correlations, peak day/hour; cashier efficiency comparison +
  workload imbalance; cash-handling consistency table; staffing recommendations
  + median shift length + idle shifts; next-day forecasts for all stores
  (+ expected theft count); **all alerts**; **all company assertions**.
- **Store (only that store’s rows are ever read for it)** — KPIs (open hours,
  visits/open-hour, conversion, non-purchase rate, late/early days, performance
  score, peak hour), trend chart, theft by type & hour, its cashiers’ table
  (efficiency, paperwork/hr, cash/hr, deviation, theft-presence), staffing
  recommendation, next-day prediction table, its alerts and assertions.
- **Cashier (only that cashier)** — shifts/hours, paperwork & cash counts per
  hour, efficiency score + company rank, punctuality (late/missing), idle &
  deviation shifts, theft/fight presence counts, activity trend chart,
  next-shift efficiency forecast, its alerts/assertions.

Analytics sections 1–10 of the specification are implemented in
`analytics.py`: store operations & rankings, cashier performance/workforce,
theft intelligence & predictive risk, customer behaviour & flow forecasts,
cash-handling proxies, workforce optimisation, executive Top/Bottom-10 &
forecasts (visits, purchases, theft, staffing, cash-issue rate), the alert
engine (theft in last hour/24h of recorded data, discrepancies, late open/
early close, conversion drops, missing logouts, incomplete paperwork,
mismatches, high-risk shifts/hours), and rule-based **assertions** (profitable-
proxy, risky, needs-staff/security, satisfaction-risk, inefficiencies, efficient
/ coaching / audit-review cashiers, theft patterns, cash & paperwork issues).

## 6 · API & PDF downloads (`app/api.py`)
`uvicorn app.api:app --host 0.0.0.0 --port 8000` — dashboard at `/` (download
links, alerts, forecasts, assertions, regenerate button), OpenAPI at `/docs`.
| Endpoint | Purpose |
|---|---|
| `GET /reports/company` · `/reports/stores/{id}` · `/reports/cashiers/{id}` | PDF downloads (path-traversal guarded) |
| `GET /reports/list` · `POST /reports/generate` | inventory / regenerate |
| `GET /analytics/company` · `/analytics/stores/{id}` · `/analytics/cashiers/{id}` | sections 1–10 as JSON |
| `GET /analytics/alerts` · `/analytics/assertions` · `/predictions` · `/models/metrics` · `/health` | monitoring JSON |
| `GET/POST/DELETE /whatsapp/mappings`, `POST /whatsapp/groups`, `POST /whatsapp/send-store-report/{id}`, `POST /whatsapp/send-company-report`, `GET /whatsapp/status` | WhatsApp admin/delivery |

Set `API_TOKEN` in `.env` to require `X-API-Key` on mutating endpoints.

## 7–8 · WhatsApp & daily delivery (`app/whatsapp.py`, `whatsapp-bridge/`, `app/scheduler.py`)
| Mode | How | Groups? |
|---|---|---|
| `cloud` (Meta Cloud API) | official; upload PDF media → send to a **phone number** | No — official API has no group posting |
| `twilio` | official; PDF fetched from `PUBLIC_BASE_URL` media URL → phone number | No |
| `baileys` | unofficial WhatsApp-Web bridge, **QR-code login**, creates one group per store, posts PDFs into groups | **Yes** |
| `disabled` (default) | dry-run logging of exactly what would be sent | — |

QR/group flow (baileys): `cd whatsapp-bridge && npm install && npm start`, scan
`GET :3101/qr` with the dedicated number, then `POST /whatsapp/groups`
`{"store_id":"S001","participants":["91987…"]}` per store (+ `"HQ"`), which
saves `store_id → whatsapp_group_id` in `store_whatsapp_map`.

**Isolation guarantees (enforced in `scheduler.daily_job`):** each store is sent
only `reports/stores/<itself>/store_report.pdf` to its own mapped group; stores
never receive the company report; the company PDF goes only to the HQ
destination (DB `HQ` row or `HQ_WHATSAPP_TO`). Unmapped stores are logged and
skipped, never sent someone else’s file. Honest constraint: QR-login group
messaging is inherently the unofficial bridge — the official APIs cannot do it;
see `whatsapp-bridge/README.md` for the compliance warning and the 1:1 redesign.

## Configuration (`.env`)
`DATABASE_URL`, `REPORT_TIME=20:00`, `TIMEZONE=Asia/Kolkata`, `TUNE_DAY=sun`,
`TUNE_TIME=02:00`, `WHATSAPP_MODE`, `BAILEYS_URL/BRIDGE_TOKEN`,
`META_*`, `TWILIO_*`, `PUBLIC_BASE_URL`, `HQ_WHATSAPP_TO`, `API_TOKEN` — see
`.env.example` for every key.

## Tests
```bash
make test   # or: .venv/bin/python tests/test_pipeline.py
```
Fresh temp SQLite DB → seed → ETL assertions → real training of all 5 models →
predictions range checks → analytics (S003 hotspot/high-risk, S003-C02 anomaly)
→ all 31 PDFs → WhatsApp dry-run isolation. ~20 s.

## Data limits & responsible use (read before acting on reports)
Your source fields contain **no revenue/costs, no expected-vs-actual cash
amounts, and no hourly customer timestamps** (unless you populate
`hourly_customer_flow`). Therefore: “profitable” is a purchases/conversion
**proxy**; cash “shortage/overage/fraud” is a paperwork:cash-count **deviation
flag** requiring till audit to confirm; peak hours are real only with hourly
data; theft/risk/efficiency scores are **review indicators, not evidence of
misconduct** — never discipline staff on scores alone. Assertions/alerts always
carry these caveats in the PDFs.

## Requirement map
DB setup → §1 + `app/db.py` + `sql/*` · ETL/features → `app/etl.py` · ML +
selection + scaling + tuning + joblib → `app/train.py` · daily predict +
RMSE/MAE/accuracy/ROC-AUC + weekly fine-tune → `app/predict.py`, `app/scheduler.py` ·
3-level PDFs in `reports/{company,stores/<id>,cashiers/<id>}` → `app/reports.py` ·
download web UI → `app/api.py` (`/`) · WhatsApp QR + groups + mapping → `whatsapp-bridge/`,
`app/whatsapp.py` · automated isolated daily delivery → `app/scheduler.py`
(`/` cron variant in `scripts/crontab.example`).
