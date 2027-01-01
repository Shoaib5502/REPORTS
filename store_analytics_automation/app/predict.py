"""Next-day predictions per store (+ per-cashier efficiency forecast).

Builds tomorrow's feature row from each store's latest history (lag/rolling
values as of today, calendar for tomorrow, typical open hours/staffing),
runs the saved joblib bundles, derives expected non-purchases and conversion,
persists everything to the predictions table, and returns a DataFrame with
pred_<target> columns (one row per store) plus a cashier forecast frame.
"""
from datetime import timedelta

import joblib
import numpy as np
import pandas as pd

from app.config import MODELS
from app.db import save_predictions
from app.etl import build_features
from app.train import CASHIER_FEATURES, STORE_FEATURES


def _load(target_name, kind="store"):
    fname = "cashier_efficiency.joblib" if kind == "cashier" else f"{target_name}.joblib"
    path = MODELS / fname
    if not path.exists():
        return None
    try:
        return joblib.load(path)
    except Exception as exc:
        print(f"Warning: could not load {path} ({exc})")
        return None


def _apply(bundle, X: pd.DataFrame, target: str):
    cols = bundle["features"]
    Xb = X.reindex(columns=cols).fillna(0)
    model = bundle["model"]
    if target == "theft_flag" and hasattr(model, "predict_proba"):
        try:
            return model.predict_proba(Xb)[:, 1]
        except Exception:
            pass
    return model.predict(Xb)


def predict_from(df: pd.DataFrame, shifts: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    df = df.sort_values(["store_id", "business_date"]).copy()
    latest = df.groupby("store_id").tail(1).copy()
    tomorrow = latest.copy()
    # Calendar for tomorrow (per store: its own max date + 1)
    max_dates = pd.to_datetime(df.groupby("store_id")["business_date"].max())
    next_dates = tomorrow["store_id"].map(max_dates) + pd.to_timedelta(1, unit="D")
    tomorrow["business_date"] = next_dates.dt.date
    tomorrow["weekday"] = next_dates.dt.dayofweek
    tomorrow["month"] = next_dates.dt.month
    tomorrow["dayofyear"] = next_dates.dt.dayofyear
    tomorrow["is_weekend"] = (tomorrow["weekday"] >= 5).astype(int)
    # Known/planned values for tomorrow: typical open hours & delivery propensity
    tomorrow["open_hours"] = tomorrow["store_id"].map(df.groupby("store_id")["open_hours"].median())
    tomorrow["open_hour"] = tomorrow["store_id"].map(df.groupby("store_id")["open_hour"].median())
    tomorrow["delivery_received_int"] = tomorrow["store_id"].map(
        df.groupby("store_id")["delivery_received_int"].mean()).round().fillna(0)
    # Lag/rolling features for tomorrow = trailing values already on latest row:
    tomorrow["visits_lag1"] = latest["total_customer_visit"].to_numpy()
    tomorrow["purchases_lag1"] = latest["customer_purchase"].to_numpy()
    tomorrow["conversion_lag1"] = latest["conversion_rate"].to_numpy()
    tomorrow["cashiers_lag1"] = latest["cashiers_count_in_store"].to_numpy()
    tomorrow["theft_flag_lag1"] = latest["theft_flag"].to_numpy()
    tomorrow["theft_frequency_30d_lag1"] = latest["theft_frequency_30d"].to_numpy()
    # visits_roll7 etc. on latest row already exclude today (shifted in ETL) -
    # close enough as trailing-7 features; keep as-is.

    out = tomorrow[["store_id", "store_name", "business_date"]].copy()
    model_names = {}
    for target in ["total_customer_visit", "customer_purchase", "theft_flag", "cashiers_count_in_store"]:
        bundle = _load(target)
        if bundle is None:
            continue
        vals = _apply(bundle, tomorrow, target)
        out[f"pred_{target}"] = np.clip(np.asarray(vals, dtype=float), 0, None)
        model_names[target] = bundle.get("model_name", "")
    if "pred_total_customer_visit" in out and "pred_customer_purchase" in out:
        out["pred_customer_not_purchase"] = (
            out["pred_total_customer_visit"] - out["pred_customer_purchase"]).clip(lower=0)
        out["pred_conversion_rate"] = (
            out["pred_customer_purchase"] / out["pred_total_customer_visit"].replace(0, np.nan)
        ).fillna(0).clip(0, 1)
    if "pred_theft_flag" in out:
        out.rename(columns={"pred_theft_flag": "pred_theft_probability"}, inplace=True)

    # Recommended cashiers: prefer the staffing model, else visits-per-cashier rule.
    if "pred_cashiers_count_in_store" not in out and "pred_total_customer_visit" in out:
        valid = df[df["cashiers_count_in_store"] > 0]
        vpc = (valid["total_customer_visit"] / valid["cashiers_count_in_store"]) \
            .groupby(valid["store_id"]).median()
        out["pred_cashiers_count_in_store"] = out.apply(
            lambda r: r["pred_total_customer_visit"] / vpc.get(r["store_id"], np.nan)
            if pd.notna(vpc.get(r["store_id"], np.nan)) and vpc.get(r["store_id"], 0) > 0 else np.nan,
            axis=1)

    # Persist predictions
    records = []
    target_map = {
        "pred_total_customer_visit": "total_customer_visit",
        "pred_customer_purchase": "customer_purchase",
        "pred_customer_not_purchase": "customer_not_purchase",
        "pred_theft_probability": "theft_probability",
        "pred_cashiers_count_in_store": "cashiers_count_in_store",
    }
    for r in out.itertuples():
        for col, tgt in target_map.items():
            if col in out.columns and pd.notna(getattr(r, col)):
                records.append({
                    "store_id": r.store_id, "cashier_id": None,
                    "prediction_date": r.business_date, "target": tgt,
                    "predicted_value": float(getattr(r, col)),
                    "model_name": model_names.get(tgt.replace("theft_probability", "theft_flag"), ""),
                })
    try:
        if records:
            save_predictions(records)
    except Exception as exc:
        print(f"Warning: could not persist predictions ({exc})")

    # ---- cashier efficiency forecasts -------------------------------------------
    cashier_pred = pd.DataFrame()
    if shifts is not None and not shifts.empty:
        bundle = _load("cashier_efficiency", kind="cashier")
        if bundle is not None:
            cs = shifts.sort_values(["cashier_id", "business_date"])
            clatest = cs.groupby("cashier_id").tail(1).copy()
            clatest["weekday"] = (pd.to_datetime(clatest["business_date"]) + pd.to_timedelta(1, unit="D")).dt.dayofweek
            vals = _apply(bundle, clatest, "cashier_efficiency")
            cashier_pred = clatest[["cashier_id", "store_id"]].copy()
            cashier_pred["pred_efficiency_score"] = np.clip(np.asarray(vals, dtype=float), 0, 100)
            cashier_pred["prediction_date"] = (
                pd.to_datetime(clatest["business_date"]).to_numpy() + np.timedelta64(1, "D"))
            cashier_pred["prediction_date"] = pd.to_datetime(cashier_pred["prediction_date"]).dt.date
            try:
                save_predictions([{
                    "store_id": r.store_id, "cashier_id": r.cashier_id,
                    "prediction_date": r.prediction_date, "target": "cashier_efficiency",
                    "predicted_value": float(r.pred_efficiency_score),
                    "model_name": bundle.get("model_name", "")} for r in cashier_pred.itertuples()])
            except Exception as exc:
                print(f"Warning: could not persist cashier predictions ({exc})")
    out.attrs["cashier_predictions"] = cashier_pred
    return out


def predict_latest() -> pd.DataFrame:
    """Backward-compatible entry point used by reports/scheduler."""
    df, shifts, _, _ = build_features()
    return predict_from(df, shifts)
