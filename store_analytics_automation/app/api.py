"""FastAPI service: PDF downloads, analytics JSON, WhatsApp admin, dashboard.

Run:  uvicorn app.api:app --host 0.0.0.0 --port 8000   (docs at /docs)
PDF endpoints (also linked from the dashboard at /):
  GET /reports/company
  GET /reports/stores/{store_id}
  GET /reports/cashiers/{cashier_id}
Mutating endpoints require header X-API-Key when API_TOKEN is set in .env.
"""
import json
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app import analytics as az
from app.config import API_TOKEN, MODELS, REPORTS, WHATSAPP_MODE
from app.db import engine
from app.etl import build_features
from app.predict import predict_latest
from app.reports import generate_all
from app.whatsapp import (
    create_store_group, delete_mapping, get_mappings, get_status as wa_status,
    hq_destination, send_company_pdf, send_store_pdf, upsert_mapping,
)

app = FastAPI(title="Store Analytics Reports API", version="2.0.0")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _clean(obj):
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        return None if (pd.isna(obj)) else float(obj)
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


def _records(df):
    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
        return []
    return _clean(df.to_dict("records"))


def _compute():
    """Fresh analytics bundle (fast for demo-scale data)."""
    df, shifts, incidents, hourly = build_features()
    if df.empty:
        return None, df, shifts, incidents, hourly, None
    predictions = predict_latest()
    an = az.compute_all(df, shifts, incidents, hourly, predictions)
    return an, df, shifts, incidents, hourly, predictions


async def require_token(x_api_key: str = Header(default="")):
    if API_TOKEN and x_api_key != API_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")


def _safe_pdf(path: Path) -> Path:
    p = path.resolve()
    if REPORTS.resolve() not in p.parents or not p.exists():
        raise HTTPException(status_code=404, detail="Report not found. Generate reports first (POST /reports/generate).")
    return p


# --------------------------------------------------------------------------- #
# Dashboard + health
# --------------------------------------------------------------------------- #
@app.get("/", response_class=HTMLResponse)
def dashboard():
    """Full analytics dashboard: KPIs, charts, rankings, theft/customer/
    cashier/workforce sections, predictions, alerts, assertions, downloads."""
    from app.dashboard import render_dashboard, render_empty_dashboard
    try:
        an, df, shifts, incidents, hourly, predictions = _compute()
    except Exception:
        return HTMLResponse(render_empty_dashboard())
    if an is None:
        return HTMLResponse(render_empty_dashboard())
    return HTMLResponse(render_dashboard(an, df, shifts, incidents, predictions))


@app.get("/health")
def health():
    n_pdfs = len(list(REPORTS.rglob("*.pdf"))) if REPORTS.exists() else 0
    return {"status": "ok", "whatsapp_mode": WHATSAPP_MODE,
            "database": str(engine.url), "pdf_reports": n_pdfs,
            "auth_required_for_mutations": bool(API_TOKEN)}


# --------------------------------------------------------------------------- #
# PDF downloads
# --------------------------------------------------------------------------- #
@app.get("/reports/company")
def company_report():
    p = _safe_pdf(REPORTS / "company" / "company_report.pdf")
    return FileResponse(p, media_type="application/pdf", filename="company_report.pdf")


@app.get("/reports/stores/{store_id}")
def store_report(store_id: str):
    p = _safe_pdf(REPORTS / "stores" / store_id / "store_report.pdf")
    return FileResponse(p, media_type="application/pdf", filename=f"store_{store_id}.pdf")


@app.get("/reports/cashiers/{cashier_id}")
def cashier_report(cashier_id: str):
    p = _safe_pdf(REPORTS / "cashiers" / cashier_id / "cashier_report.pdf")
    return FileResponse(p, media_type="application/pdf", filename=f"cashier_{cashier_id}.pdf")


@app.get("/reports/list")
def list_reports():
    def inventory(kind_dir, fname):
        out = []
        if kind_dir.exists():
            for pdf in sorted(kind_dir.rglob(fname)):
                key = pdf.parent.name
                out.append({
                    "id": key, "file": str(pdf.relative_to(REPORTS)),
                    "download_url": f"/reports/{'company' if kind_dir.name == 'company' else kind_dir.name}/{key if kind_dir.name != 'company' else ''}".rstrip("/"),
                })
        return out
    company = (REPORTS / "company" / "company_report.pdf").exists()
    return {
        "company": {"exists": company, "download_url": "/reports/company" if company else None},
        "stores": inventory(REPORTS / "stores", "store_report.pdf"),
        "cashiers": inventory(REPORTS / "cashiers", "cashier_report.pdf"),
    }


@app.post("/reports/generate", dependencies=[Depends(require_token)])
def generate_reports():
    made = generate_all()
    return {"generated": len(made),
            "files": [str(p.relative_to(REPORTS)) if str(p).startswith(str(REPORTS)) else str(p) for p in made]}


# --------------------------------------------------------------------------- #
# Analytics JSON
# --------------------------------------------------------------------------- #
_EMPTY_NOTE = {"note": "No operational data. Run scripts/init_db.py and scripts/seed_demo.py (or load real data)."}


@app.get("/analytics/company")
def analytics_company():
    an, df, shifts, incidents, hourly, predictions = _compute()
    if an is None:
        return _EMPTY_NOTE
    theft, cust = an["theft"], an["customer"]
    return _clean({
        "store_rankings": _records(an["store_summary"]),
        "top10_stores": _records(an["executive"]["top10"]),
        "bottom10_stores": _records(an["executive"]["bottom10"]),
        "theft_by_store": _records(theft.get("by_store")),
        "theft_by_type": _records(theft.get("by_type")),
        "theft_by_hour": _records(theft.get("by_hour")),
        "theft_by_weekday": _records(theft.get("by_weekday")),
        "theft_by_month": _records(theft.get("by_month")),
        "theft_hotspots": _records(theft.get("hotspots")),
        "high_risk_stores": theft.get("high_risk_stores", []),
        "corr_visits_theft": theft.get("corr_visits_theftflag", 0),
        "customer_by_weekday": _records(cust.get("by_weekday")),
        "customer_by_month": _records(cust.get("by_month")),
        "customer_by_hour": _records(cust.get("by_hour")),
        "peak_weekday": cust.get("peak_weekday"),
        "peak_hour": cust.get("peak_hour"),
        "corr_conversion_cashiers": cust.get("corr_conversion_cashiers", 0),
        "corr_conversion_theft": cust.get("corr_conversion_theft", 0),
        "cashier_top10": _records(an["executive"]["cashier_top10"]),
        "cash_handling_by_store": _records(an["cash_handling"].get("store")),
        "workforce": _records(an["workforce"].get("rows")),
        "ideal_shift_hours": an["workforce"].get("ideal_shift_hours"),
        "idle_shifts_total": an["workforce"].get("idle_shifts_total"),
        "forecasts_next_day": _records(predictions),
        "alerts": _clean(an["alerts"]),
        "assertions": _clean(an["assertions"]),
    })


@app.get("/analytics/stores/{store_id}")
def analytics_store(store_id: str):
    an, df, shifts, incidents, hourly, predictions = _compute()
    if an is None:
        return _EMPTY_NOTE
    ss = an["store_summary"]
    row = ss[ss["store_id"] == store_id] if not ss.empty else pd.DataFrame()
    cs = an["cashier_summary"]
    cashiers = cs[cs["store_id"] == store_id] if not cs.empty else pd.DataFrame()
    wr = an["workforce"].get("rows", pd.DataFrame())
    wrow = wr[wr["store_id"] == store_id] if not wr.empty else pd.DataFrame()
    return _clean({
        "store": _records(row),
        "cashiers": _records(cashiers),
        "staffing_recommendation": _records(wrow),
        "alerts": [a for a in an["alerts"] if a.get("store_id") == store_id],
        "assertions": [a for a in an["assertions"]
                       if a["subject"] == store_id or a["subject"] in set(cashiers.get("cashier_id", []))],
    })


@app.get("/analytics/cashiers/{cashier_id}")
def analytics_cashier(cashier_id: str):
    an, df, shifts, incidents, hourly, predictions = _compute()
    if an is None:
        return _EMPTY_NOTE
    cs = an["cashier_summary"]
    row = cs[cs["cashier_id"] == cashier_id] if not cs.empty else pd.DataFrame()
    return _clean({
        "cashier": _records(row),
        "alerts": [a for a in an["alerts"] if a.get("cashier_id") == cashier_id],
        "assertions": [a for a in an["assertions"] if a["subject"] == cashier_id],
    })


@app.get("/analytics/alerts")
def analytics_alerts(store_id: str = None, severity: str = None):
    an, *_ = _compute()
    if an is None:
        return _EMPTY_NOTE
    out = an["alerts"]
    if store_id:
        out = [a for a in out if a.get("store_id") == store_id]
    if severity:
        out = [a for a in out if a.get("severity") == severity]
    return {"count": len(out), "alerts": _clean(out)}


@app.get("/analytics/assertions")
def analytics_assertions():
    an, *_ = _compute()
    if an is None:
        return _EMPTY_NOTE
    return {"count": len(an["assertions"]), "assertions": _clean(an["assertions"])}


@app.get("/predictions")
def predictions_endpoint():
    preds = predict_latest()
    if preds.empty:
        return _EMPTY_NOTE
    cashier_preds = preds.attrs.get("cashier_predictions", pd.DataFrame()) if hasattr(preds, "attrs") else pd.DataFrame()
    return {"stores_next_day": _records(preds), "cashiers_next_shift": _records(cashier_preds)}


@app.get("/models/metrics")
def model_metrics():
    mf = MODELS / "metrics.json"
    if mf.exists():
        return json.loads(mf.read_text())
    return {"note": "No trained models yet. Run: python -m app.train"}


# --------------------------------------------------------------------------- #
# WhatsApp admin
# --------------------------------------------------------------------------- #
class MappingIn(BaseModel):
    store_id: str
    whatsapp_group_id: str
    group_name: str = None


class GroupIn(BaseModel):
    store_id: str
    subject: str = None
    participants: list = []


@app.get("/whatsapp/status")
def whatsapp_status():
    return wa_status()


@app.get("/whatsapp/mappings")
def whatsapp_mappings():
    return {"mappings": get_mappings(), "hq_destination": hq_destination(),
            "mode": WHATSAPP_MODE}


@app.post("/whatsapp/mappings", dependencies=[Depends(require_token)])
def whatsapp_upsert_mapping(body: MappingIn):
    upsert_mapping(body.store_id, body.whatsapp_group_id, body.group_name)
    return {"store_id": body.store_id, "whatsapp_group_id": body.whatsapp_group_id}


@app.delete("/whatsapp/mappings/{store_id}", dependencies=[Depends(require_token)])
def whatsapp_delete_mapping(store_id: str):
    return {"deleted": delete_mapping(store_id)}


@app.post("/whatsapp/groups", dependencies=[Depends(require_token)])
def whatsapp_create_group(body: GroupIn):
    try:
        gid = create_store_group(body.store_id, body.subject, body.participants)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"store_id": body.store_id, "whatsapp_group_id": gid}


@app.post("/whatsapp/send-store-report/{store_id}", dependencies=[Depends(require_token)])
def whatsapp_send_store(store_id: str):
    destination = get_mappings().get(store_id)
    if not destination:
        raise HTTPException(status_code=404, detail=f"No WhatsApp mapping for store {store_id}.")
    pdf = _safe_pdf(REPORTS / "stores" / store_id / "store_report.pdf")
    try:
        return send_store_pdf(store_id, destination, pdf)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/whatsapp/send-company-report", dependencies=[Depends(require_token)])
def whatsapp_send_company():
    pdf = _safe_pdf(REPORTS / "company" / "company_report.pdf")
    try:
        return send_company_pdf(pdf)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))



# The dashboard page itself lives in app/dashboard.py (proper analytics
# layout: sidebar, KPI cards, SVG charts, rankings, predictions, alerts).
