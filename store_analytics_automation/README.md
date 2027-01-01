# Store Analytics Automation

Runnable starter: PostgreSQL, SQLAlchemy/Pandas ETL, feature engineering, scikit-learn models,
PDF reports, FastAPI downloads, APScheduler, and optional WhatsApp delivery adapters.

## WhatsApp reality check
Official Meta Cloud API/Twilio workflows do not provide the QR-scanned WhatsApp Web group workflow
requested here. `WHATSAPP_MODE=baileys` is an optional unofficial WhatsApp Web bridge and may breach
WhatsApp terms or risk account restrictions. Use a dedicated test number and obtain IT/legal approval.
`WHATSAPP_MODE=cloud` is intentionally limited to approved 1:1 recipients; group PDF sending is not
implemented through Cloud API. Default is `disabled`.

## Data limitations
Your fields do not include revenue, actual/expected cash amounts, audited cash variance, customer
event timestamps, or a cashier performance outcome label. Therefore the project does not claim to
measure profitability, cash accuracy/fraud, hourly customer peaks, or objective cashier performance.
It reports observable counts and proxies. Theft predictions are risk indicators, not proof of wrongdoing.

## Quick start (Mac/Linux)
Requires Python 3.11+ and Docker Desktop.
```bash
cp .env.example .env
docker compose up -d db
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_demo.py
python -m app.train
python -m app.generate_reports
uvicorn app.api:app --host 0.0.0.0 --port 8000
```
API docs: http://localhost:8000/docs

## Start daily automation (single command after setup)
```bash
python -m app.scheduler
```
Keep it running; it generates PDFs at `REPORT_TIME` (default 20:00 Asia/Kolkata).
Reports are saved under `reports/company/`, `reports/stores/<store_id>/`,
and `reports/cashiers/<cashier_id>/`.

## Endpoints
- `GET /reports/company`
- `GET /reports/stores/{store_id}`
- `GET /reports/cashiers/{cashier_id}`

Before production: configure authentication/TLS, backups, retention, audit logs, real data mappings,
model monitoring, and approved messaging. Never use model scores alone for staff discipline.
