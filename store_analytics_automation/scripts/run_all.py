"""One-command end-to-end runner: DB init -> seed (if empty) -> train ->
predict -> reports -> WhatsApp delivery. Optionally keep serving/scheduling.

  python scripts/run_all.py                # full pipeline once (demo data if DB empty)
  python scripts/run_all.py --tune         # + GridSearchCV tuning
  python scripts/run_all.py --no-seed      # never insert demo data
  python scripts/run_all.py --serve        # after pipeline, run API + daily scheduler
  python scripts/run_all.py --serve --now  # API + scheduler, plus one immediate delivery

Equivalent shell launcher:  bash start.sh
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse


def _db_is_empty() -> bool:
    from app.db import read_sql
    try:
        n = read_sql("SELECT COUNT(*) AS n FROM stores").iloc[0]["n"]
        return int(n) == 0
    except Exception:
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Store analytics end-to-end runner")
    ap.add_argument("--tune", action="store_true", help="GridSearchCV tuning during training")
    ap.add_argument("--no-seed", action="store_true", help="Do not seed demo data")
    ap.add_argument("--seed", action="store_true", help="Force (re)seed demo data")
    ap.add_argument("--serve", action="store_true", help="Stay resident: API + scheduler")
    ap.add_argument("--now", action="store_true", help="With --serve: deliver one report cycle immediately")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)

    from app.db import init_db
    print("[run_all] 1/5 Initialising database schema...")
    init_db()

    if args.seed or (not args.no_seed and _db_is_empty()):
        print("[run_all] 2/5 Seeding demo data (DB was empty)...")
        from scripts.seed_demo import seed
        seed()
    else:
        print("[run_all] 2/5 Existing data found - skipping seed.")

    print("[run_all] 3/5 Training models...")
    from app.train import train_all
    train_all(tune=args.tune)

    print("[run_all] 4/5 Predicting + generating reports...")
    from app.scheduler import daily_job
    result = daily_job()  # includes per-store WhatsApp delivery + HQ company report
    print(f"[run_all] 5/5 Done: {result}")

    if args.serve:
        print("[run_all] Starting API + daily scheduler (Ctrl+C stops)...")
        from app.scheduler import main as scheduler_main
        scheduler_main(["--with-api", "--port", str(args.port)] + (["--now"] if args.now else []))
    else:
        print("[run_all] Tip: run with --serve for daily automation + API, "
              "or start the API alone: uvicorn app.api:app --host 0.0.0.0 --port 8000")


if __name__ == "__main__":
    main()
