"""Multi-level PDF reporting (ReportLab + Matplotlib/Seaborn).

  reports/company/company_report.pdf            (HQ only)
  reports/stores/<store_id>/store_report.pdf    (that store's data ONLY)
  reports/cashiers/<cashier_id>/cashier_report.pdf (that cashier ONLY)

Store isolation is structural: each store PDF is built exclusively from rows
filtered to that store_id, and the scheduler only ever sends a store its own
file. The company report is only sent to the HQ destination.
"""
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app import analytics as az
from app.config import REPORTS
from app.db import save_alerts
from app.etl import build_features
from app.predict import predict_from

sns.set_theme(style="whitegrid", context="notebook")
NAVY = colors.HexColor("#24364b")


# --------------------------------------------------------------------------- #
# Formatting + PDF plumbing
# --------------------------------------------------------------------------- #
def _fmt_pct(x, digits=1):
    try:
        return f"{float(x):.{digits}%}" if pd.notna(x) else "-"
    except Exception:
        return "-"


def _fmt_num(x, digits=0):
    try:
        return f"{float(x):,.{digits}f}" if pd.notna(x) else "-"
    except Exception:
        return "-"


def _fmt_table(df: pd.DataFrame, columns, headers=None, max_rows=None):
    headers = headers or list(columns)
    data = [[str(h) for h in headers]]
    sub = df.head(max_rows) if max_rows else df
    for _, r in sub.iterrows():
        row = []
        for c in columns:
            v = r[c]
            if ("rate" in c or "conversion" in c) and isinstance(v, float) and 0 <= v <= 1:
                row.append(_fmt_pct(v))
            elif isinstance(v, float):
                row.append(_fmt_num(v, 1) if abs(v) < 1000 else _fmt_num(v, 0))
            else:
                row.append(str(v))
        data.append(row)
    return data


class PdfBuilder:
    def __init__(self, title, subtitle=""):
        self.title = title
        self.subtitle = subtitle
        self.styles = getSampleStyleSheet()
        self.story = [Paragraph(title, self.styles["Title"])]
        if subtitle:
            self.story.append(Paragraph(subtitle, self.styles["BodyText"]))
        self.story.append(Spacer(1, 6))

    def h(self, text):
        self.story.append(Spacer(1, 8))
        self.story.append(Paragraph(text, self.styles["Heading2"]))

    def p(self, text):
        self.story.append(Paragraph(str(text), self.styles["BodyText"]))
        self.story.append(Spacer(1, 4))

    def bullets(self, items):
        for it in items:
            self.story.append(Paragraph(f"&bull; {it}", self.styles["BodyText"]))
        self.story.append(Spacer(1, 4))

    def table(self, data, col_widths=None):
        if not data or len(data) < 1:
            self.p("(no data)")
            return
        t = Table(data, repeatRows=1, colWidths=col_widths)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef2f7")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        self.story.append(t)
        self.story.append(Spacer(1, 6))

    def chart(self, path):
        if path and Path(path).exists():
            self.story.append(Image(str(path), width=170 * mm, height=82 * mm))
            self.story.append(Spacer(1, 6))

    def page_break(self):
        self.story.append(PageBreak())

    def build(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        generated = datetime.now().strftime("%Y-%m-%d %H:%M")

        def footer(canvas, doc):
            canvas.saveState()
            canvas.setFont("Helvetica", 7)
            canvas.setFillColor(colors.grey)
            canvas.drawString(15 * mm, 10 * mm,
                              f"Store Analytics | {self.title} | Generated {generated} | Confidential")
            canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
            canvas.restoreState()

        doc = SimpleDocTemplate(str(path), pagesize=A4,
                                leftMargin=15 * mm, rightMargin=15 * mm,
                                topMargin=15 * mm, bottomMargin=15 * mm,
                                title=self.title)
        doc.build(self.story, onFirstPage=footer, onLaterPages=footer)
        return path


def _save_chart(fig, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def chart_visits_by_store(store_sum, folder):
    fig, ax = plt.subplots(figsize=(8, 3.6))
    sns.barplot(data=store_sum, x="store_id", y="visits", ax=ax, color="#24364b")
    ax.set_title("Total customer visits by store")
    ax.set_xlabel("Store"); ax.set_ylabel("Visits")
    return _save_chart(fig, folder / "visits.png")


def chart_conversion_by_store(store_sum, folder):
    fig, ax = plt.subplots(figsize=(8, 3.6))
    sns.barplot(data=store_sum, x="store_id", y="conversion_rate", ax=ax, color="#2e7d6f")
    ax.set_title("Customer conversion rate by store (purchases / visits)")
    ax.set_xlabel("Store"); ax.set_ylabel("Conversion")
    ax.yaxis.set_major_formatter(lambda v, p: f"{v:.0%}")
    return _save_chart(fig, folder / "conversion.png")


def chart_theft_by_type(theft, folder):
    fig, ax = plt.subplots(figsize=(6.5, 3.2))
    d = theft.get("by_type", pd.DataFrame())
    if not d.empty:
        sns.barplot(data=d, x="theft_type", y="count", ax=ax, color="#b03a2e")
    ax.set_title("Theft incidents by type")
    return _save_chart(fig, folder / "theft_by_type.png")


def chart_theft_by_hour(theft, folder):
    fig, ax = plt.subplots(figsize=(8, 3.2))
    d = theft.get("by_hour", pd.DataFrame())
    if not d.empty:
        sns.barplot(data=d, x="hour", y="count", ax=ax, color="#b03a2e")
    ax.set_title("Theft incidents by hour of day")
    ax.set_xlabel("Hour"); ax.set_ylabel("Incidents")
    return _save_chart(fig, folder / "theft_by_hour.png")


def chart_cashier_efficiency(cashier_sum, folder):
    fig, ax = plt.subplots(figsize=(8, 3.6))
    top = cashier_sum.head(15)
    sns.barplot(data=top, x="cashier_id", y="efficiency_score", ax=ax, color="#1565c0")
    ax.set_title("Top 15 cashiers by activity efficiency score (proxy)")
    ax.tick_params(axis="x", rotation=45)
    return _save_chart(fig, folder / "cashier_efficiency.png")


def chart_store_trend(g, folder):
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.plot(g["business_date"], g["total_customer_visit"], label="Visits", color="#24364b")
    ax.plot(g["business_date"], g["customer_purchase"], label="Purchases", color="#2e7d6f")
    ax.set_title("Daily visits vs purchases")
    ax.legend()
    ax.tick_params(axis="x", rotation=30)
    return _save_chart(fig, folder / "trend.png")


def chart_cashier_trend(g, folder):
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.plot(g["business_date"], g["paperwork_per_hour"], label="Paperwork / hour", color="#24364b")
    ax.plot(g["business_date"], g["cash_count_per_hour"], label="Cash counts / hour", color="#2e7d6f")
    ax.plot(g["business_date"], g["efficiency_score"], label="Efficiency score", color="#b03a2e")
    ax.set_title("Cashier activity per shift")
    ax.legend()
    ax.tick_params(axis="x", rotation=30)
    return _save_chart(fig, folder / "trend.png")


LIMITATION = ("Data note: source fields contain no revenue, no expected-vs-actual cash amounts "
              "and (unless hourly_customer_flow is populated) no hourly customer timestamps. "
              "Profitability, cash shortage/overage and fraud are therefore reported only as "
              "labelled proxies/anomaly flags. Scores are review indicators, not proof of misconduct.")


# --------------------------------------------------------------------------- #
# Report builders
# --------------------------------------------------------------------------- #
def _kpi_table(rows):
    return [["Metric", "Value"]] + [[str(k), str(v)] for k, v in rows]


def build_company(an, df, incidents, predictions, folder):
    ss, cs = an["store_summary"], an["cashier_summary"]
    theft, cust, wf = an["theft"], an["customer"], an["workforce"]
    b = PdfBuilder("Company Store Analytics Report",
                   "All stores | HQ distribution only")
    total_visits = int(df["total_customer_visit"].sum())
    total_purchases = int(df["customer_purchase"].sum())
    b.h("1. Executive KPIs")
    b.table(_kpi_table([
        ("Period", f"{df['business_date'].min()} to {df['business_date'].max()}"),
        ("Stores", int(ss["store_id"].nunique()) if not ss.empty else 0),
        ("Store-days", len(df)),
        ("Total visits", total_visits),
        ("Total purchases", total_purchases),
        ("Overall conversion", _fmt_pct(total_purchases / total_visits if total_visits else 0)),
        ("Theft incidents recorded", len(incidents)),
        ("Theft days", int(df["theft_flag"].sum())),
        ("Active alerts", len(an["alerts"])),
        ("High-risk stores", ", ".join(theft.get("high_risk_stores") or []) or "none"),
        ("Peak customer weekday", cust.get("peak_weekday", "-")),
        ("Peak customer hour", cust.get("peak_hour") if cust.get("peak_hour") is not None else "see hourly note"),
    ]))
    b.p(LIMITATION)

    b.h("2. Store rankings (performance / conversion / theft)")
    if not ss.empty:
        rank_df = ss.copy()
        rank_df["conversion_pct"] = (rank_df["conversion_rate"] * 100).round(1)
        b.table(_fmt_table(rank_df, ["rank_performance", "store_id", "store_name", "visits",
                                     "purchases", "conversion_pct", "performance_score",
                                     "theft_days", "theft_risk_score", "rank_theft_risk"],
                           ["Rank", "Store", "Name", "Visits", "Purchases", "Conv %",
                            "Perf score", "Theft days", "Risk score", "Theft rank"]))
        b.chart(chart_visits_by_store(ss, folder))
        b.chart(chart_conversion_by_store(ss, folder))
        b.h("Top 10 performing stores")
        b.table(_fmt_table(an["executive"]["top10"], ["store_id", "store_name", "conversion_rate",
                                                      "performance_score", "purchases_per_hour"],
                           ["Store", "Name", "Conversion", "Performance", "Purchases/hr"]))
        b.h("Bottom 10 performing stores")
        b.table(_fmt_table(an["executive"]["bottom10"], ["store_id", "store_name", "conversion_rate",
                                                         "performance_score", "purchases_per_hour"],
                           ["Store", "Name", "Conversion", "Performance", "Purchases/hr"]))

    b.h("3. Theft & security intelligence")
    if not theft.get("by_type", pd.DataFrame()).empty:
        b.table(_fmt_table(theft["by_type"], ["theft_type", "count"], ["Type", "Incidents"]))
        b.chart(chart_theft_by_type(theft, folder))
        b.chart(chart_theft_by_hour(theft, folder))
        b.h("Theft by weekday")
        b.table(_fmt_table(theft["by_weekday"], ["weekday_name", "count"], ["Weekday", "Incidents"]))
        b.h("Theft hotspots (store x hour)")
        hot = theft.get("hotspots", pd.DataFrame())
        b.table(_fmt_table(hot, ["store_id", "hour", "incidents"], ["Store", "Hour", "Incidents"])
                if not hot.empty else [["Store", "Hour", "Incidents"], ["-", "-", "-"]])
        b.p(f"Correlation between daily visits and theft-day flag: "
            f"{theft.get('corr_visits_theftflag', 0):.2f} (|r| near 0 = no linear link in this data).")
        b.p("Theft probability per store/hour/shift is forecast in section 8 from the trained model.")

    b.h("4. Customer behaviour & sales insights")
    if not cust.get("by_weekday", pd.DataFrame()).empty:
        b.table(_fmt_table(cust["by_weekday"], ["weekday_name", "visits", "purchases", "conversion"],
                           ["Weekday", "Avg visits", "Avg purchases", "Avg conversion"]))
    if not cust.get("by_month", pd.DataFrame()).empty:
        b.h("Seasonal trend by month")
        b.table(_fmt_table(cust["by_month"], ["month_name", "visits", "purchases", "conversion"],
                           ["Month", "Avg visits", "Avg purchases", "Avg conversion"]))
    b.bullets([
        f"Conversion vs cashier count correlation: {cust.get('corr_conversion_cashiers', 0):.2f}",
        f"Conversion vs theft-day correlation: {cust.get('corr_conversion_theft', 0):.2f}",
        f"Peak-hour source: {cust.get('peak_hour_source', '-')}",
    ])

    b.h("5. Cashier efficiency comparison (Top 15)")
    if not cs.empty:
        b.chart(chart_cashier_efficiency(cs, folder))
        b.table(_fmt_table(cs.head(15), ["cashier_id", "store_id", "efficiency_score",
                                         "paperwork_per_hour", "cash_per_hour", "shifts"],
                           ["Cashier", "Store", "Efficiency", "Paperwork/hr", "Cash/hr", "Shifts"]))
        imb = cs.groupby("store_id")["store_workload_imbalance_cv"].first().sort_values(ascending=False)
        if not imb.empty:
            b.p(f"Highest workload imbalance (CV of hours/shifts): {imb.index[0]} = {imb.iloc[0]:.2f} "
                f"(0 = perfectly balanced).")

    b.h("6. Cash handling consistency (proxy)")
    ch = an["cash_handling"].get("store", pd.DataFrame())
    if not ch.empty:
        b.table(_fmt_table(ch, ["store_id", "avg_discrepancy", "discrepancy_days",
                                 "paperwork_cash_ratio"],
                           ["Store", "Avg deviation score", "Deviation days (>50)", "Paperwork:cash ratio"]))
    b.p("Deviation = paperwork-to-cash-count ratio vs the store's own median. Actual shortage/overage "
        "requires expected-vs-actual till amounts, which are not in the source fields.")

    b.h("7. Workforce planning & staffing forecast")
    wr = wf.get("rows", pd.DataFrame())
    if not wr.empty:
        b.table(_fmt_table(wr, ["store_id", "avg_cashiers_actual", "recommended_cashiers", "verdict"],
                           ["Store", "Actual cashiers (avg)", "Recommended", "Verdict"]))
    b.bullets([
        f"Median (ideal-typical) shift length: {wf.get('ideal_shift_hours')} hours",
        f"Idle shifts recorded (0 paperwork & 0 cash counts): {wf.get('idle_shifts_total', 0)}",
    ])

    b.h("8. Forecasts for next day (all stores)")
    if predictions is not None and not predictions.empty:
        f = predictions.copy()
        if "pred_theft_probability" in f:
            f["theft_probability_pct"] = (f["pred_theft_probability"] * 100).round(1)
        cols = [c for c in ["store_id", "pred_total_customer_visit", "pred_customer_purchase",
                            "pred_customer_not_purchase", "pred_conversion_rate",
                            "theft_probability_pct", "pred_cashiers_count_in_store"] if c in f.columns]
        b.table(_fmt_table(f, cols, [c.replace("pred_", "").replace("_", " ").title() for c in cols]))
        exp_theft = float(f["pred_theft_probability"].sum()) if "pred_theft_probability" in f else 0
        b.p(f"Expected theft incidents tomorrow (sum of probabilities): {exp_theft:.2f}. "
            f"Expected cash-handling deviation days next 7 days: see section 6 rate x 7 per store in store reports.")
    elif not ss.empty:
        b.p("No trained model predictions available yet. Run: python -m app.train")

    b.h("9. Alerts & automated monitoring")
    if an["alerts"]:
        adf = pd.DataFrame(an["alerts"])
        b.table(_fmt_table(adf, ["store_id", "cashier_id", "alert_type", "severity", "message"],
                           ["Store", "Cashier", "Alert", "Severity", "Message"]))
    else:
        b.p("No active alerts.")

    b.h("10. Company assertions (rule-based)")
    if an["assertions"]:
        for a in an["assertions"]:
            b.bullets([f"[{a['category']}] {a['subject']}: {a['assertion']}"])
    return b.build(folder / "company_report.pdf")


def build_store(store_id, an, df, shifts, incidents, predictions, folder):
    g = df[df["store_id"] == store_id].sort_values("business_date")
    if g.empty:
        return None
    name = g.iloc[-1]["store_name"]
    ss_row = an["store_summary"][an["store_summary"]["store_id"] == store_id] \
        if not an["store_summary"].empty else pd.DataFrame()
    b = PdfBuilder(f"Store Operations Report - {name} ({store_id})",
                   "This report contains ONLY this store's data")
    conv = g["customer_purchase"].sum() / max(1, g["total_customer_visit"].sum())
    b.h("Store KPIs")
    b.table(_kpi_table([
        ("Period", f"{g['business_date'].min()} to {g['business_date'].max()} ({g['business_date'].nunique()} days)"),
        ("Total visits", int(g["total_customer_visit"].sum())),
        ("Total purchases", int(g["customer_purchase"].sum())),
        ("Non-purchases", int(g["customer_not_purchase"].sum())),
        ("Conversion", _fmt_pct(conv)),
        ("Non-purchase rate", _fmt_pct(1 - conv)),
        ("Avg open hours / day", _fmt_num(g["open_hours"].mean(), 1)),
        ("Visits / open hour", _fmt_num(g["visits_per_hour"].mean(), 1)),
        ("Purchases / open hour", _fmt_num(g["purchases_per_hour"].mean(), 1)),
        ("Late-open days (>1h vs reference)", int(g["late_open_flag"].sum())),
        ("Early-close days (>1h vs reference)", int(g["early_close_flag"].sum())),
        ("Theft days / incidents", f"{int(g['theft_flag'].sum())} / "
         f"{len(incidents[incidents['store_id'] == store_id]) if not incidents.empty else 0}"),
        ("Avg performance score", _fmt_num(g["store_performance_score"].mean(), 1)),
        ("Peak customer hour", f"{_fmt_num(g['peak_customer_hour'].iloc[0], 0)}:00 ({g['peak_hour_source'].iloc[0]})"),
    ]))
    b.chart(chart_store_trend(g, folder))

    b.h("Theft summary (this store)")
    inc_s = incidents[incidents["store_id"] == store_id] if not incidents.empty else pd.DataFrame()
    if not inc_s.empty:
        b.table(_fmt_table(inc_s["theft_type"].value_counts().rename_axis("theft_type")
                           .reset_index(name="count"), ["theft_type", "count"], ["Type", "Incidents"]))
        b.table(_fmt_table(inc_s.groupby("hour").size().rename("count").reset_index(),
                           ["hour", "count"], ["Hour", "Incidents"]))
    else:
        b.p("No theft incidents recorded for this store in the period.")

    b.h("Cashiers in this store")
    cs = an["cashier_summary"]
    cs_s = cs[cs["store_id"] == store_id] if not cs.empty else pd.DataFrame()
    if not cs_s.empty:
        b.table(_fmt_table(cs_s, ["cashier_id", "shifts", "total_hours", "efficiency_score",
                                  "paperwork_per_hour", "cash_per_hour", "avg_discrepancy",
                                  "theft_present_count"],
                           ["Cashier", "Shifts", "Hours", "Efficiency", "Paperwork/hr",
                            "Cash/hr", "Deviation", "Theft-present"]))

    b.h("Staffing recommendation")
    wr = an["workforce"].get("rows", pd.DataFrame())
    wr_s = wr[wr["store_id"] == store_id] if not wr.empty else pd.DataFrame()
    if not wr_s.empty:
        b.table(_fmt_table(wr_s, ["avg_cashiers_actual", "expected_visits_next_day",
                                  "recommended_cashiers", "verdict"],
                           ["Actual cashiers (avg)", "Expected visits tomorrow", "Recommended", "Verdict"]))
    else:
        b.p("Staffing recommendation unavailable (insufficient history).")

    b.h("Prediction for next day")
    if predictions is not None and not predictions.empty and "store_id" in predictions.columns:
        pr = predictions[predictions["store_id"] == store_id]
        if not pr.empty:
            r = pr.iloc[0]
            b.bullets([
                f"Expected visits: {_fmt_num(r.get('pred_total_customer_visit', 0), 0)}",
                f"Expected purchases: {_fmt_num(r.get('pred_customer_purchase', 0), 0)}",
                f"Expected non-purchases: {_fmt_num(r.get('pred_customer_not_purchase', 0), 0)}",
                f"Expected conversion: {_fmt_pct(r.get('pred_conversion_rate', 0))}",
                f"Theft probability: {_fmt_pct(r.get('pred_theft_probability', 0))} (advisory risk indicator)",
                f"Recommended cashiers: {_fmt_num(r.get('pred_cashiers_count_in_store', 0), 1)}",
                "Align rostering to the peak hour above; increase presence at theft-hotspot hours if listed in alerts.",
            ])
        else:
            b.p("No model prediction available for this store yet.")
    else:
        b.p("No model prediction available yet. Run: python -m app.train")

    b.h("Alerts (this store)")
    s_alerts = [a for a in an["alerts"] if a.get("store_id") == store_id]
    if s_alerts:
        b.table(_fmt_table(pd.DataFrame(s_alerts), ["cashier_id", "alert_type", "severity", "message"],
                           ["Cashier", "Alert", "Severity", "Message"]))
    else:
        b.p("No active alerts for this store.")

    b.h("Assertions (this store)")
    store_cashiers = set(cs_s["cashier_id"]) if not cs_s.empty else set()
    rel = [a for a in an["assertions"] if a["subject"] == store_id or a["subject"] in store_cashiers]
    if rel:
        for a in rel:
            b.bullets([f"[{a['category']}] {a['subject']}: {a['assertion']}"])
    else:
        b.p("No threshold-based assertions for this store in this period.")
    b.p(LIMITATION)
    return b.build(folder / "store_report.pdf")


def build_cashier(cashier_id, an, shifts, cashier_pred, folder):
    g = shifts[shifts["cashier_id"] == cashier_id].sort_values("business_date")
    if g.empty:
        return None
    cs = an["cashier_summary"]
    row = cs[cs["cashier_id"] == cashier_id] if not cs.empty else pd.DataFrame()
    r = row.iloc[0] if not row.empty else None
    store_id = g.iloc[-1]["store_id"]
    b = PdfBuilder(f"Cashier Activity Report - {cashier_id}",
                   f"Store {store_id} | Individual report (this cashier only)")
    b.h("Cashier KPIs")
    b.table(_kpi_table([
        ("Shifts recorded", len(g)),
        ("Period", f"{g['business_date'].min()} to {g['business_date'].max()}"),
        ("Total working hours", _fmt_num(g["working_hours"].sum(), 1)),
        ("Avg hours / shift", _fmt_num(g["working_hours"].mean(), 1)),
        ("Total paperwork", int(g["paperwork_count"].sum())),
        ("Total cash counts", int(g["counting_cash_count"].sum())),
        ("Paperwork / hour (avg)", _fmt_num(g["paperwork_per_hour"].mean(), 2)),
        ("Cash counts / hour (avg)", _fmt_num(g["cash_count_per_hour"].mean(), 2)),
        ("Efficiency score (avg, company percentile)", _fmt_num(g["efficiency_score"].mean(), 1)),
        ("Company efficiency rank", int(r["rank_efficiency"]) if r is not None else "-"),
        ("Late logins (>30 min)", f"{int(g['late_login_flag'].sum())} of {len(g)} shifts"),
        ("Missing logouts", int(g["not_logged_out"].sum())),
        ("Missing logins", int(g["missing_login"].sum())),
        ("Idle shifts (0 paperwork & 0 cash)", int(g["idle_flag"].sum())),
        ("Avg cash-discrepancy proxy score", _fmt_num(g["cash_discrepancy_score"].mean(), 1)),
        ("High-deviation shifts (>50)", int((g["cash_discrepancy_score"] > 50).sum())),
        ("Present during theft incidents", int(r["theft_present_count"]) if r is not None else 0),
        ("Present during fights", int(r["fight_present_count"]) if r is not None else 0),
    ]))
    b.chart(chart_cashier_trend(g, folder))
    if cashier_pred is not None and not cashier_pred.empty:
        pr = cashier_pred[cashier_pred["cashier_id"] == cashier_id]
        if not pr.empty:
            b.h("Forecast")
            b.p(f"Predicted efficiency score for next shift: "
                f"{_fmt_num(pr.iloc[0]['pred_efficiency_score'], 1)}/100 "
                f"(from this cashier's trailing history; advisory only).")
    b.h("Cashier alerts & assertions")
    rel_a = [a for a in an["alerts"] if a.get("cashier_id") == cashier_id]
    rel_s = [a for a in an["assertions"] if a["subject"] == cashier_id]
    if rel_a:
        b.table(_fmt_table(pd.DataFrame(rel_a), ["alert_type", "severity", "message"],
                           ["Alert", "Severity", "Message"]))
    if rel_s:
        for a in rel_s:
            b.bullets([f"[{a['category']}] {a['assertion']}"])
    if not rel_a and not rel_s:
        b.p("No alerts or threshold assertions for this cashier in this period.")
    b.p("Cash accuracy/fraud cannot be determined from counts alone: audited expected-vs-actual "
        "till totals are required. Deviation scores flag records to audit, nothing more.")
    return b.build(folder / "cashier_report.pdf")


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def generate_all(df=None, shifts=None, incidents=None, hourly=None, predictions=None):
    """Generate company + per-store + per-cashier PDFs. Returns list of Paths."""
    if df is None:
        df, shifts, incidents, hourly = build_features()
    if df.empty:
        print("No operational data found - nothing to report.")
        return []
    if predictions is None:
        predictions = predict_from(df, shifts)
    cashier_pred = predictions.attrs.get("cashier_predictions", pd.DataFrame()) \
        if hasattr(predictions, "attrs") else pd.DataFrame()
    an = az.compute_all(df, shifts, incidents, hourly, predictions)

    made = []
    company_dir = REPORTS / "company"
    made.append(build_company(an, df, incidents, predictions, company_dir))
    for sid in sorted(df["store_id"].unique()):
        p = build_store(str(sid), an, df, shifts, incidents, predictions, REPORTS / "stores" / str(sid))
        if p:
            made.append(p)
    if shifts is not None and not shifts.empty:
        for cid in sorted(shifts["cashier_id"].astype(str).unique()):
            p = build_cashier(cid, an, shifts, cashier_pred, REPORTS / "cashiers" / cid)
            if p:
                made.append(p)
    try:
        save_alerts(an["alerts"])
    except Exception as exc:
        print(f"Warning: could not persist alerts ({exc})")
    return [p for p in made if p]
