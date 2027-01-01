"""End-to-end smoke test: fresh SQLite DB -> seed -> ETL/features ->
train (RF/XGB/LGBM selection) -> predict -> analytics -> all PDF levels ->
WhatsApp dry-run isolation checks.

Run either way:
  python tests/test_pipeline.py      (plain runner, no pytest needed)
  python -m pytest tests/ -q         (if pytest is installed)
Uses a temp DATABASE_URL + temp reports dir, so it never touches real data.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="store_analytics_test_"))
DB = TMP / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{DB}"
os.environ["WHATSAPP_MODE"] = "disabled"
sys.path.insert(0, str(ROOT))


def _run(cmd):
    print(f"$ {' '.join(cmd)}")
    env = {**os.environ}
    r = subprocess.run([sys.executable, *cmd], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=1200)
    if r.returncode != 0:
        print(r.stdout[-4000:]); print(r.stderr[-4000:])
        raise AssertionError(f"command failed ({r.returncode}): {cmd}")
    return r.stdout


def test_pipeline():
    _run(["scripts/init_db.py"])
    _run(["scripts/seed_demo.py"])

    from app.db import init_db, read_sql
    init_db()
    assert int(read_sql("SELECT COUNT(*) n FROM stores").iloc[0]["n"]) == 5

    from app.etl import build_features
    df, shifts, incidents, hourly = build_features()
    assert len(df) >= 500, f"expected >=500 store-days, got {len(df)}"
    for col in ["open_hours", "conversion_rate", "non_purchase_rate",
                "theft_risk_score", "cash_discrepancy_score",
                "store_performance_score", "visits_lag1", "peak_customer_hour"]:
        assert col in df.columns, f"missing feature {col}"
    assert {"working_hours", "efficiency_score", "paperwork_per_hour"} <= set(shifts.columns)
    assert not hourly.empty, "hourly demo flow missing"

    _run(["-m", "app.train"])

    from app.predict import predict_latest
    preds = predict_latest()
    assert len(preds) == 5
    for col in ["pred_total_customer_visit", "pred_customer_purchase",
                "pred_theft_probability", "pred_cashiers_count_in_store"]:
        assert col in preds.columns, f"missing prediction {col}"
    assert preds["pred_theft_probability"].between(0, 1).all()

    from app import analytics as az
    an = az.compute_all(df, shifts, incidents, hourly, preds)
    assert not an["store_summary"].empty and not an["cashier_summary"].empty
    assert len(an["alerts"]) > 0, "expected at least one alert on demo personalities"
    assert len(an["assertions"]) > 0, "expected at least one assertion"
    assert an["theft"]["high_risk_stores"], "expected a high-risk store (S003 demo)"
    assert "S003" in an["theft"]["high_risk_stores"]

    import app.reports as reports_mod
    reports_mod.REPORTS = TMP / "reports"
    made = reports_mod.generate_all(df, shifts, incidents, hourly, preds)
    rel = {str(p.relative_to(TMP / "reports")) for p in made}
    assert "company/company_report.pdf" in rel
    for sid in ["S001", "S002", "S003", "S004", "S005"]:
        assert f"stores/{sid}/store_report.pdf" in rel, f"missing store report {sid}"
    assert any(r.startswith("cashiers/") and r.endswith("cashier_report.pdf") for r in rel)

    # WhatsApp dry-run: store PDF only to its own mapping; company only to HQ
    from app.whatsapp import send_company_pdf, send_store_pdf
    r1 = send_store_pdf("S003", "DEMO-GROUP-S003@g.us", TMP / "reports/stores/S003/store_report.pdf")
    assert r1["sent"] is False and r1["mode"] == "disabled"
    r2 = send_company_pdf(TMP / "reports/company/company_report.pdf", "DEMO-GROUP-HQ@g.us")
    assert r2["sent"] is False
    print("ALL PIPELINE TESTS PASSED")
    print(f"  store-days={len(df)} shifts={len(shifts)} incidents={len(incidents)} "
          f"alerts={len(an['alerts'])} assertions={len(an['assertions'])} pdfs={len(made)}")


if __name__ == "__main__":
    test_pipeline()
