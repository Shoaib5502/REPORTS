"""Automation scheduler (APScheduler).

Daily job (REPORT_TIME, default 20:00 Asia/Kolkata):
  1. predict next-day per store, 2. generate all PDFs (+ persist alerts),
  3. send each store ONLY its own PDF to its WhatsApp group,
  4. send the company report ONLY to HQ.
Weekly job (TUNE_DAY/TUNE_TIME, default Sun 02:00): GridSearchCV fine-tune
all models, then regenerate + redeliver reports with the new models.

Usage:
  python -m app.scheduler              # run scheduler forever (single command)
  python -m app.scheduler --now        # run the daily job once, then exit
  python -m app.scheduler --tune-now   # fine-tune models once, then exit
  python -m app.scheduler --with-api   # also serve the FastAPI app on :8000

System-cron alternative (scripts/crontab.example):
  0 20 * * * cd /path/store_analytics_automation && .venv/bin/python -m app.scheduler --now
"""
import argparse
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from zoneinfo import ZoneInfo

from app.config import REPORT_TIME, REPORTS, TIMEZONE, TUNE_DAY, TUNE_TIME
from app.etl import build_features
from app.predict import predict_from
from app.reports import generate_all
from app.whatsapp import get_mappings, hq_destination, send_company_pdf, send_store_pdf


def daily_job():
    started = datetime.now(ZoneInfo(TIMEZONE))
    print(f"[scheduler] Daily job started {started.isoformat()}")
    df, shifts, incidents, hourly = build_features()
    if df.empty:
        print("[scheduler] No operational data - skipping report generation.")
        return {"generated": 0, "sent_stores": [], "errors": []}
    predictions = predict_from(df, shifts)
    generated = generate_all(df, shifts, incidents, hourly, predictions)
    print(f"[scheduler] Generated {len(generated)} PDFs")

    mappings = get_mappings()
    sent, errors = [], []
    # Store isolation: each store receives only reports/stores/<itself>/store_report.pdf
    for sid in sorted(df["store_id"].astype(str).unique()):
        destination = mappings.get(sid)
        pdf_path = REPORTS / "stores" / sid / "store_report.pdf"
        if not destination:
            print(f"[scheduler] WARNING store {sid}: no WhatsApp mapping - skipping send "
                  f"(create one via POST /whatsapp/groups or /whatsapp/mappings).")
            continue
        if not pdf_path.exists():
            errors.append(f"{sid}: PDF missing ({pdf_path})")
            continue
        try:
            send_store_pdf(sid, destination, pdf_path)
            sent.append(sid)
        except Exception as exc:
            errors.append(f"{sid}: {exc}")
            print(f"[scheduler] ERROR sending store {sid}: {exc}")

    # Company report -> HQ only (never to stores)
    hq = hq_destination()
    company_pdf = REPORTS / "company" / "company_report.pdf"
    if hq and company_pdf.exists():
        try:
            send_company_pdf(company_pdf, hq)
            print(f"[scheduler] Company report sent to HQ ({hq})")
        except Exception as exc:
            errors.append(f"HQ: {exc}")
            print(f"[scheduler] ERROR sending company report to HQ: {exc}")
    else:
        print("[scheduler] No HQ destination configured - company report NOT sent anywhere "
              "(set HQ row in store_whatsapp_map or HQ_WHATSAPP_TO).")

    print(f"[scheduler] Daily job done. Sent to stores: {sent}. Errors: {errors}")
    return {"generated": len(generated), "sent_stores": sent, "errors": errors}


def weekly_tune_job():
    print(f"[scheduler] Weekly fine-tuning started {datetime.now(ZoneInfo(TIMEZONE)).isoformat()}")
    from app.train import train_all
    train_all(tune=True)
    print("[scheduler] Weekly fine-tuning complete; regenerating reports with new models.")
    daily_job()


def _parse_hhmm(value):
    h, m = value.split(":")
    return int(h), int(m)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Store analytics daily automation scheduler")
    ap.add_argument("--now", action="store_true", help="Run daily job once and exit")
    ap.add_argument("--tune-now", action="store_true", help="Run weekly GridSearchCV tuning once and exit")
    ap.add_argument("--with-api", action="store_true", help="Also serve FastAPI on API_PORT (default 8000)")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)

    if args.now:
        daily_job()
        return
    if args.tune_now:
        weekly_tune_job()
        return

    if args.with_api:
        import threading
        import uvicorn
        from app.api import app
        thread = threading.Thread(
            target=lambda: uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning"),
            daemon=True)
        thread.start()
        print(f"[scheduler] API serving on 0.0.0.0:{args.port}")

    rh, rm = _parse_hhmm(REPORT_TIME)
    th, tm = _parse_hhmm(TUNE_TIME)
    scheduler = BlockingScheduler(timezone=TIMEZONE)
    scheduler.add_job(daily_job, "cron", hour=rh, minute=rm, id="daily_reports", replace_existing=True)
    scheduler.add_job(weekly_tune_job, "cron", day_of_week=TUNE_DAY.lower(), hour=th, minute=tm,
                      id="weekly_tuning", replace_existing=True)
    print(f"[scheduler] Daily reports at {REPORT_TIME} {TIMEZONE}; "
          f"weekly tuning {TUNE_DAY} {TUNE_TIME}. Ctrl+C stops.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print("[scheduler] Stopped.")


if __name__ == "__main__":
    main()
