"""Analytical computations behind every report section (prompt sections 1-10).

compute_all(df, shifts, incidents, hourly, predictions) returns a dict of
DataFrames / lists consumed by app/reports.py, app/api.py and app/scheduler.py.

Honesty notes (also printed in reports): the source fields contain no revenue,
no expected-vs-actual cash amounts and no per-hour customer timestamps unless
hourly_customer_flow is populated. "Profitability", "cash shortage/overage"
and "fraud" are therefore reported as labelled proxies / anomaly flags, never
as proven facts. Theft scores are review indicators, not evidence against any
individual.
"""
import numpy as np
import pandas as pd

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _pct(rank_series):
    return rank_series.rank(pct=True)


# --------------------------------------------------------------------------- #
# 1. Store operations / ranking
# --------------------------------------------------------------------------- #
def store_summary(df, incidents):
    if df.empty:
        return pd.DataFrame()
    inc_by_store = (
        incidents.groupby("store_id").size().rename("theft_incidents")
        if not incidents.empty else pd.Series(dtype=float)
    )
    agg = df.groupby(["store_id", "store_name"], as_index=False).agg(
        days=("business_date", "nunique"),
        visits=("total_customer_visit", "sum"),
        purchases=("customer_purchase", "sum"),
        non_purchases=("customer_not_purchase", "sum"),
        avg_open_hours=("open_hours", "mean"),
        theft_days=("theft_flag", "sum"),
        avg_conversion=("conversion_rate", "mean"),
        avg_visits_per_hour=("visits_per_hour", "mean"),
        purchases_per_hour=("purchases_per_hour", "mean"),
        performance_score=("store_performance_score", "mean"),
        theft_risk_score=("theft_risk_score", "mean"),
        avg_cash_discrepancy=("cash_discrepancy_score", "mean"),
        late_open_days=("late_open_flag", "sum"),
        early_close_days=("early_close_flag", "sum"),
        avg_cashiers=("cashiers_count_in_store", "mean"),
        peak_customer_hour=("peak_customer_hour", "median"),
    )
    agg["conversion_rate"] = agg["purchases"] / agg["visits"].replace(0, np.nan)
    agg["non_purchase_rate"] = agg["non_purchases"] / agg["visits"].replace(0, np.nan)
    agg["visits_per_day"] = agg["visits"] / agg["days"]
    agg["purchases_per_day"] = agg["purchases"] / agg["days"]
    agg["theft_incidents"] = agg["store_id"].map(inc_by_store).fillna(0)
    agg["theft_days_rate"] = agg["theft_days"] / agg["days"]
    agg["late_open_rate"] = agg["late_open_days"] / agg["days"]
    agg["early_close_rate"] = agg["early_close_days"] / agg["days"]

    # Flags (company-relative)
    agg["visits_per_day_med"] = agg["visits_per_day"].median()
    agg["conv_p25"] = agg["conversion_rate"].quantile(0.25) if len(agg) > 1 else agg["conversion_rate"].iloc[0]
    agg["flag_high_visits_low_purchases"] = (
        (agg["visits_per_day"] >= agg["visits_per_day_med"])
        & (agg["conversion_rate"] <= agg["conv_p25"])
        & (agg["visits"] > 0)
    )
    agg["flag_long_hours_low_output"] = (
        (agg["avg_open_hours"] >= agg["avg_open_hours"].quantile(0.75))
        & (agg["purchases_per_hour"] <= agg["purchases_per_hour"].quantile(0.25))
    ) if len(agg) > 1 else False
    agg["flag_late_opening_pattern"] = agg["late_open_rate"] >= 0.3
    agg["flag_early_closing_pattern"] = agg["early_close_rate"] >= 0.3

    # Rankings (1 = best / highest as labelled)
    agg["rank_performance"] = agg["performance_score"].rank(ascending=False, method="min").astype(int)
    agg["rank_conversion"] = agg["conversion_rate"].rank(ascending=False, method="min").astype(int)
    agg["rank_theft_risk"] = agg["theft_risk_score"].rank(ascending=False, method="min").astype(int)
    agg["rank_efficiency"] = (agg["purchases_per_hour"] / agg["avg_cashiers"].replace(0, np.nan)).rank(
        ascending=False, method="min").fillna(0).astype(int)
    return agg.sort_values("rank_performance").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# 2. Cashier performance
# --------------------------------------------------------------------------- #
def cashier_summary(shifts, incidents, df):
    if shifts.empty:
        return pd.DataFrame()
    s = shifts.copy()
    # cashiers present during theft incidents (from incident cashiers_present)
    present_counts, present_fights = {}, {}
    if not incidents.empty and "cashiers_present" in incidents.columns:
        pool = incidents[incidents["cashiers_present"].astype(str) != ""]
        for ids_str, ttype in zip(pool["cashiers_present"], pool["theft_type"]):
            for cid in str(ids_str).split(","):
                if cid:
                    present_counts[cid] = present_counts.get(cid, 0) + 1
                    if ttype == "fight":
                        present_fights[cid] = present_fights.get(cid, 0) + 1

    agg = s.groupby(["cashier_id", "store_id"], as_index=False).agg(
        shifts=("business_date", "nunique"),
        total_hours=("working_hours", "sum"),
        avg_hours_per_shift=("working_hours", "mean"),
        paperwork_total=("paperwork_count", "sum"),
        cash_count_total=("counting_cash_count", "sum"),
        paperwork_per_hour=("paperwork_per_hour", "mean"),
        cash_per_hour=("cash_count_per_hour", "mean"),
        efficiency_score=("efficiency_score", "mean"),
        late_logins=("late_login_flag", "sum"),
        missing_logouts=("not_logged_out", "sum"),
        missing_logins=("missing_login", "sum"),
        idle_shifts=("idle_flag", "sum"),
        discrepancy_shifts=("cash_discrepancy_score", lambda x: int((x > 50).sum())),
        avg_discrepancy=("cash_discrepancy_score", "mean"),
        median_ratio=("paperwork_cash_ratio", "median"),
    )
    agg["late_login_rate"] = agg["late_logins"] / agg["shifts"]
    agg["not_logged_out_rate"] = agg["missing_logouts"] / agg["shifts"]
    agg["idle_rate"] = agg["idle_shifts"] / agg["shifts"]
    agg["theft_present_count"] = agg["cashier_id"].map(present_counts).fillna(0).astype(int)
    agg["fight_present_count"] = agg["cashier_id"].map(present_fights).fillna(0).astype(int)
    store_med_present = agg.groupby("store_id")["theft_present_count"].transform("median")
    agg["repeated_theft_presence"] = agg["theft_present_count"] >= np.maximum(8, 1.5 * store_med_present)

    # Abnormal paperwork patterns: within-store z-score on paperwork/hour > 2.5
    store_stats = s.groupby("store_id")["paperwork_per_hour"].agg(["mean", "std"])
    def _z(row):
        st = store_stats.loc[row["store_id"]]
        if pd.isna(st["std"]) or st["std"] == 0:
            return 0.0
        return (row["paperwork_per_hour"] - st["mean"]) / st["std"]
    agg["paperwork_zscore"] = agg.apply(_z, axis=1)
    agg["abnormal_paperwork"] = agg["paperwork_zscore"].abs() > 2.5

    # Workload imbalance per store: coefficient of variation of shift counts/hours
    wl = s.groupby(["store_id", "cashier_id"]).agg(
        sh=("business_date", "nunique"), hrs=("working_hours", "sum")).reset_index()
    imbalance = {}
    for sid, grp in wl.groupby("store_id"):
        cv_h = grp["hrs"].std() / grp["hrs"].mean() if grp["hrs"].mean() else 0
        cv_s = grp["sh"].std() / grp["sh"].mean() if grp["sh"].mean() else 0
        imbalance[sid] = float(np.nan_to_num(max(cv_h or 0, cv_s or 0)))
    agg["store_workload_imbalance_cv"] = agg["store_id"].map(imbalance).fillna(0)

    agg["rank_efficiency"] = agg["efficiency_score"].rank(ascending=False, method="min").astype(int)
    return agg.sort_values("rank_efficiency").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# 3. Theft & security intelligence
# --------------------------------------------------------------------------- #
def theft_intelligence(df, incidents, store_sum, cashier_sum):
    out = {}
    if incidents.empty:
        for k in ("by_store", "by_type", "by_hour", "by_weekday", "by_month", "hotspots"):
            out[k] = pd.DataFrame()
        out["corr_visits_theftflag"] = 0.0
        out["high_risk_stores"] = []
        return out
    inc = incidents.copy()
    out["by_store"] = inc.groupby(["store_id", "theft_type"]).size().unstack(fill_value=0).reset_index()
    out["by_type"] = inc["theft_type"].value_counts().rename_axis("theft_type").reset_index(name="count")
    out["by_hour"] = inc.groupby("hour").size().rename_axis("hour").reset_index(name="count")
    bw = inc.groupby("weekday").size().rename_axis("weekday").reset_index(name="count")
    bw["weekday_name"] = bw["weekday"].map(lambda d: WEEKDAYS[d] if 0 <= d <= 6 else str(d))
    out["by_weekday"] = bw.sort_values("weekday")
    bm = inc.groupby("month").size().rename_axis("month").reset_index(name="count")
    bm["month_name"] = bm["month"].map(lambda m: MONTHS[m - 1] if 1 <= m <= 12 else str(m))
    out["by_month"] = bm.sort_values("month")

    # Hotspots: store x hour cells with >=2 incidents (or the single worst cell)
    hot = inc.groupby(["store_id", "hour"]).size().rename("incidents").reset_index()
    hot = hot.sort_values("incidents", ascending=False)
    out["hotspots"] = hot[(hot["incidents"] >= 2)] if (hot["incidents"] >= 2).any() else hot.head(5)

    # Correlation theft-day vs customer volume (daily grain)
    out["corr_visits_theftflag"] = (
        float(df[["total_customer_visit", "theft_flag"]].corr().iloc[0, 1])
        if len(df) > 2 and df["theft_flag"].nunique() > 1 else 0.0
    )
    # High-risk stores: theft-day rate above company mean + 1 sd, or top quartile risk
    high = []
    if not store_sum.empty:
        thr = store_sum["theft_days_rate"].mean() + store_sum["theft_days_rate"].std()
        risk_q = store_sum["theft_risk_score"].quantile(0.75)
        high = store_sum[
            (store_sum["theft_days_rate"] > thr) | (store_sum["theft_risk_score"] >= risk_q)
        ]["store_id"].tolist()
    out["high_risk_stores"] = high
    return out


# --------------------------------------------------------------------------- #
# 4. Customer behaviour
# --------------------------------------------------------------------------- #
def customer_insights(df, hourly):
    out = {}
    if df.empty:
        return out
    by_dow = df.groupby("weekday").agg(
        visits=("total_customer_visit", "mean"), purchases=("customer_purchase", "mean"),
        conversion=("conversion_rate", "mean")).reset_index()
    by_dow["weekday_name"] = by_dow["weekday"].map(lambda d: WEEKDAYS[int(d)] if 0 <= int(d) <= 6 else str(d))
    out["by_weekday"] = by_dow.sort_values("weekday")
    by_month = df.groupby("month").agg(
        visits=("total_customer_visit", "mean"), purchases=("customer_purchase", "mean"),
        conversion=("conversion_rate", "mean")).reset_index()
    by_month["month_name"] = by_month["month"].map(lambda m: MONTHS[int(m) - 1] if 1 <= int(m) <= 12 else str(m))
    out["by_month"] = by_month.sort_values("month")
    out["peak_weekday"] = by_dow.loc[by_dow["visits"].idxmax(), "weekday_name"] if not by_dow.empty else "-"
    out["corr_conversion_cashiers"] = (
        float(df[["conversion_rate", "cashiers_count_in_store"]].corr().iloc[0, 1])
        if len(df) > 2 and df["cashiers_count_in_store"].nunique() > 1 else 0.0
    )
    out["corr_conversion_theft"] = (
        float(df[["conversion_rate", "theft_flag"]].corr().iloc[0, 1])
        if len(df) > 2 and df["theft_flag"].nunique() > 1 else 0.0
    )
    out["conversion_by_cashiers"] = (
        df.groupby("cashiers_count_in_store")["conversion_rate"].mean()
        .rename_axis("cashiers_count").reset_index(name="conversion_rate")
    )
    if not hourly.empty:
        ph = hourly.groupby("hour").agg(
            visits=("customer_visits", "mean"),
            purchases=("customer_purchases", "mean")).reset_index()
        ph["conversion"] = ph["purchases"] / ph["visits"].replace(0, np.nan)
        out["by_hour"] = ph.sort_values("hour")
        out["peak_hour"] = int(ph.loc[ph["visits"].idxmax(), "hour"]) if not ph.empty else None
        out["peak_hour_source"] = "hourly_customer_flow"
    else:
        # Daily-grain proxy: busiest open hour cannot be observed; report visits/open-hour.
        out["by_hour"] = pd.DataFrame(columns=["hour", "visits", "purchases", "conversion"])
        out["peak_hour"] = None
        out["peak_hour_source"] = "not_available_in_source_fields (daily grain)"
    return out


# --------------------------------------------------------------------------- #
# 5. Financial & cash handling (proxy-based; see module docstring)
# --------------------------------------------------------------------------- #
def cash_handling(df, cashier_sum):
    out = {}
    if df.empty:
        out["store"] = pd.DataFrame()
        return out
    s = df.groupby(["store_id", "store_name"], as_index=False).agg(
        avg_discrepancy=("cash_discrepancy_score", "mean"),
        discrepancy_days=("cash_discrepancy_score", lambda x: int((x > 50).sum())),
        total_paperwork=("paperwork_count", "sum"),
        total_cash_counts=("counting_cash_count", "sum"),
    )
    s["paperwork_cash_ratio"] = s["total_paperwork"] / s["total_cash_counts"].replace(0, np.nan)
    s = s.sort_values("avg_discrepancy", ascending=False)
    out["store"] = s
    out["cashier"] = (
        cashier_sum.sort_values("avg_discrepancy", ascending=False)
        if not cashier_sum.empty else pd.DataFrame()
    )
    # Repeated-discrepancy cashiers: >=3 high-deviation shifts
    if not cashier_sum.empty:
        mask = ((cashier_sum["discrepancy_shifts"] >= 5)
                & (cashier_sum["discrepancy_shifts"] / cashier_sum["shifts"].replace(0, np.nan) >= 0.2)
                & (cashier_sum["avg_discrepancy"] > 40))
        out["repeated_discrepancy_cashiers"] = cashier_sum[mask]["cashier_id"].tolist()
    else:
        out["repeated_discrepancy_cashiers"] = []
    return out


# --------------------------------------------------------------------------- #
# 6. Workforce planning
# --------------------------------------------------------------------------- #
def workforce(df, store_sum, predictions):
    out = {"rows": pd.DataFrame(), "ideal_shift_hours": None, "idle_shifts_total": 0}
    if df.empty or store_sum.empty:
        return out
    pred_visits = {}
    if predictions is not None and not predictions.empty and "pred_total_customer_visit" in predictions.columns:
        pred_visits = predictions.set_index("store_id")["pred_total_customer_visit"].to_dict()
    rows = []
    for r in store_sum.itertuples():
        sdf = df[df["store_id"] == r.store_id]
        valid = sdf[sdf["cashiers_count_in_store"] > 0]
        visits_per_cashier = (
            (valid["total_customer_visit"] / valid["cashiers_count_in_store"]).median()
            if not valid.empty else np.nan
        )
        expected_visits = pred_visits.get(r.store_id, r.visits_per_day)
        recommended = (
            expected_visits / visits_per_cashier if visits_per_cashier and visits_per_cashier > 0 else r.avg_cashiers
        )
        rows.append({
            "store_id": r.store_id, "store_name": r.store_name,
            "avg_cashiers_actual": round(float(r.avg_cashiers), 2),
            "median_visits_per_cashier": round(float(visits_per_cashier), 2) if pd.notna(visits_per_cashier) else None,
            "expected_visits_next_day": round(float(expected_visits), 1),
            "recommended_cashiers": round(float(recommended), 2),
            "gap": round(float(recommended - r.avg_cashiers), 2),
            "verdict": (
                "needs_more_staff" if recommended - r.avg_cashiers >= 0.75
                else "excess_staff" if r.avg_cashiers - recommended >= 1.0
                else "aligned"
            ),
            "peak_customer_hour": r.peak_customer_hour,
        })
    out["rows"] = pd.DataFrame(rows)
    return out


# --------------------------------------------------------------------------- #
# 7-9. Executive summary, alerts, assertions
# --------------------------------------------------------------------------- #
def build_alerts(df, shifts, incidents, store_sum, cashier_sum, theft):
    alerts = []
    if df.empty:
        return alerts
    ref_time = None
    if not incidents.empty:
        ref_time = incidents["incident_datetime"].max()
    latest_date = df["business_date"].max()

    def add(store_id, cashier_id, atype, severity, message):
        alerts.append({"store_id": store_id, "cashier_id": cashier_id,
                       "alert_type": atype, "severity": severity, "message": message})

    # Theft detected (relative to latest data timestamp; daily data => same-day flag)
    if not incidents.empty and ref_time is not None:
        from datetime import timedelta
        recent_1h = incidents[incidents["incident_datetime"] > ref_time - timedelta(hours=1)]
        recent_24h = incidents[incidents["incident_datetime"] > ref_time - timedelta(hours=24)]
        for sid, cnt in recent_1h.groupby("store_id").size().items():
            add(sid, None, "theft_detected_last_hour", "high",
                f"{int(cnt)} theft incident(s) in the final recorded hour for store {sid} "
                f"(reference time {ref_time}). Review CCTV/logs.")
        seen = set(recent_1h["store_id"])
        for sid, cnt in recent_24h.groupby("store_id").size().items():
            if sid not in seen:
                add(sid, None, "theft_detected_last_24h", "high",
                    f"{int(cnt)} theft incident(s) in the last recorded 24h for store {sid}.")
    elif not df[df["business_date"] == latest_date].empty:
        for r in df[df["business_date"] == latest_date].itertuples():
            if r.theft_flag == 1:
                add(r.store_id, None, "theft_detected_latest_day", "high",
                    f"Store {r.store_id} recorded theft type '{r.theft_type}' on {latest_date}.")

    # Store opened late / closed early on latest day + patterns
    if not store_sum.empty:
        for r in store_sum.itertuples():
            if r.flag_late_opening_pattern:
                add(r.store_id, None, "store_opened_late_pattern", "medium",
                    f"Store {r.store_id} opened >1h after its reference time on "
                    f"{r.late_open_days}/{r.days} days ({r.late_open_rate:.0%}).")
            if r.flag_early_closing_pattern:
                add(r.store_id, None, "store_closed_early_pattern", "medium",
                    f"Store {r.store_id} closed >1h early on {r.early_close_days}/{r.days} days "
                    f"({r.early_close_rate:.0%}).")
            if r.flag_high_visits_low_purchases:
                add(r.store_id, None, "conversion_drop_risk", "medium",
                    f"Store {r.store_id}: high visits but conversion in the company's bottom quartile.")
    # Conversion drop: last 7 recorded days vs prior 7, per store
    for sid, g in df.sort_values("business_date").groupby("store_id"):
        if len(g) >= 14:
            last7 = g.tail(7)["conversion_rate"].mean()
            prev7 = g.iloc[-14:-7]["conversion_rate"].mean()
            if prev7 > 0 and last7 < prev7 * 0.8:
                add(sid, None, "customer_conversion_drop", "medium",
                    f"Store {sid}: conversion fell from {prev7:.1%} to {last7:.1%} "
                    f"(last 7 vs prior 7 recorded days).")

    # Cashier alerts
    if not cashier_sum.empty:
        for r in cashier_sum.itertuples():
            if r.missing_logouts > 0 and r.not_logged_out_rate >= 0.2:
                add(r.store_id, r.cashier_id, "cashier_not_logged_out", "medium",
                    f"Cashier {r.cashier_id} has missing logout on {r.missing_logouts}/{r.shifts} shifts.")
            if r.paperwork_total == 0 and r.shifts > 0:
                add(r.store_id, r.cashier_id, "paperwork_not_completed", "high",
                    f"Cashier {r.cashier_id} recorded zero paperwork across {r.shifts} shifts.")
            if r.avg_discrepancy > 50:
                add(r.store_id, r.cashier_id, "cash_counting_mismatch", "high",
                    f"Cashier {r.cashier_id} shows repeated paperwork/cash-count deviation "
                    f"(avg proxy score {r.avg_discrepancy:.0f}/100). Audit recommended; not proof of misconduct.")
            if r.repeated_theft_presence:
                add(r.store_id, r.cashier_id, "high_risk_cashier_shift_pattern", "high",
                    f"Cashier {r.cashier_id} was on duty during {r.theft_present_count} recorded "
                    f"theft incidents. Review rostering/CCTV context before any conclusion.")
            if r.idle_rate >= 0.5 and r.shifts >= 5:
                add(r.store_id, r.cashier_id, "idle_cashier_shifts", "low",
                    f"Cashier {r.cashier_id}: {r.idle_shifts}/{r.shifts} shifts with zero paperwork and zero cash counts.")
    # Paperwork not completed (store-day)
    zero_pw = df[(df["business_date"] == latest_date) & (df["paperwork_count"] == 0) & (df["cashiers_count_in_store"] > 0)]
    for r in zero_pw.itertuples():
        add(r.store_id, None, "paperwork_not_completed", "medium",
            f"Store {r.store_id} recorded 0 paperwork on {latest_date} despite {int(r.cashiers_count_in_store)} cashier(s).")
    # High-risk store-hours
    if theft.get("hotspots") is not None and not theft["hotspots"].empty:
        for r in theft["hotspots"].head(10).itertuples():
            add(r.store_id, None, "high_risk_store_hour", "medium",
                f"Store {r.store_id} hour {int(r.hour)}:00 has {int(r.incidents)} recorded incidents (hotspot).")
    return alerts


def build_assertions(store_sum, cashier_sum, workforce_rows, theft):
    """Rule-based company assertions. Proxy labels are explicit where the
    source fields cannot prove the underlying outcome (e.g. profit)."""
    assertions = []  # dicts: subject, category, assertion

    def add(subject, category, text):
        assertions.append({"subject": subject, "category": category, "assertion": text})

    if not store_sum.empty:
        top = store_sum.iloc[0]
        add(top.store_id, "profitable_proxy",
            f"Strongest purchase performance: {top.purchases_per_day:.0f} purchases/day at "
            f"{top.conversion_rate:.1%} conversion. (PROXY: revenue/cost data not supplied, "
            f"so profit itself cannot be asserted.)")
        for r in store_sum.itertuples():
            if r.flag_high_visits_low_purchases:
                add(r.store_id, "customer_satisfaction_risk_proxy",
                    f"High visits but bottom-quartile conversion: most visitors do not purchase. "
                    f"Investigate service, stock, pricing or queueing before concluding satisfaction.")
            if r.store_id in (theft.get("high_risk_stores") or []):
                add(r.store_id, "risky_store",
                    f"High-risk store: theft-day rate {r.theft_days_rate:.1%}, risk score "
                    f"{r.theft_risk_score:.0f}/100. Prioritise security review.")
            if r.late_open_rate >= 0.3 or r.early_close_rate >= 0.3:
                add(r.store_id, "operational_inefficiency",
                    f"Punctuality pattern: late-open {r.late_open_rate:.0%} of days, "
                    f"early-close {r.early_close_rate:.0%} of days vs reference hours.")
            if r.avg_cash_discrepancy > 40:
                add(r.store_id, "cash_handling_issues_proxy",
                    f"Elevated paperwork/cash-count deviation (avg {r.avg_cash_discrepancy:.0f}/100). "
                    f"Audit till records; true shortage/overage needs expected-vs-actual cash data.")
    if workforce_rows is not None and not workforce_rows.empty:
        for r in workforce_rows.itertuples():
            if r.verdict == "needs_more_staff":
                add(r.store_id, "needs_more_staff",
                    f"Forecast {r.expected_visits_next_day:.0f} visits vs {r.avg_cashiers_actual} "
                    f"cashiers (median {r.median_visits_per_cashier} visits/cashier): recommend "
                    f"~{r.recommended_cashiers} cashier(s).")
            elif r.verdict == "excess_staff":
                add(r.store_id, "excess_staff",
                    f"Forecast load supports ~{r.recommended_cashiers} cashier(s) vs "
                    f"{r.avg_cashiers_actual} typically rostered; consider redeployment.")
    if theft.get("hotspots") is not None and not theft["hotspots"].empty:
        for r in theft["hotspots"].head(5).itertuples():
            add(r.store_id, "theft_pattern",
                f"Theft hotspot at hour {int(r.hour)}:00 with {int(r.incidents)} incident(s). "
                f"Consider targeted checks/security presence at that hour.")
    if not cashier_sum.empty:
        eff_q75 = cashier_sum["efficiency_score"].quantile(0.75)
        eff_q25 = cashier_sum["efficiency_score"].quantile(0.25)
        for r in cashier_sum.itertuples():
            if r.efficiency_score >= eff_q75 and r.avg_discrepancy <= 50 and not r.repeated_theft_presence:
                add(r.cashier_id, "efficient_cashier",
                    f"Top-quartile activity efficiency ({r.efficiency_score:.0f}/100; "
                    f"{r.paperwork_per_hour:.1f} paperwork/hr, {r.cash_per_hour:.1f} cash-counts/hr) "
                    f"with no repeated discrepancy flags.")
            if r.efficiency_score <= eff_q25 and r.shifts >= 5:
                add(r.cashier_id, "cashier_needs_coaching",
                    f"Bottom-quartile activity efficiency ({r.efficiency_score:.0f}/100 over "
                    f"{r.shifts} shifts). Recommend coaching/workload review (proxy metric).")
            if (r.discrepancy_shifts >= 5 and r.shifts and
                    r.discrepancy_shifts / r.shifts >= 0.2 and r.avg_discrepancy > 40):
                add(r.cashier_id, "cashier_needs_audit_review",
                    f"{r.discrepancy_shifts} shifts with high paperwork/cash-count deviation. "
                    f"Recommend audit review of till records. This is an anomaly flag, not proof of fraud.")
            if r.repeated_theft_presence:
                add(r.cashier_id, "theft_correlation_review",
                    f"Present during {r.theft_present_count} theft incident(s) "
                    f"({r.fight_present_count} fights). Review context (rostering, CCTV) before any conclusion.")
            if r.abnormal_paperwork:
                add(r.cashier_id, "paperwork_pattern_anomaly",
                    f"Paperwork/hour z-score {r.paperwork_zscore:.1f} within store (unusual pattern). Verify recording practice.")
    # Paperwork-issue stores: many zero-paperwork days
    return assertions


def compute_all(df, shifts, incidents, hourly, predictions=None):
    """Master aggregator used by reports/API/scheduler."""
    store_sum = store_summary(df, incidents)
    cashier_sum = cashier_summary(shifts, incidents, df)
    theft = theft_intelligence(df, incidents, store_sum, cashier_sum)
    customer = customer_insights(df, hourly)
    cash = cash_handling(df, cashier_sum)
    wf = workforce(df, store_sum, predictions)
    if not shifts.empty and "working_hours" in shifts.columns:
        wf["ideal_shift_hours"] = round(float(shifts["working_hours"].median()), 2) \
            if shifts["working_hours"].notna().any() else None
        wf["idle_shifts_total"] = int(shifts.get("idle_flag", pd.Series(dtype=float)).sum()) \
            if "idle_flag" in shifts.columns else 0
    alerts = build_alerts(df, shifts, incidents, store_sum, cashier_sum, theft)
    assertions = build_assertions(store_sum, cashier_sum, wf["rows"], theft)
    executive = {
        "top10": store_sum.head(10),
        "bottom10": store_sum.tail(10).sort_values("rank_performance", ascending=False),
        "theft_hotspots": theft["hotspots"],
        "high_risk_stores": theft["high_risk_stores"],
        "cashier_top10": cashier_sum.head(10) if not cashier_sum.empty else pd.DataFrame(),
    }
    # Forecasts (from model predictions when available)
    forecasts = pd.DataFrame()
    if predictions is not None and not predictions.empty:
        forecasts = predictions.copy()
    return {
        "store_summary": store_sum,
        "cashier_summary": cashier_sum,
        "theft": theft,
        "customer": customer,
        "cash_handling": cash,
        "workforce": wf,
        "alerts": alerts,
        "assertions": assertions,
        "executive": executive,
        "forecasts": forecasts,
    }
