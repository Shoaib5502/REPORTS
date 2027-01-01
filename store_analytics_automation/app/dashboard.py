"""Proper analytics dashboard (server-rendered HTML + inline SVG charts).

Served at GET / by app/api.py. No external JS/CSS dependencies — charts are
generated server-side as inline SVG from the same analytics computations
(app/analytics.py) that feed the PDF reports, so the dashboard always matches
the reports. Layout: sidebar navigation, KPI cards, chart grids, ranking
tables, theft/customer/cashier/workforce sections, predictions, alert feed,
assertions and report downloads.
"""
import html
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from app.config import MODELS, REPORTS

PALETTE = ["#c0392b", "#d68910", "#1565c0", "#2e7d6f", "#6c3483", "#7d3c0a", "#1a5276"]
NAVY = "#24364b"


def e(v):
    return html.escape(str(v if v is not None else "-"))


def pct(x, d=1):
    try:
        return f"{float(x) * 100:.{d}f}%"
    except Exception:
        return "-"


def num(x, d=0):
    try:
        return f"{float(x):,.{d}f}" if pd.notna(x) else "-"
    except Exception:
        return "-"


# --------------------------------------------------------------------------- #
# Inline SVG chart helpers
# --------------------------------------------------------------------------- #
def svg_bars(pairs, color=NAVY, fmt=lambda v: f"{v:,.0f}", width=560, height=230, unit=""):
    """Vertical bar chart from [(label, value), ...]."""
    pairs = [(str(l), float(v)) for l, v in pairs if v is not None]
    if not pairs:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 8, 8, 24, 30
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(v for _, v in pairs) or 1
    slot = pw / len(pairs)
    bw = max(slot * 0.58, 2)
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(5):  # gridlines
        y = pad_t + ph - (ph * i / 4)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e3e8ef" stroke-width="1"/>')
    for i, (label, v) in enumerate(pairs):
        h = ph * (v / vmax)
        x = pad_l + slot * i + (slot - bw) / 2
        y = pad_t + ph - h
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3" fill="{color}"/>')
        out.append(f'<text x="{x + bw / 2:.1f}" y="{max(y - 5, 10):.1f}" font-size="11" fill="#33475b" text-anchor="middle">{e(fmt(v))}</text>')
        out.append(f'<text x="{x + bw / 2:.1f}" y="{height - 8}" font-size="11" fill="#66788c" text-anchor="middle">{e(label[:12])}</text>')
    out.append("</svg>")
    return "".join(out)


def svg_lines(series, width=920, height=260, fmt=lambda v: f"{v:,.0f}"):
    """Line chart from [(label, color, [y_values])] sharing an x-axis."""
    series = [(l, c, [float(v) for v in vals]) for l, c, vals in series if vals]
    if not series:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 34, 10, 14, 26
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    n = max(len(vals) for _, _, vals in series)
    vmax = max(max(vals) for _, _, vals in series) or 1
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(5):
        yv = vmax * i / 4
        y = pad_t + ph - (ph * i / 4)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e3e8ef"/>')
        out.append(f'<text x="{pad_l - 5}" y="{y + 4:.1f}" font-size="10" fill="#8a99ab" text-anchor="end">{e(fmt(yv))}</text>')
    for label, color, vals in series:
        pts = []
        for i, v in enumerate(vals):
            x = pad_l + (pw * i / (n - 1) if n > 1 else 0)
            y = pad_t + ph - (ph * v / vmax)
            pts.append(f"{x:.1f},{y:.1f}")
        out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round"/>')
    out.append("</svg>")
    legend = "".join(
        f'<span class="chip"><span class="dot" style="background:{c}"></span>{e(l)}</span>'
        for l, c, _ in series)
    return "".join(out) + f'<div class="legend">{legend}</div>'


def donut_css(pairs):
    """CSS conic-gradient donut + legend for [(label, value)]."""
    pairs = [(str(l), float(v)) for l, v in pairs if v and float(v) > 0]
    total = sum(v for _, v in pairs)
    if not total:
        return '<p class="muted">No theft incidents recorded</p>'
    stops, acc = [], 0.0
    for i, (_, v) in enumerate(pairs):
        start = acc / total * 360
        acc += v
        stops.append(f"{PALETTE[i % len(PALETTE)]} {start:.1f}deg {acc / total * 360:.1f}deg")
    bg = "conic-gradient(" + ",".join(stops) + ")"
    legend = "".join(
        f'<div class="legend-row"><span class="dot" style="background:{PALETTE[i % len(PALETTE)]}"></span>'
        f'{e(l)}<b>{num(v)}</b><span class="muted">({pct(v / total)})</span></div>'
        for i, (l, v) in enumerate(pairs))
    return (f'<div class="donut-wrap"><div class="donut" style="background:{bg}">'
            f'<div class="donut-hole"><b>{num(total)}</b><span>incidents</span></div></div>'
            f'<div class="donut-legend">{legend}</div></div>')


def hbar(value, vmax, color=NAVY, suffix=""):
    w = 0 if not vmax else max(0, min(100, float(value) / float(vmax) * 100))
    return (f'<div class="hbar"><div class="hbar-fill" style="width:{w:.1f}%;background:{color}"></div>'
            f'<span>{e(suffix)}</span></div>')


def badge(text, kind=""):
    return f'<span class="badge {kind}">{e(text)}</span>'


# --------------------------------------------------------------------------- #
# Page assembly
# --------------------------------------------------------------------------- #
def _kpi(label, value, sub="", icon=""):
    return (f'<div class="kpi"><div class="kpi-label">{icon} {e(label)}</div>'
            f'<div class="kpi-value">{e(value)}</div><div class="kpi-sub">{e(sub)}</div></div>')


def _card(title, body, extra_class=""):
    return f'<section class="card {extra_class}"><h2>{e(title)}</h2>{body}</section>'


def _table(headers, rows):
    if not rows:
        return '<p class="muted">No data</p>'
    th = "".join(f"<th>{e(h)}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tbl-wrap"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def _report_links():
    company = REPORTS / "company" / "company_report.pdf"
    btns = []
    if company.exists():
        btns.append('<a class="btn primary" href="/reports/company">Company report (PDF)</a>')
    store_pdfs = sorted((REPORTS / "stores").glob("*/store_report.pdf")) if (REPORTS / "stores").exists() else []
    cashier_pdfs = sorted((REPORTS / "cashiers").glob("*/cashier_report.pdf")) if (REPORTS / "cashiers").exists() else []
    store_links = " ".join(
        f'<a class="btn" href="/reports/stores/{e(p.parent.name)}">{e(p.parent.name)} store PDF</a>'
        for p in store_pdfs)
    cashier_links = " ".join(
        f'<a class="btn small" href="/reports/cashiers/{e(p.parent.name)}">{e(p.parent.name)}</a>'
        for p in cashier_pdfs[:30])
    return (f'<div class="dl-row">{"".join(btns)}</div>'
            f'<p style="margin:10px 0 4px"><b>Stores:</b> {store_links or "<span class=muted>none yet</span>"}</p>'
            f'<p style="margin:4px 0"><b>Cashiers:</b> {cashier_links or "<span class=muted>none yet</span>"}</p>')


def _model_metrics():
    mf = MODELS / "metrics.json"
    if not mf.exists():
        return '<p class="muted">No trained models yet — run <code>python -m app.train</code></p>'
    try:
        data = json.loads(mf.read_text())
    except Exception:
        return '<p class="muted">Metrics unavailable</p>'
    rows = []
    for target, info in data.items():
        ms = info.get("metrics", {})
        metric_str = ", ".join(f"{k}={round(v, 3)}" for k, v in ms.items())
        rows.append([e(target), e(info.get("model_name", "-")),
                     e("tuned" if info.get("tuned") else "standard"), e(metric_str)])
    return _table(["Target", "Best model", "Mode", "Test metrics"], rows)


def render_dashboard(an, df, predictions):
    ss = an["store_summary"]
    cs = an["cashier_summary"]
    theft = an["theft"]
    cust = an["customer"]
    wf = an["workforce"]
    alerts = an["alerts"]
    assertions = an["assertions"]

    total_visits = int(df["total_customer_visit"].sum()) if not df.empty else 0
    total_purchases = int(df["customer_purchase"].sum()) if not df.empty else 0
    overall_conv = total_purchases / total_visits if total_visits else 0
    high_risk = theft.get("high_risk_stores") or []
    period = f"{df['business_date'].min()} → {df['business_date'].max()}" if not df.empty else "-"
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    # ---- KPI cards -------------------------------------------------------- #
    kpis = "".join([
        _kpi("Total visits", num(total_visits), f"{num(df['business_date'].nunique())} days"),
        _kpi("Total purchases", num(total_purchases), f"{num(total_visits - total_purchases)} non-purchases"),
        _kpi("Conversion rate", pct(overall_conv), "purchases ÷ visits"),
        _kpi("Avg load / open hour", num(df["visits_per_hour"].mean(), 1), "visits per open hour"),
        _kpi("Theft incidents", num(df["theft_flag"].sum()),
             f"{len(high_risk)} high-risk store(s)"),
        _kpi("Active alerts", num(len(alerts)),
             f"{sum(1 for a in alerts if a['severity'] == 'high')} high severity"),
        _kpi("Avg performance score",
             num(ss["performance_score"].mean(), 1) if not ss.empty else "-",
             f"{ss['store_id'].nunique()} stores ranked" if not ss.empty else ""),
        _kpi("Peak customer time",
             f"{cust.get('peak_weekday', '-')} {cust.get('peak_hour') if cust.get('peak_hour') is not None else ''}".strip(),
             f"hour source: {cust.get('peak_hour_source', '-')}"),
    ])

    # ---- Charts ----------------------------------------------------------- #
    charts = ""
    if not ss.empty:
        by_visits = ss.sort_values("rank_performance")
        charts += _card("Visits by store",
                        svg_bars(list(zip(by_visits["store_id"], by_visits["visits"])), "#24364b"))
        charts += _card("Conversion rate by store",
                        svg_bars(list(zip(by_visits["store_id"], by_visits["conversion_rate"] * 100)),
                                 "#2e7d6f", fmt=lambda v: f"{v:.0f}%"))
        by_type = theft.get("by_type", pd.DataFrame())
        pairs = list(zip(by_type["theft_type"], by_type["count"])) if not by_type.empty else []
        charts += _card("Theft incidents by type", donut_css(pairs))
        by_hour = theft.get("by_hour", pd.DataFrame())
        hour_pairs = [(f"{int(h)}:00", 0) for h in range(24)]
        if not by_hour.empty:
            m = dict(zip(by_hour["hour"].astype(int), by_hour["count"]))
            hour_pairs = [(f"{h}:00", m.get(h, 0)) for h in range(24)]
        charts += _card("Theft incidents by hour of day",
                        svg_bars(hour_pairs, "#c0392b", fmt=lambda v: f"{v:.0f}"))
    # trend (all stores aggregated per day)
    trend_html = '<p class="muted">No data</p>'
    if not df.empty:
        daily = df.groupby("business_date").agg(
            v=("total_customer_visit", "sum"), p=("customer_purchase", "sum")).sort_index()
        trend_html = svg_lines([
            ("Visits", "#24364b", daily["v"].tolist()),
            ("Purchases", "#2e7d6f", daily["p"].tolist()),
        ])
        trend_html += f'<p class="muted">Period: {e(daily.index.min())} → {e(daily.index.max())} · {len(daily)} days</p>'
    charts += _card("Daily visits vs purchases (all stores)", trend_html, "wide")

    # ---- Store rankings ---------------------------------------------------- #
    rank_rows = []
    if not ss.empty:
        for r in ss.itertuples():
            risk_cls = "high" if r.store_id in high_risk else ""
            rank_rows.append([
                num(r.rank_performance), f"<b>{e(r.store_id)}</b>", e(r.store_name),
                num(r.visits), num(r.purchases), pct(r.conversion_rate),
                num(r.performance_score, 1), num(r.theft_days),
                badge(num(r.theft_risk_score, 0), risk_cls),
                badge(r.store_id in high_risk and "HIGH RISK" or "ok", "high" if r.store_id in high_risk else "ok"),
            ])
    rankings = _card("Store rankings — performance, conversion & theft risk",
                     _table(["Rank", "Store", "Name", "Visits", "Purchases", "Conv %",
                             "Perf score", "Theft days", "Risk score", "Status"], rank_rows))

    # ---- Theft section ------------------------------------------------------ #
    hot = theft.get("hotspots", pd.DataFrame())
    hot_rows = [[e(r.store_id), f"{int(r.hour)}:00", num(r.incidents)] for r in hot.itertuples()] if not hot.empty else []
    bw = theft.get("by_weekday", pd.DataFrame())
    bw_rows = [[e(r.weekday_name), num(r.count)] for r in bw.itertuples()] if not bw.empty else []
    theft_html = (
        _card("Theft hotspots (store × hour)", _table(["Store", "Hour", "Incidents"], hot_rows)
              + f'<p class="muted">Correlation visits ↔ theft-day: <b>{theft.get("corr_visits_theftflag", 0):.2f}</b>'
                f' · High-risk stores: <b>{e(", ".join(high_risk) or "none")}</b></p>')
        + _card("Theft by weekday", _table(["Weekday", "Incidents"], bw_rows)))
    theft_section = f'<div class="grid2">{theft_html}</div>'

    # ---- Customer section --------------------------------------------------- #
    cw = cust.get("by_weekday", pd.DataFrame())
    cw_rows = [[e(r.weekday_name), num(r.visits), num(r.purchases), pct(r.conversion)] for r in cw.itertuples()] if not cw.empty else []
    cm = cust.get("by_month", pd.DataFrame())
    cm_rows = [[e(r.month_name), num(r.visits), num(r.purchases), pct(r.conversion)] for r in cm.itertuples()] if not cm.empty else []
    ch = cust.get("by_hour", pd.DataFrame())
    hour_chart = (svg_bars(list(zip(ch["hour"].astype(str) + ":00", ch["visits"])), "#1565c0",
                           fmt=lambda v: f"{v:,.0f}")
                  if not ch.empty else '<p class="muted">Hourly customer data not in source fields — '
                                       'populate hourly_customer_flow for true peak hours. '
                                       'Daily visits/open-hour is shown in KPIs.</p>')
    customer_html = (
        _card("Conversion by weekday", _table(["Weekday", "Avg visits", "Avg purchases", "Conv"], cw_rows))
        + _card("Seasonal trend by month", _table(["Month", "Avg visits", "Avg purchases", "Conv"], cm_rows))
        + _card("Avg visits by hour", hour_chart)
        + _card("Customer correlations",
                f'<div class="kv"><span>Conversion ↔ cashier count</span><b>{cust.get("corr_conversion_cashiers", 0):.2f}</b></div>'
                f'<div class="kv"><span>Conversion ↔ theft day</span><b>{cust.get("corr_conversion_theft", 0):.2f}</b></div>'
                f'<div class="kv"><span>Peak weekday</span><b>{e(cust.get("peak_weekday", "-"))}</b></div>'
                f'<div class="kv"><span>Peak hour</span><b>{e(cust.get("peak_hour") if cust.get("peak_hour") is not None else "n/a (daily grain)")}</b></div>'))
    customer_section = f'<div class="grid2">{customer_html}</div>'

    # ---- Cashiers ------------------------------------------------------------ #
    cash_rows = []
    if not cs.empty:
        emax = cs["efficiency_score"].max() or 1
        for r in cs.head(15).itertuples():
            cash_rows.append([
                num(r.rank_efficiency), f"<b>{e(r.cashier_id)}</b>", e(r.store_id),
                hbar(r.efficiency_score, emax, "#1565c0", f"{r.efficiency_score:.0f}"),
                num(r.paperwork_per_hour, 1), num(r.cash_per_hour, 1),
                num(r.theft_present_count),
                badge("audit review", "high") if r.avg_discrepancy > 50 else badge("ok", "ok"),
            ])
    imb_note = ""
    if not cs.empty:
        imb = cs.groupby("store_id")["store_workload_imbalance_cv"].first().sort_values(ascending=False)
        if not imb.empty:
            imb_note = (f'<p class="muted">Highest workload imbalance: <b>{e(imb.index[0])}</b> '
                        f'(CV {imb.iloc[0]:.2f}; 0 = balanced)</p>')
    ch_store = an["cash_handling"].get("store", pd.DataFrame())
    ch_rows = [[e(r.store_id), num(r.avg_discrepancy, 0), num(r.discrepancy_days), num(r.paperwork_cash_ratio, 2)]
               for r in ch_store.itertuples()] if not ch_store.empty else []
    cashier_section = (
        _card("Cashier leaderboard — Top 15 by activity efficiency (proxy)",
              _table(["Rank", "Cashier", "Store", "Efficiency", "Paperwork/hr", "Cash/hr",
                      "Theft-present", "Cash check"], cash_rows) + imb_note)
        + _card("Cash-handling consistency by store (proxy)",
                _table(["Store", "Avg deviation", "Deviation days", "Paperwork:cash"], ch_rows)
                + '<p class="muted">Deviation = paperwork:cash-count ratio vs store median. '
                  'True shortage/overage needs expected-vs-actual till amounts.</p>'))

    # ---- Workforce ------------------------------------------------------------ #
    wr = wf.get("rows", pd.DataFrame())
    wf_rows = []
    if not wr.empty:
        for r in wr.itertuples():
            cls = {"needs_more_staff": "high", "excess_staff": "med", "aligned": "ok"}.get(r.verdict, "")
            wf_rows.append([e(r.store_id), num(r.avg_cashiers_actual, 1), num(r.expected_visits_next_day, 0),
                            num(r.recommended_cashiers, 1), badge(r.verdict.replace("_", " "), cls)])
    workforce_section = _card(
        "Workforce planning — recommended vs actual cashiers",
        _table(["Store", "Actual (avg)", "Expected visits tomorrow", "Recommended", "Verdict"], wf_rows)
        + f'<p class="muted">Median shift length <b>{e(wf.get("ideal_shift_hours"))}h</b> · '
          f'Idle shifts (0 paperwork & 0 cash counts): <b>{num(wf.get("idle_shifts_total", 0))}</b> · '
          f'Align rosters to peak hours in the customer section.</p>')

    # ---- Predictions ---------------------------------------------------------- #
    pred_rows = []
    if predictions is not None and not predictions.empty:
        for r in predictions.itertuples():
            tp = getattr(r, "pred_theft_probability", 0) or 0
            pred_rows.append([
                f"<b>{e(r.store_id)}</b>", e(r.business_date),
                num(getattr(r, "pred_total_customer_visit", 0), 0),
                num(getattr(r, "pred_customer_purchase", 0), 0),
                num(getattr(r, "pred_customer_not_purchase", 0), 0),
                pct(getattr(r, "pred_conversion_rate", 0)),
                hbar(tp * 100, 100, "#c0392b" if tp > 0.4 else "#d68910", pct(tp)),
                num(getattr(r, "pred_cashiers_count_in_store", 0), 1),
            ])
    exp_theft = float(predictions["pred_theft_probability"].sum()) if (
        predictions is not None and not predictions.empty and "pred_theft_probability" in predictions.columns) else 0
    predictions_section = (
        _card("Next-day predictions by store",
              _table(["Store", "Date", "Visits", "Purchases", "Non-purchases", "Conv",
                      "Theft probability", "Recommended cashiers"], pred_rows)
              + f'<p class="muted">Expected theft incidents tomorrow (Σ probabilities): <b>{exp_theft:.2f}</b>. '
                'Probabilities are advisory risk indicators, not proof of wrongdoing.</p>')
        + _card("Model performance (held-out test)", _model_metrics()))

    # ---- Alerts ---------------------------------------------------------------- #
    if alerts:
        alert_html = "".join(
            f'<div class="alert sev-{e(a["severity"])}"><b>{e(a["alert_type"].replace("_", " "))}</b> '
            f'{badge(a["severity"], a["severity"])} '
            f'<span class="muted">{e(a.get("store_id") or "")} {e(a.get("cashier_id") or "")}</span>'
            f'<div>{e(a["message"])}</div></div>' for a in alerts)
    else:
        alert_html = '<p class="muted">No active alerts 🎉</p>'
    alerts_section = _card(f"Alerts & automated monitoring ({len(alerts)} active)", alert_html)

    # ---- Assertions -------------------------------------------------------------- #
    if assertions:
        show = assertions[:25]
        asserts_html = "<ul class='assert-list'>" + "".join(
            f'<li>{badge(a["category"], "cat")}<b>{e(a["subject"])}</b> — {e(a["assertion"])}</li>'
            for a in show) + "</ul>"
        if len(assertions) > len(show):
            asserts_html += f'<p class="muted">…and {len(assertions) - len(show)} more in the company PDF / <code>/analytics/assertions</code></p>'
    else:
        asserts_html = '<p class="muted">No threshold-based assertions in this period.</p>'
    assertions_section = _card("Company assertions (rule-based)", asserts_html)

    # ---- Assemble ------------------------------------------------------------------ #
    _tpl = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Store Analytics Dashboard</title><style>
*{box-sizing:border-box} body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#eef1f5;color:#1c2733}
.layout{display:flex;min-height:100vh}
aside{width:248px;flex:0 0 248px;background:#16283f;color:#dbe4ef;padding:20px 16px;position:sticky;top:0;height:100vh;overflow:auto}
aside h1{font-size:17px;margin:0 0 2px;color:#fff} aside .sub{font-size:12px;opacity:.7;margin-bottom:18px}
aside nav a{display:block;color:#dbe4ef;text-decoration:none;padding:8px 10px;border-radius:7px;font-size:14px;margin:2px 0}
aside nav a:hover{background:#22395a} aside .side-box{margin-top:22px;border-top:1px solid #2b4362;padding-top:14px;font-size:12px}
aside .btn{display:block;text-align:center;margin:6px 0}
main{flex:1;padding:22px 26px;min-width:0}
.topbar{display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;margin-bottom:16px}
.topbar h1{margin:0;font-size:24px} .topbar p{margin:3px 0;color:#5b6b7d;font-size:13px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:14px;margin-bottom:18px}
.kpi{background:#fff;border-radius:12px;padding:15px 16px;box-shadow:0 1px 4px rgba(20,40,70,.08);border-top:3px solid #24364b}
.kpi-label{font-size:12px;text-transform:uppercase;letter-spacing:.4px;color:#72849a;font-weight:600}
.kpi-value{font-size:26px;font-weight:700;margin:5px 0 2px} .kpi-sub{font-size:12px;color:#8496ab}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:18px}
.card{background:#fff;border-radius:12px;padding:16px 18px;box-shadow:0 1px 4px rgba(20,40,70,.08);margin-bottom:16px}
.card.wide{grid-column:1/-1} .card h2{margin:0 0 12px;font-size:16px;color:#24364b}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:16px} .charts .wide{grid-column:1/-1}
.muted{color:#8496ab;font-size:12px} .legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:#5b6b7d;margin-top:4px}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
.tbl-wrap{overflow-x:auto} table{border-collapse:collapse;width:100%;font-size:13px}
th{text-align:left;color:#72849a;font-weight:600;padding:7px 8px;border-bottom:2px solid #e3e8ef;white-space:nowrap}
td{padding:7px 8px;border-bottom:1px solid #eef1f5;vertical-align:middle}
.badge{display:inline-block;padding:2px 8px;border-radius:20px;font-size:11px;font-weight:600;background:#e8eef5;color:#33475b;white-space:nowrap}
.badge.high{background:#fbe4e0;color:#b03a2e} .badge.med{background:#fdf0d5;color:#9a6b0f} .badge.ok{background:#dcf2ec;color:#1e6b57}
.badge.cat{background:#e8eef5;color:#24364b;margin-right:6px}
.hbar{position:relative;background:#eef1f5;border-radius:5px;height:16px;min-width:90px}
.hbar-fill{position:absolute;left:0;top:0;bottom:0;border-radius:5px}
.hbar span{position:relative;font-size:11px;padding-left:6px;line-height:16px;font-weight:600}
.donut-wrap{display:flex;gap:20px;align-items:center;flex-wrap:wrap}
.donut{width:170px;height:170px;border-radius:50%;position:relative;flex:0 0 auto}
.donut-hole{position:absolute;inset:38px;background:#fff;border-radius:50%;display:flex;flex-direction:column;align-items:center;justify-content:center}
.donut-hole b{font-size:22px} .donut-hole span{font-size:11px;color:#8496ab}
.donut-legend{flex:1;min-width:180px} .legend-row{display:flex;gap:7px;align-items:center;padding:4px 0;font-size:13px} .legend-row b{margin-left:auto}
.kv{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #eef1f5;font-size:13px}
.btn{display:inline-block;background:#24364b;color:#fff!important;text-decoration:none;padding:8px 14px;border-radius:8px;font-size:13px;border:0;cursor:pointer}
.btn.primary{background:#b03a2e} .btn.small{padding:4px 9px;font-size:12px;margin:2px} .btn:hover{opacity:.88}
.dl-row{margin-bottom:4px}
.alert{border-left:4px solid #8496ab;background:#f7f9fb;border-radius:0 8px 8px 0;padding:10px 12px;margin:8px 0;font-size:13px}
.alert.sev-high{border-color:#c0392b;background:#fdf1ef} .alert.sev-medium{border-color:#d68910;background:#fdf7e7} .alert.sev-low{border-color:#2e7d6f}
.assert-list{margin:0;padding-left:4px;list-style:none} .assert-list li{padding:6px 0;border-bottom:1px solid #eef1f5;font-size:13px}
footer{color:#8496ab;font-size:12px;padding:8px 0 20px}
@media(max-width:1000px){.grid2,.charts{grid-template-columns:1fr}}
@media(max-width:760px){.layout{flex-direction:column} aside{width:100%;flex:none;height:auto;position:static} aside nav{display:flex;flex-wrap:wrap;gap:2px} aside nav a{padding:6px 8px} main{padding:16px}}
</style></head><body>
<div class="layout">
<aside>
  <h1>🏪 Store Analytics</h1><div class="sub">Automation dashboard</div>
  <nav>
    <a href="#overview">Overview &amp; KPIs</a><a href="#charts">Charts</a><a href="#stores">Store rankings</a>
    <a href="#theft">Theft intelligence</a><a href="#customers">Customers</a><a href="#cashiers">Cashiers &amp; cash</a>
    <a href="#workforce">Workforce</a><a href="#predictions">Predictions</a><a href="#alerts">Alerts</a>
    <a href="#assertions">Assertions</a><a href="#reports">Reports</a>
  </nav>
  <div class="side-box"><b>Quick downloads</b>
    <a class="btn primary" href="/reports/company">Company PDF</a>
    <a class="btn" href="/docs">API docs (/docs)</a>
    <a class="btn" href="/analytics/company">JSON analytics</a>
    <a class="btn" href="/health">System health</a>
  </div>
</aside>
<main>
  <div class="topbar"><div>
    <h1>Store Analytics Dashboard</h1>
    <p>Period <b>__PERIOD__</b> · __NSTORE__ stores · __NDAYS__ days · Generated __GENERATED__</p>
  </div>
  <button class="btn" id="genBtn">🔄 Regenerate all PDF reports</button></div>

  <div class="kpis" id="overview">__KPIS__</div>

  <div class="charts" id="charts">__CHARTS__</div>

  <div id="stores">__RANKINGS__</div>
  <div id="theft">__THEFT__</div>
  <div id="customers">__CUSTOMER__</div>
  <div id="cashiers">__CASHIER__</div>
  <div id="workforce">__WORKFORCE__</div>
  <div id="predictions">__PREDICTIONS__</div>
  <div id="alerts">__ALERTS__</div>
  <div id="assertions">__ASSERTIONS__</div>
  <div id="reports">{_card("Download reports (PDF)", _report_links())}</div>
  <footer>Store isolation: store/cashier PDFs contain only that subject's data; company PDF is HQ-only.
  Scores are advisory review indicators, not proof of misconduct. · <a href="/health">health</a> · <a href="/docs">API docs</a></footer>
</main></div>
<script>
document.getElementById('genBtn').onclick=async(e)=>{e.target.textContent='Generating…';
 const key=prompt('API key (leave blank if none set):')||'';
 const r=await fetch('/reports/generate',{method:'POST',headers:{'X-API-Key':key}});
 e.target.textContent=r.ok?'✅ Regenerated — reloading':'🔄 Regenerate failed (valid API key needed)';
 if(r.ok) setTimeout(()=>location.reload(),700);};
</script></body></html>"""
    return (_tpl
            .replace("__KPIS__", kpis)
            .replace("__CHARTS__", charts)
            .replace("__RANKINGS__", rankings)
            .replace("__THEFT__", theft_section)
            .replace("__CUSTOMER__", customer_section)
            .replace("__CASHIER__", cashier_section)
            .replace("__WORKFORCE__", workforce_section)
            .replace("__PREDICTIONS__", predictions_section)
            .replace("__ALERTS__", alerts_section)
            .replace("__ASSERTIONS__", assertions_section)
            .replace("__PERIOD__", e(period))
            .replace("__NSTORE__", num(ss['store_id'].nunique()) if not ss.empty else "0")
            .replace("__NDAYS__", num(df['business_date'].nunique()) if not df.empty else "0")
            .replace("__GENERATED__", e(generated)))


def render_empty_dashboard():
    return """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Store Analytics — Setup</title>
<style>body{font-family:system-ui,sans-serif;background:#eef1f5;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}
.box{background:#fff;padding:34px 40px;border-radius:14px;max-width:560px;box-shadow:0 2px 12px rgba(0,0,0,.1)}
code{background:#eef1f5;padding:2px 7px;border-radius:5px} pre{background:#16283f;color:#dbe4ef;padding:14px;border-radius:9px;overflow:auto}</style></head>
<body><div class="box"><h1>🏪 Store Analytics</h1>
<p><b>No operational data yet.</b> Load data, then this dashboard fills automatically:</p>
<pre>python scripts/init_db.py
python scripts/seed_demo.py   # demo data (or load your real tables)
python -m app.train
python -m app.scheduler --now # generates reports + predictions</pre>
<p>API docs: <a href="/docs">/docs</a> · Health: <a href="/health">/health</a></p></div></body></html>"""
