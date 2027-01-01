"""Analyst-style analytics dashboard (server-rendered, inline SVG charts).

Served at GET / by app/api.py. Built like a data analyst would present it:

  0. Executive layer   — key-findings insights + KPI cards with
                         period-over-period deltas (last window vs prior)
  1. Trend             — daily visits/purchases + 7-day rolling visits,
                         conversion trend (daily vs 7-day average)
  2. Store comparison  — visits-vs-conversion scatter (bubble = theft days),
                         ranked conversion bars, conversion funnel,
                         enriched rankings table, per-store drill-down
  3. Theft & security  — store x hour heatmap, theft-by-type donut,
                         weekday pattern, hotspot takeaway
  4. Customers         — conversion by weekday/month, peak hour, correlations
  5. People & cash     — cashier leaderboard, paperwork-vs-cash scatter,
                         cash-handling consistency, data-quality box
  6. Workforce         — actual vs recommended cashiers (grouped bars)
  7. Forecast          — next-day predictions per store + model performance
  8. Action layer      — alerts feed, company assertions, report downloads

All numbers come from app/analytics.py (same engine as the PDF reports).
No external JS/CSS dependencies; charts are inline SVG/CSS.
"""
import html
import json
from datetime import datetime

import pandas as pd

from app.config import MODELS, REPORTS

NAVY, TEAL, RED, AMBER, BLUE, PURPLE = "#24364b", "#1d7a6c", "#c0392b", "#c47b12", "#1565c0", "#6c3483"
PALETTE = [RED, AMBER, BLUE, TEAL, PURPLE, "#7d3c0a", "#1a5276"]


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
# Charts (inline SVG / CSS)
# --------------------------------------------------------------------------- #
def svg_bars(pairs, color=NAVY, fmt=lambda v: f"{v:,.0f}", width=560, height=230):
    pairs = [(str(l), float(v)) for l, v in pairs if v is not None]
    if not pairs:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 8, 8, 24, 30
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(v for _, v in pairs) or 1
    slot = pw / len(pairs)
    bw = max(slot * 0.58, 2)
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(5):
        y = pad_t + ph * (1 - i / 4)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e3e8ef"/>')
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
    series = [(l, c, w, [float(v) for v in vals]) for l, c, w, vals in series if vals]
    if not series:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 40, 10, 14, 26
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    n = max(len(vals) for _, _, _, vals in series)
    vmax = max(max(vals) for _, _, _, vals in series) or 1
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(5):
        yv = vmax * i / 4
        y = pad_t + ph * (1 - i / 4)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e3e8ef"/>')
        out.append(f'<text x="{pad_l - 5}" y="{y + 4:.1f}" font-size="10" fill="#8a99ab" text-anchor="end">{e(fmt(yv))}</text>')
    for label, color, wgt, vals in series:
        pts = []
        for i, v in enumerate(vals):
            x = pad_l + (pw * i / (n - 1) if n > 1 else 0)
            y = pad_t + ph * (1 - v / vmax)
            pts.append(f"{x:.1f},{y:.1f}")
        out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{wgt}" stroke-linejoin="round"/>')
    out.append("</svg>")
    legend = "".join(
        f'<span class="chip"><span class="dot" style="background:{c}"></span>{e(l)}</span>'
        for l, c, _, _ in series)
    return "".join(out) + f'<div class="legend">{legend}</div>'


def svg_scatter(points, xlab="", ylab="", fmtx=lambda v: f"{v:,.0f}", fmty=lambda v: f"{v:,.0f}",
                width=560, height=280, label_all=True):
    """points: [(label, x, y, radius, color, show_label)]"""
    pts = [p for p in points if p[1] is not None and p[2] is not None]
    if not pts:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 46, 14, 14, 34
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    xs = [p[1] for p in pts]; ys = [p[2] for p in pts]
    xmin, xmax = min(xs), max(xs); ymin, ymax = min(ys), max(ys)
    if xmax == xmin: xmax = xmin + 1
    if ymax == ymin: ymax = ymin + 1
    span_x, span_y = (xmax - xmin) * 1.12, (ymax - ymin) * 1.12
    xmin -= (span_x - (xmax - xmin)) / 2; ymin -= (span_y - (ymax - ymin)) / 2
    xmax, ymax = xmin + span_x, ymin + span_y

    def X(v): return pad_l + pw * (v - xmin) / (xmax - xmin)
    def Y(v): return pad_t + ph * (1 - (v - ymin) / (ymax - ymin))

    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(4):
        xv = xmin + (xmax - xmin) * i / 3
        yv = ymin + (ymax - ymin) * i / 3
        out.append(f'<line x1="{X(xv):.1f}" y1="{pad_t}" x2="{X(xv):.1f}" y2="{pad_t + ph}" stroke="#eef1f5"/>')
        out.append(f'<line x1="{pad_l}" y1="{Y(yv):.1f}" x2="{pad_l + pw}" y2="{Y(yv):.1f}" stroke="#eef1f5"/>')
        out.append(f'<text x="{X(xv):.1f}" y="{height - 18}" font-size="10" fill="#8a99ab" text-anchor="middle">{e(fmtx(xv))}</text>')
        out.append(f'<text x="{pad_l - 5}" y="{Y(yv) + 3:.1f}" font-size="10" fill="#8a99ab" text-anchor="end">{e(fmty(yv))}</text>')
    for label, x, y, r, color, show in pts:
        out.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{r:.1f}" fill="{color}" fill-opacity="0.72" stroke="#fff" stroke-width="1.2"/>')
        if show or label_all:
            out.append(f'<text x="{X(x):.1f}" y="{Y(y) - r - 4:.1f}" font-size="11" font-weight="600" fill="#33475b" text-anchor="middle">{e(str(label)[:14])}</text>')
    out.append(f'<text x="{pad_l + pw / 2:.1f}" y="{height - 4}" font-size="11" fill="#66788c" text-anchor="middle">{e(xlab)}</text>')
    out.append(f'<text x="12" y="{pad_t + ph / 2:.1f}" font-size="11" fill="#66788c" text-anchor="middle" transform="rotate(-90 12 {pad_t + ph / 2:.1f})">{e(ylab)}</text>')
    out.append("</svg>")
    return "".join(out)


def svg_grouped(rows, width=640, height=240):
    """rows: [(label, v_actual, v_recommended)] two-series grouped bars."""
    rows = [(str(l), float(a), float(b)) for l, a, b in rows]
    if not rows:
        return '<p class="muted">No data</p>'
    pad_l, pad_r, pad_t, pad_b = 8, 8, 24, 30
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    vmax = max(max(a, b) for _, a, b in rows) or 1
    slot = pw / len(rows)
    bw = slot * 0.34
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i in range(5):
        y = pad_t + ph * (1 - i / 4)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e3e8ef"/>')
    for i, (label, va, vb) in enumerate(rows):
        cx = pad_l + slot * i + slot / 2
        for j, (v, color) in enumerate([(va, NAVY), (vb, TEAL)]):
            h = ph * (v / vmax)
            x = cx - bw - 2 + j * (bw + 4)
            y = pad_t + ph - h
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3" fill="{color}"/>')
            out.append(f'<text x="{x + bw / 2:.1f}" y="{max(y - 4, 10):.1f}" font-size="10" fill="#33475b" text-anchor="middle">{v:.1f}</text>')
        out.append(f'<text x="{cx:.1f}" y="{height - 8}" font-size="11" fill="#66788c" text-anchor="middle">{e(label[:12])}</text>')
    out.append("</svg>")
    out.append('<div class="legend"><span class="chip"><span class="dot" style="background:#24364b"></span>Actual (avg)</span>'
               '<span class="chip"><span class="dot" style="background:#1d7a6c"></span>Recommended</span></div>')
    return "".join(out)


def sparkline(values, color=NAVY, width=150, height=38):
    vals = [float(v) for v in values]
    if len(vals) < 2:
        return '<span class="muted">—</span>'
    vmax = max(vals) or 1
    pts = " ".join(f"{width * i / (len(vals) - 1):.1f},{height - 3 - (height - 7) * v / vmax:.1f}"
                   for i, v in enumerate(vals))
    return f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}"><polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.8"/></svg>'


def donut_css(pairs):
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


def heatmap_html(incidents, store_ids):
    if incidents is None or incidents.empty or "hour" not in incidents.columns:
        return '<p class="muted">No theft incidents recorded.</p>'
    hours = list(range(int(incidents["hour"].min()), int(incidents["hour"].max()) + 1))
    counts = incidents.groupby(["store_id", "hour"]).size().to_dict()
    vmax = max(counts.values()) if counts else 1
    head = "".join(f"<th>{h}:00</th>" for h in hours)
    rows = []
    for sid in store_ids:
        cells = [f"<td class='hm-lab'>{e(sid)}</td>"]
        for h in hours:
            v = counts.get((sid, h), 0)
            a = 0.06 + 0.85 * (v / vmax) if v else 0.0
            fg = "#fff" if v and v / vmax > 0.45 else "#33475b"
            cells.append(f'<td class="hm" style="background:rgba(192,57,43,{a:.2f});color:{fg}">{v or ""}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class="tbl-wrap"><table class="heat"><thead><tr><th>Store \\ Hour</th>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="muted">Darker red = more incidents. Highest cell is the priority patrol window.</p>')


def funnel_html(visits, purchases):
    visits = float(visits or 0); purchases = float(purchases or 0)
    non = max(visits - purchases, 0)
    def row(label, v, color):
        w = (v / visits * 100) if visits else 0
        return (f'<div class="fun-row"><span class="fun-lab">{label}</span>'
                f'<div class="fun-bar"><div class="fun-fill" style="width:{max(w,1.5):.1f}%;background:{color}"></div></div>'
                f'<b>{num(v)}</b><span class="muted">{pct(v / visits if visits else 0)}</span></div>')
    return row("Visited store", visits, NAVY) + row("Purchased", purchases, TEAL) + row("Did not purchase", non, "#b9c4d4")


def hbar(value, vmax, color=NAVY, suffix=""):
    w = 0 if not vmax else max(0, min(100, float(value) / float(vmax) * 100))
    return (f'<div class="hbar"><div class="hbar-fill" style="width:{w:.1f}%;background:{color}"></div>'
            f'<span>{e(suffix)}</span></div>')


def badge(text, kind=""):
    return f'<span class="badge {kind}">{e(text)}</span>'


def delta_pill(cur, prev, good_up=True, as_pp=False):
    """Period-over-period delta pill. as_pp=True treats values as rates (0-1)."""
    if prev is None or pd.isna(prev) or prev == 0 or cur is None or pd.isna(cur):
        return '<span class="delta flat">— vs prior</span>'
    if as_pp:
        d = (float(cur) - float(prev)) * 100
        txt = f"{d:+.1f} pts"
    else:
        d = (float(cur) - float(prev)) / abs(float(prev)) * 100
        txt = f"{d:+.1f}%"
    if abs(d) < 0.05:
        return '<span class="delta flat">±0.0% vs prior</span>'
    good = (d > 0) if good_up else (d < 0)
    arrow = "▲" if d > 0 else "▼"
    return f'<span class="delta {"good" if good else "bad"}">{arrow} {txt} vs prior</span>'


# --------------------------------------------------------------------------- #
# Period comparison + auto insights
# --------------------------------------------------------------------------- #
def _window_metrics(df):
    """Last-window vs prior-window metrics (equal length, from the tail)."""
    if df.empty:
        return {}, {}
    dates = pd.to_datetime(df["business_date"])
    uniq = sorted(dates.dt.date.unique())
    if len(uniq) < 4:
        return {}, {}
    w = min(30, len(uniq) // 2)
    cur_dates, prev_dates = set(uniq[-w:]), set(uniq[-2 * w:-w])
    d = df.assign(_d=dates.dt.date)
    def agg(sub):
        v, p = sub["total_customer_visit"].sum(), sub["customer_purchase"].sum()
        return {"visits": float(v), "purchases": float(p),
                "conv": float(p / v) if v else 0.0,
                "theft": float(sub["theft_flag"].sum()),
                "open_hours": float(sub["open_hours"].mean()) if len(sub) else 0.0}
    return agg(d[d["_d"].isin(cur_dates)]), agg(d[d["_d"].isin(prev_dates)])


def _insights(an, df, shifts, cur, prev, predictions):
    ss, cs, theft = an["store_summary"], an["cashier_summary"], an["theft"]
    out = []
    if not ss.empty:
        best = ss.iloc[0]
        worst_conv = ss.loc[ss["conversion_rate"].idxmin()]
        out.append(("🏆 Store leader", f"{best['store_id']} leads with {pct(best['conversion_rate'])} conversion "
                                      f"and performance score {best['performance_score']:.0f}."))
        out.append(("⚠️ Biggest leak", f"{worst_conv['store_id']} converts only {pct(worst_conv['conversion_rate'])} "
                                       f"despite {num(worst_conv['visits_per_day'], 0)} visits/day — "
                                       f"highest purchase-opportunity loss in the company."))
    hot = theft.get("hotspots", pd.DataFrame())
    if hot is not None and not hot.empty:
        r = hot.iloc[0]
        out.append(("🚨 Theft hotspot", f"Store {r['store_id']} at {int(r['hour'])}:00 recorded "
                                        f"{int(r['incidents'])} incidents — the single riskiest window. "
                                        f"High-risk stores: {', '.join(theft.get('high_risk_stores') or []) or 'none'}."))
    if cur and prev:
        dpp = (cur.get("conv", 0) - prev.get("conv", 0)) * 100
        out.append(("📈 Conversion trend", f"Company conversion moved {dpp:+.1f} pts vs the prior window "
                                           f"({pct(prev.get('conv', 0))} → {pct(cur.get('conv', 0))})."))
    if not cs.empty:
        top = cs.iloc[0]
        disc = cs.loc[cs["avg_discrepancy"].idxmax()] if "avg_discrepancy" in cs.columns else None
        txt = f"Top activity efficiency: {top['cashier_id']} ({top['efficiency_score']:.0f}/100)."
        if disc is not None and disc["avg_discrepancy"] > 40:
            txt += f" Highest cash-deviation flag: {disc['cashier_id']} (audit-review priority)."
        out.append(("👥 People", txt))
    wr = an["workforce"].get("rows", pd.DataFrame())
    if not wr.empty and "gap" in wr.columns:
        g = wr.loc[wr["gap"].abs().idxmax()]
        if abs(g["gap"]) >= 0.75:
            out.append(("🧑‍🤝‍🧑 Staffing", f"Largest gap: {g['store_id']} — "
                        f"{'needs ~' + num(g['recommended_cashiers'], 1) + ' cashiers (rostered ' + num(g['avg_cashiers_actual'], 1) + ')'}"
                        f"{' or is over-rostered by ~' + num(abs(g['gap']), 1) if g['verdict'] == 'excess_staff' else ''}."))
    return out[:4]


def _dq_stats(df, shifts):
    """Data-quality / operational-hygiene strip."""
    items = []
    if not df.empty:
        items.append(("Late opens", pct(df["late_open_flag"].mean(), 0), f"{int(df['late_open_flag'].sum())} store-days"))
        items.append(("Early closes", pct(df["early_close_flag"].mean(), 0), f"{int(df['early_close_flag'].sum())} store-days"))
        items.append(("Zero-paperwork days", num(((df["paperwork_count"] == 0) & (df["cashiers_count_in_store"] > 0)).sum()),
                      "with cashiers rostered"))
    if shifts is not None and not shifts.empty:
        items.append(("Missing logouts", pct(shifts["not_logged_out"].mean(), 1) if "not_logged_out" in shifts.columns else "-",
                      f"{int(shifts['not_logged_out'].sum())} shifts" if "not_logged_out" in shifts.columns else ""))
        items.append(("Idle shifts", num(shifts["idle_flag"].sum()) if "idle_flag" in shifts.columns else "-",
                      "0 paperwork & 0 cash counts"))
        items.append(("Late logins >30m", pct(shifts["late_login_flag"].mean(), 0) if "late_login_flag" in shifts.columns else "-",
                      f"{int(shifts['late_login_flag'].sum())} shifts" if "late_login_flag" in shifts.columns else ""))
    return items


# --------------------------------------------------------------------------- #
# Section builders
# --------------------------------------------------------------------------- #
def _kpi(label, value, delta_html="", sub=""):
    return (f'<div class="kpi"><div class="kpi-label">{e(label)}</div>'
            f'<div class="kpi-value">{e(value)}</div>{delta_html}'
            f'<div class="kpi-sub">{e(sub)}</div></div>')


def _section(no, title, takeaway, body, wide=False):
    cls = "card wide" if wide else "card"
    tk = f'<p class="takeaway">{takeaway}</p>' if takeaway else ""
    return (f'<section class="{cls}"><div class="sec-head"><span class="sec-no">{e(no)}</span>'
            f'<div><h2>{e(title)}</h2>{tk}</div></div>{body}</section>')


def _table(headers, rows):
    if not rows:
        return '<p class="muted">No data</p>'
    th = "".join(f"<th>{e(h)}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tbl-wrap"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def _report_links():
    company = REPORTS / "company" / "company_report.pdf"
    btns = '<a class="btn primary" href="/reports/company">Company report (PDF)</a>' if company.exists() else ""
    store_pdfs = sorted((REPORTS / "stores").glob("*/store_report.pdf")) if (REPORTS / "stores").exists() else []
    cashier_pdfs = sorted((REPORTS / "cashiers").glob("*/cashier_report.pdf")) if (REPORTS / "cashiers").exists() else []
    sl = " ".join(f'<a class="btn small" href="/reports/stores/{e(p.parent.name)}">{e(p.parent.name)} PDF</a>' for p in store_pdfs)
    cl = " ".join(f'<a class="btn small ghost" href="/reports/cashiers/{e(p.parent.name)}">{e(p.parent.name)}</a>' for p in cashier_pdfs[:30])
    return (f'<div class="dl-row">{btns}</div>'
            f'<p style="margin:12px 0 4px"><b>Stores:</b> {sl or "<span class=muted>none yet</span>"}</p>'
            f'<p style="margin:4px 0"><b>Cashiers:</b> {cl or "<span class=muted>none yet</span>"}</p>')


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
        ms = ", ".join(f"{k}={round(v, 3)}" for k, v in info.get("metrics", {}).items())
        rows.append([e(target), e(info.get("model_name", "-")), e("tuned" if info.get("tuned") else "standard"), e(ms)])
    return _table(["Target", "Best model", "Mode", "Held-out test metrics"], rows)


def _store_drilldown(sid, an, df, shifts, predictions):
    g = df[df["store_id"] == sid].sort_values("business_date") if not df.empty else df
    if g.empty:
        return ""
    conv = g["customer_purchase"].sum() / max(1, g["total_customer_visit"].sum())
    ss = an["store_summary"]
    row = ss[ss["store_id"] == sid] if not ss.empty else pd.DataFrame()
    r0 = row.iloc[0] if not row.empty else None
    cs = an["cashier_summary"]
    cs_s = cs[cs["store_id"] == sid].head(3) if not cs.empty else pd.DataFrame()
    wr = an["workforce"].get("rows", pd.DataFrame())
    wr_s = wr[wr["store_id"] == sid] if not wr.empty else pd.DataFrame()
    verdict = wr_s.iloc[0]["verdict"].replace("_", " ") if not wr_s.empty else "—"
    s_alerts = [a for a in an["alerts"] if a.get("store_id") == sid]
    top_cash = (" · ".join(f"{r.cashier_id} ({r.efficiency_score:.0f})" for r in cs_s.itertuples())
                if not cs_s.empty else "—")
    pred_txt = "—"
    if predictions is not None and not predictions.empty and "store_id" in predictions.columns:
        pr = predictions[predictions["store_id"] == sid]
        if not pr.empty:
            pr = pr.iloc[0]
            pred_txt = (f"Tomorrow: ~{num(pr.get('pred_total_customer_visit', 0), 0)} visits · "
                        f"~{num(pr.get('pred_customer_purchase', 0), 0)} purchases · "
                        f"theft risk {pct(pr.get('pred_theft_probability', 0), 0)} · "
                        f"cashiers ~{num(pr.get('pred_cashiers_count_in_store', 0), 1)}")
    return f"""<div class="drill panel" id="drill-{e(sid)}" hidden>
      <div class="drill-head"><h3>{e(sid)} — {e(g['store_name'].iloc[0] if 'store_name' in g.columns else sid)}</h3>
      <span class="spacer"></span>{badge(verdict, 'high' if verdict == 'needs more staff' else 'ok')}
      <a class="btn small" href="/reports/stores/{e(sid)}">Store PDF</a></div>
      <div class="mini-kpis">
        <div><span>Visits</span><b>{num(g['total_customer_visit'].sum())}</b></div>
        <div><span>Conversion</span><b>{pct(conv)}</b></div>
        <div><span>Avg open hrs</span><b>{num(g['open_hours'].mean(), 1)}</b></div>
        <div><span>Visits/hr</span><b>{num(g['visits_per_hour'].mean(), 1)}</b></div>
        <div><span>Theft days</span><b>{num(g['theft_flag'].sum())}</b></div>
        <div><span>Perf. score</span><b>{num(r0['performance_score'], 0) if r0 is not None else '-'}</b></div>
      </div>
      <div class="grid2b"><div><div class="mini-title">Daily visits trend</div>{sparkline(g['total_customer_visit'].tolist(), NAVY, 320, 70)}</div>
      <div><div class="mini-title">Top cashiers (efficiency)</div><p class="drill-txt">{e(top_cash)}</p>
      <div class="mini-title">Forecast</div><p class="drill-txt">{e(pred_txt)}</p>
      <div class="mini-title">Alerts for this store ({len(s_alerts)})</div>
      <p class="drill-txt">{e(s_alerts[0]['message'][:160]) if s_alerts else 'None active.'}</p></div></div>
    </div>"""


# --------------------------------------------------------------------------- #
# Main render
# --------------------------------------------------------------------------- #
def render_dashboard(an, df, shifts, incidents, predictions):
    ss, cs = an["store_summary"], an["cashier_summary"]
    theft, cust, wf = an["theft"], an["customer"], an["workforce"]
    alerts, assertions = an["alerts"], an["assertions"]
    cur, prev = _window_metrics(df)
    high_risk = theft.get("high_risk_stores") or []
    period = f"{df['business_date'].min()} → {df['business_date'].max()}" if not df.empty else "-"
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    total_visits = int(df["total_customer_visit"].sum()) if not df.empty else 0
    total_purchases = int(df["customer_purchase"].sum()) if not df.empty else 0
    overall_conv = total_purchases / total_visits if total_visits else 0
    store_ids = sorted(df["store_id"].astype(str).unique()) if not df.empty else []

    # ---- insights strip ---------------------------------------------------- #
    insights = _insights(an, df, shifts, cur, prev, predictions)
    insight_html = "".join(
        f'<div class="insight"><div class="ins-title">{e(t)}</div><p>{e(x)}</p></div>'
        for t, x in insights) or '<div class="insight"><p class="muted">No insights yet.</p></div>'

    # ---- KPI cards with deltas ---------------------------------------------- #
    n_theft_days = int(df["theft_flag"].sum()) if not df.empty else 0
    kpis = "".join([
        _kpi("Total visits", num(total_visits), delta_pill(cur.get("visits"), prev.get("visits")),
             f"{num(df['business_date'].nunique())} trading days"),
        _kpi("Total purchases", num(total_purchases), delta_pill(cur.get("purchases"), prev.get("purchases")),
             f"{num(total_visits - total_purchases)} did not purchase"),
        _kpi("Conversion rate", pct(overall_conv), delta_pill(cur.get("conv"), prev.get("conv"), as_pp=True),
             "purchases ÷ visits"),
        _kpi("Theft days", num(n_theft_days), delta_pill(cur.get("theft"), prev.get("theft"), good_up=False),
             f"{len(high_risk)} high-risk store(s)"),
        _kpi("Avg open hours", num(df["open_hours"].mean(), 1) if not df.empty else "-",
             delta_pill(cur.get("open_hours"), prev.get("open_hours")), "per store-day"),
        _kpi("Active alerts", num(len(alerts)), "",
             f"{sum(1 for a in alerts if a['severity'] == 'high')} high severity"),
        _kpi("Avg performance score", num(ss["performance_score"].mean(), 1) if not ss.empty else "-",
             "", f"{len(store_ids)} stores ranked"),
        _kpi("Peak customer time",
             f"{cust.get('peak_weekday', '-')} {cust.get('peak_hour') if cust.get('peak_hour') is not None else ''}".strip(),
             "", f"source: {cust.get('peak_hour_source', '-')}"),
    ])

    # ---- 01 Trend ------------------------------------------------------------- #
    trend_body = '<p class="muted">No data</p>'
    conv_body = '<p class="muted">No data</p>'
    if not df.empty:
        daily = df.groupby("business_date").agg(
            v=("total_customer_visit", "sum"), p=("customer_purchase", "sum")).sort_index()
        roll7 = daily["v"].rolling(7, min_periods=1).mean()
        trend_body = svg_lines([
            ("Visits", NAVY, 2.2, daily["v"].tolist()),
            ("Purchases", TEAL, 2.2, daily["p"].tolist()),
            ("Visits (7-day avg)", AMBER, 1.6, roll7.tolist()),
        ]) + f'<p class="muted">{e(daily.index.min())} → {e(daily.index.max())} · {len(daily)} days · amber line = smoothed demand</p>'
        conv_daily = (daily["p"] / daily["v"].replace(0, pd.NA)).fillna(0)
        conv_body = svg_lines([
            ("Daily conversion", "#b9c4d4", 1.4, conv_daily.tolist()),
            ("7-day average", TEAL, 2.4, conv_daily.rolling(7, min_periods=1).mean().tolist()),
        ], fmt=lambda v: f"{v:.0%}")
    trend_take = ""
    if cur and prev:
        dv = (cur["visits"] - prev["visits"]) / prev["visits"] * 100 if prev["visits"] else 0
        trend_take = (f"Demand is running {'higher' if dv >= 0 else 'lower'} than the prior window "
                      f"({dv:+.1f}% visits); the amber 7-day line shows the underlying trend without daily noise.")
    trend_section = (f'<div class="grid2">{_section("01", "Demand trend", trend_take, trend_body)}'
                     f'{_section("02", "Conversion trend", "Teal line = 7-day average conversion — judge performance on this, not single days.", conv_body)}</div>')

    # ---- 02 Store comparison --------------------------------------------------- #
    scatter_body = '<p class="muted">No data</p>'
    rank_rows = []
    if not ss.empty:
        max_theft = ss["theft_days"].max() or 1
        pts = [(r.store_id, r.visits_per_day, r.conversion_rate, 6 + 11 * (r.theft_days / max_theft),
                RED if r.store_id in high_risk else NAVY, True) for r in ss.itertuples()]
        scatter_body = svg_scatter(pts, xlab="Avg visits / day →", ylab="Conversion rate",
                                   fmtx=lambda v: f"{v:,.0f}", fmty=lambda v: f"{v:.0%}")
        scatter_body += '<p class="muted">Bubble size = theft days · red = high-risk store · top-right = stars, bottom-right = busy but leaky</p>'
        company_conv = overall_conv
        for r in ss.itertuples():
            gap = (r.conversion_rate - company_conv) * 100
            gap_txt = f'<span class="{"good-t" if gap >= 0 else "bad-t"}">{gap:+.1f} pts</span>'
            rank_rows.append([
                num(r.rank_performance), f"<b>{e(r.store_id)}</b>", e(r.store_name),
                num(r.visits), num(r.purchases), pct(r.conversion_rate), gap_txt,
                hbar(r.performance_score, 100, NAVY, f"{r.performance_score:.0f}"),
                num(r.theft_days),
                badge("HIGH RISK", "high") if r.store_id in high_risk else badge("ok", "ok"),
            ])
    sorted_conv = ss.sort_values("conversion_rate", ascending=False) if not ss.empty else ss
    conv_bars = (svg_bars(list(zip(sorted_conv["store_id"], sorted_conv["conversion_rate"] * 100)), TEAL,
                          fmt=lambda v: f"{v:.0f}%") if not ss.empty else '<p class="muted">No data</p>')
    funnel = funnel_html(total_visits, total_purchases)
    comp_take = ""
    if not ss.empty:
        b_, w_ = ss.iloc[0], ss.loc[ss["conversion_rate"].idxmin()]
        comp_take = (f"Best converter {b_['store_id']} ({pct(b_['conversion_rate'])}) vs weakest {w_['store_id']} "
                     f"({pct(w_['conversion_rate'])}): a {(b_['conversion_rate'] - w_['conversion_rate']) * 100:.0f}-pt gap "
                     f"worth ~{num(w_['visits'] * (b_['conversion_rate'] - w_['conversion_rate']), 0)} extra purchases at this scale.")
    comparison_section = (
        _section("03", "Store comparison — who converts traffic into sales?", comp_take,
                 f'<div class="grid3"><div>{scatter_body}</div><div>{conv_bars}'
                 f'<p class="muted" style="text-align:center;margin-top:-8px">Conversion rate by store (ranked)</p></div>'
                 f'<div><div class="mini-title">Company conversion funnel</div>{funnel}</div></div>')
        + _section("", "Full store ranking", "", _table(
            ["#", "Store", "Name", "Visits", "Purchases", "Conv %", "vs company", "Performance",
             "Theft days", "Status"], rank_rows)))

    # ---- store drill-down ------------------------------------------------------- #
    drill_options = '<option value="all">All stores (comparison cards)</option>' + "".join(
        f'<option value="{e(s)}">{e(s)}</option>' for s in store_ids)
    drill_cards = ""
    if not ss.empty:
        cards = []
        for r in ss.itertuples():
            cards.append(
                f'<a class="store-card" href="#drillzone" data-store="{e(r.store_id)}">'
                f'<b>{e(r.store_id)}</b> {badge("HIGH RISK", "high") if r.store_id in high_risk else ""}'
                f'<div class="sc-row"><span>Conv</span><b>{pct(r.conversion_rate)}</b></div>'
                f'<div class="sc-row"><span>Visits/day</span><b>{num(r.visits_per_day, 0)}</b></div>'
                f'<div class="sc-row"><span>Perf.</span><b>{r.performance_score:.0f}</b></div>'
                f'{sparkline(df[df["store_id"] == r.store_id].sort_values("business_date")["total_customer_visit"].tolist(), NAVY, 190, 40)}'
                f'</a>')
        drill_cards = '<div class="store-cards">' + "".join(cards) + "</div>"
    drills = "".join(_store_drilldown(s, an, df, shifts, predictions) for s in store_ids)
    drill_section = f"""<section class="card" id="drillzone">
      <div class="sec-head"><span class="sec-no">04</span><div><h2>Store drill-down</h2>
      <p class="takeaway">Pick a store to isolate its trend, people, forecast and alerts — the same isolation the PDF reports use.</p></div>
      <span class="spacer"></span><label class="sel-lab">Store <select id="storeSel">{drill_options}</select></label></div>
      <div class="drill panel" id="drill-all">{drill_cards or '<p class="muted">No store data</p>'}</div>{drills}</section>"""

    # ---- 05 Theft & security ------------------------------------------------------ #
    by_hour = theft.get("by_hour", pd.DataFrame())
    hour_pairs = [(f"{h}:00", 0) for h in range(24)]
    if not by_hour.empty:
        m = dict(zip(by_hour["hour"].astype(int), by_hour["count"]))
        hour_pairs = [(f"{h}:00", m.get(h, 0)) for h in range(24)]
    by_type = theft.get("by_type", pd.DataFrame())
    type_pairs = list(zip(by_type["theft_type"], by_type["count"])) if not by_type.empty else []
    bw = theft.get("by_weekday", pd.DataFrame())
    bw_pairs = list(zip(bw["weekday_name"], bw["count"])) if not bw.empty else []
    hot = theft.get("hotspots", pd.DataFrame())
    hot_take = ""
    if hot is not None and not hot.empty:
        r0 = hot.iloc[0]
        hot_take = (f"Priority window: {r0['store_id']} at {int(r0['hour'])}:00 ({int(r0['incidents'])} incidents). "
                    f"Visits↔theft correlation is {theft.get('corr_visits_theftflag', 0):.2f} — "
                    f"{'theft rises with traffic; add presence at peaks.' if theft.get('corr_visits_theftflag', 0) > 0.15 else 'no strong traffic link in this data; target the hotspot hours directly.'}")
    theft_section = (
        _section("05", "Theft & security intelligence", hot_take,
                 f'<div class="mini-title">Incidents by store × hour (heatmap)</div>'
                 f'{heatmap_html(incidents, store_ids)}'
                 f'<div class="grid2b" style="margin-top:14px"><div>{donut_css(type_pairs)}</div>'
                 f'<div>{svg_bars(bw_pairs, RED, fmt=lambda v: f"{v:.0f}")}'
                 f'<p class="muted" style="text-align:center;margin-top:-8px">Incidents by weekday</p></div></div>')
        + _section("", "Theft by hour of day", "", svg_bars(hour_pairs, RED, fmt=lambda v: f"{v:.0f}")))

    # ---- 06 Customers --------------------------------------------------------------- #
    cw = cust.get("by_weekday", pd.DataFrame())
    cw_pairs = list(zip(cw["weekday_name"], cw["conversion"] * 100)) if not cw.empty else []
    cm = cust.get("by_month", pd.DataFrame())
    cm_pairs = list(zip(cm["month_name"], cm["visits"])) if not cm.empty else []
    cw_rows = [[e(r.weekday_name), num(r.visits), num(r.purchases), pct(r.conversion)] for r in cw.itertuples()] if not cw.empty else []
    cust_take = (f"Peak day is {cust.get('peak_weekday', '-')} and peak hour is "
                 f"{cust.get('peak_hour') if cust.get('peak_hour') is not None else 'not observable in daily-grain data'} "
                 f"({cust.get('peak_hour_source', '-')}). Conversion vs cashier count correlation: "
                 f"{cust.get('corr_conversion_cashiers', 0):.2f}.")
    customer_section = _section(
        "06", "Customer behaviour", cust_take,
        f'<div class="grid3"><div>{svg_bars(cw_pairs, TEAL, fmt=lambda v: f"{v:.0f}%")}'
        f'<p class="muted" style="text-align:center;margin-top:-8px">Conversion by weekday</p></div>'
        f'<div>{svg_bars(cm_pairs, BLUE, fmt=lambda v: f"{v:,.0f}")}'
        f'<p class="muted" style="text-align:center;margin-top:-8px">Avg visits by month (seasonality)</p></div>'
        f'<div>{_table(["Weekday", "Avg visits", "Avg purchases", "Conv"], cw_rows)}</div></div>')

    # ---- 07 People & cash ------------------------------------------------------------- #
    cash_rows = []
    if not cs.empty:
        emax = cs["efficiency_score"].max() or 1
        for r in cs.head(15).itertuples():
            cash_rows.append([
                num(r.rank_efficiency), f"<b>{e(r.cashier_id)}</b>", e(r.store_id),
                hbar(r.efficiency_score, emax, BLUE, f"{r.efficiency_score:.0f}"),
                num(r.paperwork_per_hour, 1), num(r.cash_per_hour, 1), num(r.theft_present_count),
                badge("audit review", "high") if r.avg_discrepancy > 50 else badge("ok", "ok")])
    scatter_pts = []
    if not cs.empty:
        n = len(cs)
        for r in cs.itertuples():
            scatter_pts.append((r.cashier_id, r.paperwork_per_hour, r.cash_per_hour, 6,
                                RED if r.avg_discrepancy > 50 else NAVY,
                                r.rank_efficiency <= 3 or r.rank_efficiency >= n - 2))
    ch_store = an["cash_handling"].get("store", pd.DataFrame())
    ch_rows = [[e(r.store_id), num(r.avg_discrepancy, 0), num(r.discrepancy_days), num(r.paperwork_cash_ratio, 2)]
               for r in ch_store.itertuples()] if not ch_store.empty else []
    dq_items = "".join(f'<div class="dq"><span>{e(k)}</span><b>{e(v)}</b><small>{e(s)}</small></div>'
                        for k, v, s in _dq_stats(df, shifts))
    people_take = ""
    if not cs.empty:
        t_ = cs.iloc[0]
        people_take = (f"Efficiency is an activity proxy (paperwork + cash counts per hour), not quality. "
                       f"Top: {t_['cashier_id']} ({t_['efficiency_score']:.0f}/100). Red dots = cash-deviation flags to audit.")
    people_section = (
        _section("07", "People & cash handling", people_take,
                 f'<div class="grid2b"><div>{svg_scatter(scatter_pts, xlab="Paperwork / hour →", ylab="Cash counts / hour",fmtx=lambda v: f"{v:.1f}", fmty=lambda v: f"{v:.1f}", label_all=False)}'
                       f'<p class="muted">Each dot = one cashier · red = deviation flag · labels = top/bottom efficiency</p></div>'
                 f'<div><div class="mini-title">Cash-handling consistency by store (proxy)</div>'
                 f'{_table(["Store", "Avg deviation", "Deviation days", "Paperwork:cash"], ch_rows)}'
                 f'<p class="muted">Deviation = ratio vs store median. True shortage/overage needs till totals.</p></div></div>')
        + _section("", "Cashier leaderboard — Top 15 activity efficiency",
                   "Use for coaching/workload conversations, never as sole grounds for discipline.",
                   _table(["#", "Cashier", "Store", "Efficiency", "Paperwork/hr", "Cash/hr", "Theft-present", "Cash check"], cash_rows))
        + _section("", "Data quality & hygiene", "These rates explain how much to trust the numbers above.",
                   f'<div class="dq-grid">{dq_items}</div>'))

    # ---- 08 Workforce ------------------------------------------------------------------- #
    wr = wf.get("rows", pd.DataFrame())
    wf_rows, grouped = [], []
    if not wr.empty:
        for r in wr.itertuples():
            cls = {"needs_more_staff": "high", "excess_staff": "med", "aligned": "ok"}.get(r.verdict, "")
            gap = r.gap
            wf_rows.append([e(r.store_id), num(r.avg_cashiers_actual, 1), num(r.expected_visits_next_day, 0),
                            num(r.recommended_cashiers, 1),
                            f'<span class="{"good-t" if gap >= 0 else "bad-t"}">{gap:+.1f}</span>',
                            badge(r.verdict.replace("_", " "), cls)])
            grouped.append((r.store_id, r.avg_cashiers_actual, r.recommended_cashiers))
    wf_take = ""
    if not wr.empty:
        need = wr[wr["verdict"] == "needs_more_staff"]
        excess = wr[wr["verdict"] == "excess_staff"]
        wf_take = (f"Median shift length {e(wf.get('ideal_shift_hours'))}h · "
                   f"{len(need)} store(s) under-rostered for tomorrow's forecast, {len(excess)} over-rostered. "
                   f"Recommendation = forecast visits ÷ the store's own median visits-per-cashier.")
    workforce_section = _section(
        "08", "Workforce planning", wf_take,
        f'<div class="grid2b"><div>{svg_grouped(grouped)}</div>'
        f'<div>{_table(["Store", "Actual (avg)", "Exp. visits", "Recommended", "Gap", "Verdict"], wf_rows)}</div></div>')

    # ---- 09 Forecast ----------------------------------------------------------------------- #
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
                hbar(tp * 100, 100, RED if tp > 0.4 else AMBER, pct(tp)),
                num(getattr(r, "pred_cashiers_count_in_store", 0), 1)])
    exp_theft = float(predictions["pred_theft_probability"].sum()) if (
        predictions is not None and not predictions.empty and "pred_theft_probability" in predictions.columns) else 0
    forecast_section = _section(
        "09", "Forecast — next day", f"Expected theft incidents tomorrow (Σ probabilities): {exp_theft:.2f}. "
        "Probabilities are advisory risk indicators, not proof of wrongdoing.",
        _table(["Store", "Date", "Visits", "Purchases", "Non-purchases", "Conv", "Theft probability", "Cashiers"], pred_rows)
        + f'<div class="mini-title" style="margin-top:14px">Model performance (held-out test)</div>{_model_metrics()}')

    # ---- 10 Action layer --------------------------------------------------------------------- #
    if alerts:
        alert_html = "".join(
            f'<div class="alert sev-{e(a["severity"])}"><b>{e(a["alert_type"].replace("_", " "))}</b> '
            f'{badge(a["severity"], a["severity"])} <span class="muted">{e(a.get("store_id") or "")} {e(a.get("cashier_id") or "")}</span>'
            f'<div>{e(a["message"])}</div></div>' for a in alerts)
    else:
        alert_html = '<p class="muted">No active alerts 🎉</p>'
    alerts_section = _section("10", f"Alerts & monitoring ({len(alerts)} active)", "Work these top-down: high severity first.", alert_html)

    if assertions:
        show = assertions[:25]
        asserts_html = "<ul class='assert-list'>" + "".join(
            f'<li>{badge(a["category"], "cat")}<b>{e(a["subject"])}</b> — {e(a["assertion"])}</li>'
            for a in show) + "</ul>"
        if len(assertions) > len(show):
            asserts_html += f'<p class="muted">…and {len(assertions) - len(show)} more in the company PDF / <code>/analytics/assertions</code></p>'
    else:
        asserts_html = '<p class="muted">No threshold-based assertions in this period.</p>'
    assertions_section = _section("11", "Company assertions (rule-based)",
                                  "Each assertion states its evidence; proxy labels are explicit where source data can't prove the outcome.",
                                  asserts_html)
    reports_section = _section("12", "Download reports (PDF)", "Company PDF is HQ-only; store/cashier PDFs contain only that subject's data.",
                               _report_links())

    n_stores = ss["store_id"].nunique() if not ss.empty else 0
    n_days = df["business_date"].nunique() if not df.empty else 0

    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>Store Analytics Dashboard</title><style>", _CSS, "</style></head><body>",
        '<div class="layout"><aside>',
        '<div class="brand">🏪 Store<br>Analytics</div><div class="brand-sub">Data analyst dashboard</div>',
        "<nav>",
        '<a href="#exec">Executive summary</a><a href="#trend">Trend</a><a href="#stores">Store comparison</a>',
        '<a href="#drillzone">Store drill-down</a><a href="#theft">Theft &amp; security</a>',
        '<a href="#customers">Customers</a><a href="#people">People &amp; cash</a>',
        '<a href="#workforce">Workforce</a><a href="#forecast">Forecast</a>',
        '<a href="#alerts">Alerts</a><a href="#assertions">Assertions</a><a href="#reports">Reports</a>',
        "</nav>",
        '<div class="side-box"><b>Quick links</b>',
        '<a class="btn primary" href="/reports/company">Company PDF</a>',
        '<a class="btn" href="/docs">API docs</a><a class="btn" href="/analytics/company">JSON analytics</a>',
        '<a class="btn" href="/health">System health</a></div>',
        '<div class="side-foot">Scores are advisory<br>review indicators.</div>',
        "</aside><main>",
        "<header class='topbar'><div><h1>Store Analytics Dashboard</h1>",
        f"<p>Period <b>{e(period)}</b> · {num(n_stores)} stores · {num(n_days)} days · "
        f"Comparison: last {len(set(pd.to_datetime(df['business_date']).dt.date.unique())) if not df.empty else 0} days vs prior window · Generated {e(generated)}</p></div>",
        "<button class='btn' id='genBtn'>🔄 Regenerate PDF reports</button></header>",
        f'<section id="exec"><div class="sec-head"><span class="sec-no">★</span><div><h2>Executive summary — what matters now</h2>'
        f'<p class="takeaway">Overall conversion {pct(overall_conv)} on {num(total_visits)} visits. Start here, then drill into the sections below.</p></div></div>',
        f'<div class="insights">{insight_html}</div>',
        f'<div class="kpis">{kpis}</div></section>',
        f'<div id="trend">{trend_section}</div>',
        f'<div id="stores">{comparison_section}</div>',
        drill_section,
        f'<div id="theft">{theft_section}</div>',
        f'<div id="customers">{customer_section}</div>',
        f'<div id="people">{people_section}</div>',
        f'<div id="workforce">{workforce_section}</div>',
        f'<div id="forecast">{forecast_section}</div>',
        f'<div id="alerts">{alerts_section}</div>',
        f'<div id="assertions">{assertions_section}</div>',
        f'<div id="reports">{reports_section}</div>',
        '<footer>Store isolation: store/cashier PDFs contain only that subject\'s data; company PDF is HQ-only. '
        'Proxy metrics are labelled where source fields cannot prove the underlying outcome.</footer>',
        "</main></div>", _JS, "</body></html>",
    ]
    return "".join(parts)


_CSS = """
*{box-sizing:border-box} body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#edf0f4;color:#1c2733}
.layout{display:flex;min-height:100vh}
aside{width:252px;flex:0 0 252px;background:#101d2e;color:#c6d2e0;padding:22px 16px;position:sticky;top:0;height:100vh;overflow:auto}
.brand{font-size:19px;font-weight:800;color:#fff;line-height:1.25} .brand-sub{font-size:12px;opacity:.65;margin:2px 0 20px}
aside nav a{display:block;color:#c6d2e0;text-decoration:none;padding:8px 11px;border-radius:8px;font-size:13.5px;margin:2px 0}
aside nav a:hover{background:#1d3249;color:#fff}
aside .side-box{margin-top:22px;border-top:1px solid #263d57;padding-top:14px;font-size:12px}
aside .btn{display:block;text-align:center;margin:6px 0;background:#24364b} aside .btn.primary{background:#b03a2e}
aside .side-foot{margin-top:20px;font-size:11px;opacity:.55;line-height:1.5}
main{flex:1;padding:22px 26px;min-width:0;max-width:1560px}
.topbar{display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:10px;margin-bottom:14px}
.topbar h1{margin:0;font-size:25px;color:#16283f} .topbar p{margin:4px 0;color:#5b6b7d;font-size:13px}
.sec-head{display:flex;align-items:flex-start;gap:12px;margin-bottom:12px}
.sec-no{background:#24364b;color:#fff;font-weight:700;font-size:13px;border-radius:8px;padding:5px 10px;margin-top:2px;flex:0 0 auto}
.sec-head h2{margin:1px 0 2px;font-size:18px;color:#16283f}
.takeaway{margin:0;color:#5b6b7d;font-size:13px;max-width:920px}
.card{background:#fff;border-radius:14px;padding:18px 20px;box-shadow:0 1px 5px rgba(20,40,70,.07);margin-bottom:18px;border:1px solid #e2e8f0}
.insights{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-bottom:16px}
.insight{background:#16283f;color:#e8eef4;border-radius:12px;padding:13px 15px} .ins-title{font-weight:700;font-size:13.5px;margin-bottom:5px}
.insight p{margin:0;font-size:12.5px;line-height:1.5;color:#b9c6d6}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(178px,1fr));gap:12px;margin-bottom:18px}
.kpi{background:#fff;border-radius:12px;padding:14px 15px;box-shadow:0 1px 4px rgba(20,40,70,.07);border:1px solid #e2e8f0;border-top:3px solid #24364b}
.kpi-label{font-size:11px;text-transform:uppercase;letter-spacing:.5px;color:#72849a;font-weight:700}
.kpi-value{font-size:25px;font-weight:800;margin:5px 0 4px;color:#16283f} .kpi-sub{font-size:11.5px;color:#8496ab;margin-top:4px}
.delta{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:20px}
.delta.good{background:#dcf2ec;color:#146c59} .delta.bad{background:#fbe4e0;color:#b03a2e} .delta.flat{background:#e8eef5;color:#72849a}
.good-t{color:#146c59;font-weight:700} .bad-t{color:#b03a2e;font-weight:700}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px} .grid2 .card{margin-bottom:18px}
.grid2b{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.grid3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:20px}
.mini-title{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.4px;color:#72849a;margin:4px 0 10px}
.muted{color:#8496ab;font-size:12px} .legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:#5b6b7d;margin-top:4px}
.chip{display:inline-flex;align-items:center} .dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
.tbl-wrap{overflow-x:auto} table{border-collapse:collapse;width:100%;font-size:13px}
th{text-align:left;color:#72849a;font-weight:600;padding:7px 8px;border-bottom:2px solid #e3e8ef;white-space:nowrap}
td{padding:7px 8px;border-bottom:1px solid #eef1f5;vertical-align:middle}
table.heat td.hm{text-align:center;font-weight:700;border:1px solid #fff} td.hm-lab{font-weight:700;background:#f7f9fb}
.badge{display:inline-block;padding:2px 9px;border-radius:20px;font-size:11px;font-weight:700;background:#e8eef5;color:#33475b;white-space:nowrap}
.badge.high{background:#fbe4e0;color:#b03a2e} .badge.med{background:#fdf0d5;color:#9a6b0f} .badge.ok{background:#dcf2ec;color:#1e6b57} .badge.cat{background:#e8eef5;color:#24364b;margin-right:6px}
.hbar{position:relative;background:#eef1f5;border-radius:5px;height:17px;min-width:92px}
.hbar-fill{position:absolute;left:0;top:0;bottom:0;border-radius:5px} .hbar span{position:relative;font-size:11px;padding-left:6px;line-height:17px;font-weight:700}
.donut-wrap{display:flex;gap:20px;align-items:center;flex-wrap:wrap}
.donut{width:168px;height:168px;border-radius:50%;position:relative;flex:0 0 auto}
.donut-hole{position:absolute;inset:38px;background:#fff;border-radius:50%;display:flex;flex-direction:column;align-items:center;justify-content:center}
.donut-hole b{font-size:21px} .donut-hole span{font-size:11px;color:#8496ab}
.donut-legend{flex:1;min-width:170px} .legend-row{display:flex;gap:7px;align-items:center;padding:4px 0;font-size:13px} .legend-row b{margin-left:auto}
.fun-row{display:flex;align-items:center;gap:10px;margin:9px 0;font-size:13px} .fun-lab{width:118px;color:#5b6b7d}
.fun-bar{flex:1;background:#eef1f5;border-radius:6px;height:20px} .fun-fill{height:20px;border-radius:6px}
.kv{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #eef1f5;font-size:13px}
.btn{display:inline-block;background:#24364b;color:#fff!important;text-decoration:none;padding:8px 14px;border-radius:8px;font-size:13px;border:0;cursor:pointer}
.btn.primary{background:#b03a2e} .btn.small{padding:4px 10px;font-size:12px;margin:2px} .btn.small.ghost{background:#5b6b7d} .btn:hover{opacity:.88}
.dl-row{margin-bottom:4px} .sel-lab{font-size:13px;font-weight:600;color:#5b6b7d} .sel-lab select{padding:7px 10px;border-radius:8px;border:1px solid #c4cedb;font-size:13px;background:#fff}
.spacer{flex:1}
.drill-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap} .drill-head h3{margin:0}
.mini-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin:14px 0}
.mini-kpis>div{background:#f4f7fa;border-radius:10px;padding:10px 12px} .mini-kpis span{display:block;font-size:11px;color:#72849a;text-transform:uppercase;letter-spacing:.4px}
.mini-kpis b{font-size:19px} .drill-txt{font-size:13px;color:#33475b;margin:2px 0 10px}
.store-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.store-card{display:block;text-decoration:none;color:#1c2733;border:1px solid #e2e8f0;border-radius:12px;padding:13px 14px;background:#fbfcfe}
.store-card:hover{border-color:#24364b} .store-card b{font-size:15px} .sc-row{display:flex;justify-content:space-between;font-size:12.5px;padding:3px 0;color:#5b6b7d}
.dq-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.dq{background:#f4f7fa;border-radius:10px;padding:11px 13px} .dq span{display:block;font-size:11px;color:#72849a;text-transform:uppercase;letter-spacing:.4px}
.dq b{font-size:19px} .dq small{display:block;color:#8496ab;font-size:11px;margin-top:2px}
.alert{border-left:4px solid #8496ab;background:#f7f9fb;border-radius:0 8px 8px 0;padding:10px 12px;margin:8px 0;font-size:13px}
.alert.sev-high{border-color:#c0392b;background:#fdf1ef} .alert.sev-medium{border-color:#d68910;background:#fdf7e7} .alert.sev-low{border-color:#1d7a6c}
.assert-list{margin:0;padding-left:4px;list-style:none} .assert-list li{padding:6px 0;border-bottom:1px solid #eef1f5;font-size:13px}
footer{color:#8496ab;font-size:12px;padding:6px 0 22px}
@media(max-width:1100px){.grid3{grid-template-columns:1fr}}
@media(max-width:900px){.grid2,.grid2b{grid-template-columns:1fr}}
@media(max-width:760px){.layout{flex-direction:column} aside{width:100%;flex:none;height:auto;position:static} aside nav{display:flex;flex-wrap:wrap;gap:2px} aside nav a{padding:6px 8px} main{padding:16px}}
"""

_JS = """
<script>
(function(){
  var sel=document.getElementById('storeSel');
  function show(v){
    document.querySelectorAll('.drill.panel').forEach(function(d){d.style.display='none';});
    var t=document.getElementById('drill-'+v);
    if(t){t.style.display='block';}
  }
  if(sel){sel.addEventListener('change',function(){show(sel.value);});}
  document.querySelectorAll('.store-card').forEach(function(c){
    c.addEventListener('click',function(ev){
      ev.preventDefault();
      var v=c.getAttribute('data-store');
      if(sel){sel.value=v;}
      show(v);
      var z=document.getElementById('drillzone');
      if(z){z.scrollIntoView({behavior:'smooth',block:'start'});}
    });
  });
  var g=document.getElementById('genBtn');
  if(g){g.onclick=async function(){
    g.textContent='Generating…';
    var key=prompt('API key (leave blank if none set):')||'';
    var r=await fetch('/reports/generate',{method:'POST',headers:{'X-API-Key':key}});
    g.textContent=r.ok?'✅ Regenerated — reloading':'🔄 Failed (valid API key needed)';
    if(r.ok){setTimeout(function(){location.reload();},700);}
  };}
})();
</script>
"""


def render_empty_dashboard():
    return """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Store Analytics — Setup</title>
<style>body{font-family:system-ui,sans-serif;background:#edf0f4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}
.box{background:#fff;padding:34px 40px;border-radius:14px;max-width:560px;box-shadow:0 2px 12px rgba(0,0,0,.1)}
pre{background:#101d2e;color:#dbe4ef;padding:14px;border-radius:9px;overflow:auto}</style></head>
<body><div class="box"><h1>🏪 Store Analytics</h1>
<p><b>No operational data yet.</b> Load data, then this dashboard fills automatically:</p>
<pre>python scripts/init_db.py
python scripts/seed_demo.py   # demo data (or load your real tables)
python -m app.train
python -m app.scheduler --now # generates reports + predictions</pre>
<p>API docs: <a href="/docs">/docs</a> · Health: <a href="/health">/health</a></p></div></body></html>"""
