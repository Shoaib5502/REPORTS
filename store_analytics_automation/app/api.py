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
    return HTMLResponse(_DASHBOARD_HTML)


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


# --------------------------------------------------------------------------- #
# Dashboard (single-file HTML; data from the JSON endpoints above)
# --------------------------------------------------------------------------- #
_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Store Analytics - Reports Dashboard</title>
<style>
 body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f6f9;color:#1c2733}
 header{background:#24364b;color:#fff;padding:18px 24px}header h1{margin:0;font-size:20px}
 header p{margin:4px 0 0;opacity:.8;font-size:13px}
 main{max-width:1000px;margin:24px auto;padding:0 16px}
 .card{background:#fff;border-radius:10px;padding:18px;margin-bottom:18px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
 h2{margin:0 0 10px;font-size:16px} table{border-collapse:collapse;width:100%;font-size:13px}
 td,th{border-bottom:1px solid #e6ebf0;padding:6px 8px;text-align:left}
 a.btn{display:inline-block;background:#24364b;color:#fff;text-decoration:none;padding:7px 14px;border-radius:6px;font-size:13px}
 a.btn.red{background:#b03a2e} .muted{color:#667; font-size:12px}
 .sev-high{color:#b03a2e;font-weight:600}.sev-medium{color:#b7791f;font-weight:600}
</style></head><body>
<header><h1>Store Analytics Automation</h1>
<p>Company &amp; store &amp; cashier PDF reports, forecasts, alerts and assertions. Store PDFs contain only that store's data; the company PDF goes to HQ only.</p></header>
<main>
 <div class="card"><h2>Downloads</h2>
  <p><a class="btn" href="/reports/company">Company report (PDF)</a>
     <button class="btn" id="genBtn" style="border:0;cursor:pointer">Regenerate all reports</button></p>
  <div id="storeLinks" class="muted">Loading stores...</div>
  <div id="cashierLinks" class="muted" style="margin-top:6px"></div>
  <p class="muted">API docs: <a href="/docs">/docs</a> &middot; Health: <a href="/health">/health</a> &middot; JSON analytics: <a href="/analytics/company">/analytics/company</a></p>
 </div>
 <div class="card"><h2>Active alerts</h2><div id="alerts" class="muted">Loading...</div></div>
 <div class="card"><h2>Next-day forecasts</h2><div id="preds" class="muted">Loading...</div></div>
 <div class="card"><h2>Company assertions</h2><div id="asserts" class="muted">Loading...</div></div>
</main>
<script>
async function j(u){const r=await fetch(u);return r.json()}
function esc(s){return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
(async()=>{
 const inv=await j('/reports/list');
 document.getElementById('storeLinks').innerHTML=(inv.stores||[]).map(s=>`<a href="${s.download_url}">${esc(s.id)} store PDF</a>`).join(' &middot; ')||'No store reports yet.';
 const cs=inv.cashiers||[];
 document.getElementById('cashierLinks').innerHTML=cs.length?('<b>Cashiers:</b> '+cs.slice(0,30).map(s=>`<a href="${s.download_url}">${esc(s.id)}</a>`).join(' &middot; ')):'';
 const al=await j('/analytics/alerts');
 document.getElementById('alerts').innerHTML=al.alerts&&al.alerts.length?
   `<table><tr><th>Store</th><th>Cashier</th><th>Alert</th><th>Severity</th><th>Message</th></tr>`+
   al.alerts.map(a=>`<tr><td>${esc(a.store_id)}</td><td>${esc(a.cashier_id||'-')}</td><td>${esc(a.alert_type)}</td><td class="sev-${esc(a.severity)}">${esc(a.severity)}</td><td>${esc(a.message)}</td></tr>`).join('')+'</table>'
   : esc(al.note||'No active alerts.');
 const pr=await j('/predictions');
 const rows=pr.stores_next_day||[];
 document.getElementById('preds').innerHTML=rows.length?
   `<table><tr><th>Store</th><th>Date</th><th>Visits</th><th>Purchases</th><th>Conversion</th><th>Theft prob.</th><th>Cashiers</th></tr>`+
   rows.map(r=>`<tr><td>${esc(r.store_id)}</td><td>${esc(r.business_date)}</td><td>${esc(Math.round(r.pred_total_customer_visit||0))}</td><td>${esc(Math.round(r.pred_customer_purchase||0))}</td><td>${esc(((r.pred_conversion_rate||0)*100).toFixed(1))}%</td><td>${esc(((r.pred_theft_probability||0)*100).toFixed(1))}%</td><td>${esc((r.pred_cashiers_count_in_store||0).toFixed(1))}</td></tr>`).join('')+'</table>'
   : esc(pr.note||'No predictions yet.');
 const as=await j('/analytics/assertions');
 document.getElementById('asserts').innerHTML=as.assertions&&as.assertions.length?
   '<ul>'+as.assertions.slice(0,25).map(a=>`<li><b>[${esc(a.category)}] ${esc(a.subject)}</b> ${esc(a.assertion)}</li>`).join('')+'</ul>'
   : esc(as.note||'None.');
 document.getElementById('genBtn').onclick=async(e)=>{e.target.textContent='Generating...';
   const key=prompt('API key (leave blank if none set):')||'';
   const r=await fetch('/reports/generate',{method:'POST',headers:{'X-API-Key':key}});
   e.target.textContent=r.ok?'Regenerated - refresh page':'Regenerate (needs valid API key)';
   if(r.ok) setTimeout(()=>location.reload(),600);};
})();
</script></body></html>"""
