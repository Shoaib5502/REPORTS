"""ETL + cleaning + feature engineering.

Loads every source table, cleans it (dedupe, timestamp parsing, store-name
normalisation, missing-value handling, visit-count reconciliation), builds
the unified store-day analytical dataset plus enriched cashier-shift and
theft-incident frames, and derives all features used by training, reports
and alerts:

Store-day features
  open_hours, open_hour, close_hour, weekday, month, dayofyear, is_weekend
  conversion_rate, non_purchase_rate, visits_per_hour, purchases_per_hour
  paperwork_per_cashier, cash_count_per_cashier, visits_per_cashier
  paperwork_per_hour, cash_count_per_hour            (store level)
  paperwork_cash_ratio, cash_discrepancy_score       (0-100 deviation proxy)
  theft_flag, theft_frequency_7d/30d, theft_risk_score (0-100 heuristic)
  store_performance_score (0-100 composite, transparent formula)
  lag/rolling features (visits_lag1, purchases_roll7, ...) for forecasting
  peak_customer_hour (from hourly flow if present, else incident-hour mode,
                      else a flagged proxy; see peak_hour_source)

Cashier-shift features
  working_hours, paperwork_per_hour, cash_count_per_hour
  efficiency_score (0-100 percentile composite within the company)
  login_delay_minutes, early_logout_minutes, late_login_flag, not_logged_out
  idle_flag, paperwork_cash_ratio, cost... cash_discrepancy_score
  historical per-cashier lagged means (for performance forecasting)

Incident features
  hour, weekday, month + cashiers_present (shifts on duty at that store/day)
"""
import re

import numpy as np
import pandas as pd

from app.db import read_sql, table_exists

THEFT_TYPES = {"customer", "cashier", "crime", "fight", "None"}
COUNT_COLS_OPS = ["customer_purchase", "customer_not_purchase", "total_customer_visit"]
COUNT_COLS_SUMMARY = ["cashiers_count_in_store", "paperwork_count", "counting_cash_count"]
COUNT_COLS_SHIFT = ["paperwork_count", "counting_cash_count"]


# --------------------------------------------------------------------------- #
# Cleaning helpers
# --------------------------------------------------------------------------- #
def normalize_store_name(s: pd.Series) -> pd.Series:
    """Strip, collapse whitespace, unify casing (only when all-upper/all-lower)."""
    s = s.astype("string").fillna("Unknown")
    s = s.str.strip().str.replace(r"\s+", " ", regex=True)

    def fix(x):
        x = str(x)
        return x.title() if (x.isupper() or x.islower()) else x

    return s.map(fix)


def normalize_theft_type(s: pd.Series) -> pd.Series:
    s = s.astype("string").fillna("None").str.strip()
    mapped = s.str.lower().map(lambda x: "None" if x in ("none", "", "nan", "<na>") else x)
    return mapped.map(lambda x: x if x in THEFT_TYPES else "None")


def to_counts(df: pd.DataFrame, cols) -> pd.DataFrame:
    for c in cols:
        if c not in df.columns:
            df[c] = 0
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).clip(lower=0)
        df[c] = df[c].round().astype(float)
    return df


def safe_div(num, den):
    return num / den.replace(0, np.nan)


# --------------------------------------------------------------------------- #
# Loaders
# --------------------------------------------------------------------------- #
def load_raw():
    """Load all source tables (hourly flow only if the table exists)."""
    ops = read_sql("SELECT * FROM store_daily_operations")
    summary = read_sql("SELECT * FROM store_cashier_summary")
    shifts = read_sql("SELECT * FROM cashier_shifts")
    incidents = read_sql("SELECT * FROM theft_incidents")
    stores = read_sql("SELECT * FROM stores")
    hourly = (
        read_sql("SELECT * FROM hourly_customer_flow")
        if table_exists("hourly_customer_flow") else pd.DataFrame()
    )
    return ops, summary, shifts, incidents, stores, hourly


# --------------------------------------------------------------------------- #
# Feature builders
# --------------------------------------------------------------------------- #
def build_features():
    """Returns (store_day_df, cashier_shifts_df, incidents_df, hourly_df)."""
    ops, summary, shifts, incidents, stores, hourly = load_raw()
    if ops.empty:
        return pd.DataFrame(), pd.DataFrame(), incidents, hourly

    # ---- clean store master -------------------------------------------------
    if not stores.empty:
        stores = stores.drop_duplicates("store_id")
        stores["store_name"] = normalize_store_name(stores["store_name"])
    name_map = (
        stores.set_index("store_id")["store_name"].to_dict() if not stores.empty else {}
    )
    expected_open = (
        stores.set_index("store_id")["expected_open_time"].to_dict()
        if not stores.empty and "expected_open_time" in stores.columns else {}
    )
    expected_close = (
        stores.set_index("store_id")["expected_close_time"].to_dict()
        if not stores.empty and "expected_close_time" in stores.columns else {}
    )

    # ---- clean operations ---------------------------------------------------
    ops = ops.drop_duplicates(["store_id", "business_date"])
    ops["business_date"] = pd.to_datetime(ops["business_date"]).dt.date
    ops = to_counts(ops, COUNT_COLS_OPS)
    ops["delivery_received"] = ops.get("delivery_received", False).fillna(False).astype(bool)
    ops["theft_type"] = normalize_theft_type(ops["theft_type"])
    for c in ("store_open_datetime", "store_close_datetime"):
        ops[c] = pd.to_datetime(ops[c], utc=True, errors="coerce")
    # Reconcile: total visits must cover purchases + non-purchases.
    ops["visits_was_missing"] = ops["total_customer_visit"].isna()
    reconciled = ops["customer_purchase"] + ops["customer_not_purchase"]
    ops["total_customer_visit"] = np.where(
        ops["total_customer_visit"] < reconciled,
        reconciled, ops["total_customer_visit"],
    )
    ops["store_name"] = ops["store_id"].map(name_map).fillna(ops["store_id"].astype(str))
    ops["store_name"] = normalize_store_name(ops["store_name"])
    store_codes = {sid: i for i, sid in enumerate(sorted(ops["store_id"].astype(str).unique()))}
    ops["store_code"] = ops["store_id"].astype(str).map(store_codes).fillna(0)
    ops["expected_open_time"] = ops["store_id"].map(expected_open)
    ops["expected_close_time"] = ops["store_id"].map(expected_close)

    # ---- clean summary + merge into unified store-day dataset ---------------
    if not summary.empty:
        summary = summary.drop_duplicates(["store_id", "business_date"])
        summary["business_date"] = pd.to_datetime(summary["business_date"]).dt.date
        summary = to_counts(summary, COUNT_COLS_SUMMARY)
        summary = summary[["store_id", "business_date"] + COUNT_COLS_SUMMARY]
    else:
        summary = pd.DataFrame(columns=["store_id", "business_date"] + COUNT_COLS_SUMMARY)
    df = ops.merge(summary, on=["store_id", "business_date"], how="left", suffixes=("", "_sum"))
    df[COUNT_COLS_SUMMARY] = df[COUNT_COLS_SUMMARY].fillna(0)

    # ---- store open/close features ------------------------------------------
    df["open_hours"] = (
        (df["store_close_datetime"] - df["store_open_datetime"]).dt.total_seconds() / 3600
    ).clip(0, 24)
    df["open_hours_was_missing"] = df["open_hours"].isna()
    store_median_hours = df.groupby("store_id")["open_hours"].transform("median")
    df["open_hours"] = df["open_hours"].fillna(store_median_hours).fillna(
        df["open_hours"].median() if df["open_hours"].notna().any() else 12.0
    )
    df["open_hour"] = df["store_open_datetime"].dt.hour
    df["close_hour"] = df["store_close_datetime"].dt.hour
    median_open = df.groupby("store_id")["open_hour"].transform("median")
    df["open_hour"] = df["open_hour"].fillna(median_open).fillna(9)
    df["close_hour"] = df["close_hour"].fillna(
        df.groupby("store_id")["close_hour"].transform("median")
    ).fillna(21)
    df["open_hour"] = df["open_hour"].astype(float)
    df["close_hour"] = df["close_hour"].astype(float)

    # Late opening / early closing vs expected time (if configured) else store median.
    def parse_hhmm(series):
        return pd.to_numeric(series.astype("string").str.split(":").str[0], errors="coerce")

    exp_open_h = parse_hhmm(df["expected_open_time"])
    exp_close_h = parse_hhmm(df["expected_close_time"])
    df["reference_open_hour"] = exp_open_h.fillna(median_open)
    df["reference_close_hour"] = exp_close_h.fillna(df["close_hour"].groupby(df["store_id"]).transform("median"))
    df["late_open_flag"] = (df["open_hour"] > df["reference_open_hour"] + 1).astype(int)
    df["early_close_flag"] = (df["close_hour"] < df["reference_close_hour"] - 1).astype(int)

    # ---- calendar features ----------------------------------------------------
    dates = pd.to_datetime(df["business_date"])
    df["weekday"] = dates.dt.dayofweek          # Mon=0 .. Sun=6
    df["month"] = dates.dt.month
    df["dayofyear"] = dates.dt.dayofyear
    df["is_weekend"] = (df["weekday"] >= 5).astype(int)
    df["delivery_received_int"] = df["delivery_received"].astype(int)

    # ---- customer conversion features ----------------------------------------
    visits = df["total_customer_visit"].replace(0, np.nan)
    df["conversion_rate"] = (df["customer_purchase"] / visits).fillna(0).clip(0, 1)
    df["non_purchase_rate"] = (df["customer_not_purchase"] / visits).fillna(0).clip(0, 1)
    df["visits_per_hour"] = safe_div(df["total_customer_visit"], df["open_hours"]).fillna(0)
    df["purchases_per_hour"] = safe_div(df["customer_purchase"], df["open_hours"]).fillna(0)

    # ---- staffing / paperwork / cash-count features ---------------------------
    cashiers = df["cashiers_count_in_store"].replace(0, np.nan)
    df["paperwork_per_cashier"] = safe_div(df["paperwork_count"], cashiers).fillna(0)
    df["cash_count_per_cashier"] = safe_div(df["counting_cash_count"], cashiers).fillna(0)
    df["visits_per_cashier"] = safe_div(df["total_customer_visit"], cashiers).fillna(0)
    df["paperwork_per_hour"] = safe_div(df["paperwork_count"], df["open_hours"]).fillna(0)
    df["cash_count_per_hour"] = safe_div(df["counting_cash_count"], df["open_hours"]).fillna(0)
    df["paperwork_cash_ratio"] = df["paperwork_count"] / df["counting_cash_count"].replace(0, np.nan)
    df["paperwork_cash_ratio"] = df["paperwork_cash_ratio"].fillna(df["paperwork_count"]).fillna(0)

    # Cash discrepancy proxy: how far today's paperwork:cash-count ratio sits
    # from the store's own median ratio. NOTE: true cash shortage/overage needs
    # expected-vs-actual till amounts, which the source fields do not contain.
    store_med_ratio = df.groupby("store_id")["paperwork_cash_ratio"].transform("median")
    ratio_dev = (df["paperwork_cash_ratio"] - store_med_ratio).abs() / (store_med_ratio.abs() + 1.0)
    df["cash_discrepancy_score"] = (ratio_dev * 100).clip(0, 100).fillna(0)
    df["cash_discrepancy_direction"] = np.where(
        df["paperwork_cash_ratio"] >= store_med_ratio, "paperwork_heavy", "cash_count_heavy"
    )

    # ---- theft features --------------------------------------------------------
    df["theft_flag"] = (df["theft_type"] != "None").astype(int)
    df = df.sort_values(["store_id", "business_date"]).reset_index(drop=True)
    g = df.groupby("store_id")
    df["theft_frequency_7d"] = g["theft_flag"].transform(lambda x: x.rolling(7, min_periods=1).sum())
    df["theft_frequency_30d"] = g["theft_flag"].transform(lambda x: x.rolling(30, min_periods=1).sum())

    # Heuristic theft risk score (0-100): recent theft frequency + understaffing
    # vs the store's own median + unusually high traffic. Advisory only.
    med_cashiers = g["cashiers_count_in_store"].transform("median")
    understaffed = (df["cashiers_count_in_store"] < med_cashiers).astype(float)
    med_visits = g["total_customer_visit"].transform("median")
    high_traffic = (df["total_customer_visit"] > med_visits).astype(float)
    freq_norm = (df["theft_frequency_30d"] / 5.0).clip(0, 1)
    df["theft_risk_score"] = (
        50 * freq_norm + 25 * understaffed + 25 * high_traffic
    ).clip(0, 100)

    # ---- store performance score (transparent 0-100 composite) -----------------
    store_max_visits = g["total_customer_visit"].transform("max").replace(0, np.nan)
    visits_score = (df["total_customer_visit"] / store_max_visits).fillna(0)
    theft_rate_30d = g["theft_flag"].transform(lambda x: x.rolling(30, min_periods=1).mean())
    df["store_performance_score"] = (
        55 * df["conversion_rate"] + 30 * visits_score + 15 * (1 - theft_rate_30d.fillna(0))
    ).clip(0, 100)

    # ---- lag / rolling features (no same-day leakage for forecasting) ----------
    df["visits_lag1"] = g["total_customer_visit"].shift(1)
    df["purchases_lag1"] = g["customer_purchase"].shift(1)
    df["conversion_lag1"] = g["conversion_rate"].shift(1)
    df["cashiers_lag1"] = g["cashiers_count_in_store"].shift(1)
    df["theft_flag_lag1"] = g["theft_flag"].shift(1)
    df["visits_roll7"] = g["total_customer_visit"].transform(
        lambda x: x.shift(1).rolling(7, min_periods=1).mean())
    df["purchases_roll7"] = g["customer_purchase"].transform(
        lambda x: x.shift(1).rolling(7, min_periods=1).mean())
    df["conversion_roll7"] = g["conversion_rate"].transform(
        lambda x: x.shift(1).rolling(7, min_periods=1).mean())
    df["visits_roll30"] = g["total_customer_visit"].transform(
        lambda x: x.shift(1).rolling(30, min_periods=1).mean())
    lag_cols = ["visits_lag1", "purchases_lag1", "conversion_lag1", "cashiers_lag1",
                "theft_flag_lag1", "visits_roll7", "purchases_roll7",
                "conversion_roll7", "visits_roll30"]
    for c in lag_cols:  # first day(s) per store: backfill with store median/day-1 proxy
        df[c] = df[c].fillna(
            df.groupby("store_id")[c].transform("median")
        ).fillna(0)

    # ---- peak customer hour -----------------------------------------------------
    peak_map, peak_source = {}, {}
    if not hourly.empty and "flow_datetime" in hourly.columns:
        h = hourly.copy()
        h["flow_datetime"] = pd.to_datetime(h["flow_datetime"], utc=True, errors="coerce")
        h = h.dropna(subset=["flow_datetime"])
        if not h.empty:
            h["hour"] = h["flow_datetime"].dt.hour
            h["customer_visits"] = pd.to_numeric(h["customer_visits"], errors="coerce").fillna(0)
            avg_h = h.groupby(["store_id", "hour"])["customer_visits"].mean().reset_index()
            for sid, sub in avg_h.groupby("store_id"):
                peak_map[sid] = float(sub.loc[sub["customer_visits"].idxmax(), "hour"])
                peak_source[sid] = "hourly_customer_flow"
    df["peak_customer_hour"] = df["store_id"].map(peak_map)
    df["peak_hour_source"] = pd.Series(
        [peak_source.get(s) for s in df["store_id"]], index=df.index, dtype=object)
    missing_peak = df["peak_customer_hour"].isna()
    if missing_peak.any():  # fall back to open_hour + 4, clearly flagged as proxy
        df.loc[missing_peak, "peak_customer_hour"] = df.loc[missing_peak, "open_hour"] + 4
        df.loc[missing_peak, "peak_hour_source"] = "proxy_open_plus_4h"
    df["peak_customer_hour"] = df["peak_customer_hour"].clip(0, 23)

    df = df.sort_values(["business_date", "store_id"]).reset_index(drop=True)
    shifts = _build_shift_features(shifts, df)
    incidents = _build_incident_features(incidents, shifts)
    hourly = _clean_hourly(hourly)
    return df, shifts, incidents, hourly


def _clean_hourly(hourly: pd.DataFrame) -> pd.DataFrame:
    if hourly.empty or "flow_datetime" not in hourly.columns:
        return pd.DataFrame(columns=["store_id", "flow_datetime", "hour",
                                     "customer_visits", "customer_purchases"])
    h = hourly.copy()
    h["flow_datetime"] = pd.to_datetime(h["flow_datetime"], utc=True, errors="coerce")
    h = h.dropna(subset=["flow_datetime"]).drop_duplicates(["store_id", "flow_datetime"])
    for c in ("customer_visits", "customer_purchases"):
        h[c] = pd.to_numeric(h.get(c, 0), errors="coerce").fillna(0).clip(lower=0)
    h["hour"] = h["flow_datetime"].dt.hour
    h["business_date"] = h["flow_datetime"].dt.date
    return h.sort_values("flow_datetime").reset_index(drop=True)


def _build_shift_features(shifts: pd.DataFrame, ops: pd.DataFrame) -> pd.DataFrame:
    if shifts.empty:
        return pd.DataFrame(columns=[
            "store_id", "cashier_id", "business_date", "working_hours",
            "paperwork_per_hour", "cash_count_per_hour", "efficiency_score"])
    s = shifts.copy()
    s = s.drop_duplicates(["store_id", "cashier_id", "business_date"])
    s["business_date"] = pd.to_datetime(s["business_date"]).dt.date
    s = to_counts(s, COUNT_COLS_SHIFT)
    for c in ("login_time", "logout_time"):
        s[c] = pd.to_datetime(s[c], utc=True, errors="coerce")
    s["not_logged_out"] = s["logout_time"].isna().astype(int)
    s["missing_login"] = s["login_time"].isna().astype(int)
    s["working_hours"] = (
        (s["logout_time"] - s["login_time"]).dt.total_seconds() / 3600
    ).clip(0, 24)
    s["paperwork_per_hour"] = safe_div(s["paperwork_count"], s["working_hours"]).fillna(0)
    s["cash_count_per_hour"] = safe_div(s["counting_cash_count"], s["working_hours"]).fillna(0)
    s["idle_flag"] = ((s["paperwork_count"] == 0) & (s["counting_cash_count"] == 0)
                     & (s["working_hours"].fillna(0) > 0)).astype(int)

    # Punctuality vs that store's actual open/close that day.
    ref = ops.set_index(["store_id", "business_date"])[
        ["store_open_datetime", "store_close_datetime", "store_name"]]
    s = s.join(ref, on=["store_id", "business_date"])
    if "store_code" in ops.columns:
        s["store_code"] = s["store_id"].astype(str).map(
            ops.drop_duplicates("store_id").set_index(ops.drop_duplicates("store_id")["store_id"].astype(str))["store_code"]
        ).fillna(0)
    else:
        s["store_code"] = 0
    s["login_delay_minutes"] = (s["login_time"] - s["store_open_datetime"]).dt.total_seconds() / 60
    s["early_logout_minutes"] = (s["store_close_datetime"] - s["logout_time"]).dt.total_seconds() / 60
    s["late_login_flag"] = (s["login_delay_minutes"] > 30).astype(int)

    # Paperwork:cash-count ratio deviation vs the cashier's own median (proxy).
    s["paperwork_cash_ratio"] = s["paperwork_count"] / s["counting_cash_count"].replace(0, np.nan)
    s["paperwork_cash_ratio"] = s["paperwork_cash_ratio"].fillna(s["paperwork_count"]).fillna(0)
    med_ratio = s.groupby("cashier_id")["paperwork_cash_ratio"].transform("median")
    dev = (s["paperwork_cash_ratio"] - med_ratio).abs() / (med_ratio.abs() + 1.0)
    s["cash_discrepancy_score"] = (dev * 100).clip(0, 100).fillna(0)

    # Efficiency score: percentile composite of paperwork/hr + cash-count/hr.
    p_rank = s["paperwork_per_hour"].rank(pct=True).fillna(0)
    c_rank = s["cash_count_per_hour"].rank(pct=True).fillna(0)
    s["efficiency_score"] = (50 * p_rank + 50 * c_rank).clip(0, 100)

    # Calendar + trailing per-cashier history (for performance forecasting).
    dates = pd.to_datetime(s["business_date"])
    s["weekday"] = dates.dt.dayofweek
    s["month"] = dates.dt.month
    s = s.sort_values(["cashier_id", "business_date"]).reset_index(drop=True)
    gc = s.groupby("cashier_id")
    for src, dst in [("paperwork_per_hour", "hist_paperwork_per_hour"),
                     ("cash_count_per_hour", "hist_cash_per_hour"),
                     ("efficiency_score", "hist_efficiency_score"),
                     ("working_hours", "hist_working_hours")]:
        s[dst] = gc[src].transform(lambda x: x.shift(1).expanding(min_periods=1).mean())
        s[dst] = s[dst].fillna(s.groupby("cashier_id")[dst].transform("median")).fillna(0)
    return s.sort_values(["business_date", "cashier_id"]).reset_index(drop=True)


def _build_incident_features(incidents: pd.DataFrame, shifts: pd.DataFrame) -> pd.DataFrame:
    if incidents.empty:
        return pd.DataFrame(columns=["store_id", "incident_datetime", "theft_type",
                                     "hour", "weekday", "month", "cashiers_present"])
    inc = incidents.copy()
    inc["incident_datetime"] = pd.to_datetime(inc["incident_datetime"], utc=True, errors="coerce")
    inc = inc.dropna(subset=["incident_datetime"])
    inc["theft_type"] = normalize_theft_type(inc["theft_type"])
    inc["hour"] = inc["incident_datetime"].dt.hour
    inc["weekday"] = inc["incident_datetime"].dt.dayofweek
    inc["month"] = inc["incident_datetime"].dt.month
    inc["business_date"] = inc["incident_datetime"].dt.date
    # Cashiers on duty at that store on that day (shift-overlap at day grain,
    # since shifts carry login/logout we refine by incident hour when known).
    if not shifts.empty and "login_time" in shifts.columns:
        on_duty = {}
        for (sid, day), grp in shifts.groupby(["store_id", "business_date"]):
            on_duty[(sid, day)] = grp
        present, present_count = [], []
        for r in inc.itertuples():
            grp = on_duty.get((r.store_id, r.business_date))
            if grp is None:
                present.append(""); present_count.append(0); continue
            active = grp[
                (grp["login_time"].isna() | (grp["login_time"] <= r.incident_datetime))
                & (grp["logout_time"].isna() | (grp["logout_time"] >= r.incident_datetime))
            ]
            ids = active["cashier_id"].astype(str).tolist()
            present.append(",".join(ids)); present_count.append(len(ids))
        inc["cashiers_present"] = present
        inc["cashiers_present_count"] = present_count
    else:
        inc["cashiers_present"] = ""
        inc["cashiers_present_count"] = 0
    return inc.sort_values("incident_datetime").reset_index(drop=True)
