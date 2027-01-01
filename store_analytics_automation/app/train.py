"""ML training: model selection + (optional) GridSearchCV tuning.

Models (all saved as joblib bundles in models/):
  total_customer_visit      regression  - next-day customer visits
  customer_purchase         regression  - next-day purchases ("sales volume" proxy)
  theft_flag                classifier  - theft probability per store-day
  cashiers_count_in_store   regression  - staffing requirement
  cashier_efficiency        regression  - predicted cashier efficiency score

Each candidate family (RandomForest / XGBoost / LightGBM, when installed) is
wrapped in a sklearn Pipeline with StandardScaler, evaluated on a held-out
test split (RMSE/MAE for regression; accuracy/ROC-AUC for theft), and the
best-scoring pipeline is saved together with its features + metrics.
Forecasting features are lag/rolling only, so same-day outcomes never leak
into next-day predictions.

Usage:
  python -m app.train            # model selection + training
  python -m app.train --tune     # + GridSearchCV hyperparameter tuning
                                  # (also run automatically every Sunday by
                                  # the scheduler - weekly fine-tuning)
"""
import json
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error, mean_squared_error, roc_auc_score
from sklearn.model_selection import GridSearchCV, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import MODELS
from app.db import save_model_metrics
from app.etl import build_features

STORE_FEATURES = [
    "weekday", "month", "dayofyear", "is_weekend",
    "open_hours", "open_hour", "delivery_received_int",
    "visits_lag1", "purchases_lag1", "conversion_lag1", "cashiers_lag1",
    "theft_flag_lag1", "theft_frequency_30d_lag1",
    "visits_roll7", "purchases_roll7", "conversion_roll7", "visits_roll30",
    "store_code",
]
CASHIER_FEATURES = [
    "weekday", "month", "working_hours", "store_code",
    "hist_paperwork_per_hour", "hist_cash_per_hour",
    "hist_efficiency_score", "hist_working_hours",
]
STORE_REG_TARGETS = ["total_customer_visit", "customer_purchase", "cashiers_count_in_store"]


def _candidates(kind: str):
    """Return {name: estimator} for installed libraries."""
    cands = {}
    if kind == "clf":
        cands["RandomForest"] = RandomForestClassifier(
            n_estimators=200, max_depth=14, min_samples_leaf=2,
            class_weight="balanced", random_state=42, n_jobs=-1)
    else:
        cands["RandomForest"] = RandomForestRegressor(
            n_estimators=200, max_depth=14, min_samples_leaf=2,
            random_state=42, n_jobs=-1)
    try:
        from xgboost import XGBClassifier, XGBRegressor
        cands["XGBoost"] = (XGBClassifier(n_estimators=300, max_depth=6, learning_rate=0.08,
                                          subsample=0.9, random_state=42, n_jobs=-1,
                                          eval_metric="logloss")
                            if kind == "clf" else
                            XGBRegressor(n_estimators=300, max_depth=6, learning_rate=0.08,
                                         subsample=0.9, random_state=42, n_jobs=-1))
    except Exception:
        pass
    try:
        from lightgbm import LGBMClassifier, LGBMRegressor
        cands["LightGBM"] = (LGBMClassifier(n_estimators=300, num_leaves=31, learning_rate=0.05,
                                            random_state=42, n_jobs=-1, verbose=-1)
                             if kind == "clf" else
                             LGBMRegressor(n_estimators=300, num_leaves=31, learning_rate=0.05,
                                           random_state=42, n_jobs=-1, verbose=-1))
    except Exception:
        pass
    return cands


def _tune_grid(name: str):
    # Small, deliberate grids: weekly fine-tuning must finish in minutes.
    # GridSearchCV runs sequentially (n_jobs=1) while the estimator itself
    # uses all cores - nested parallelism deadlocks/thrashes.
    if name == "RandomForest":
        return {"model__n_estimators": [200, 300], "model__max_depth": [10, None]}
    if name == "XGBoost":
        return {"model__n_estimators": [300], "model__max_depth": [4, 6],
                "model__learning_rate": [0.05, 0.1]}
    if name == "LightGBM":
        return {"model__n_estimators": [300], "model__num_leaves": [15, 31],
                "model__learning_rate": [0.05, 0.1]}
    return {}


def _split(X, y, kind, order):
    """Time-ordered split when possible; stratified shuffle fallback for clf."""
    df_order = pd.DataFrame({"idx": np.arange(len(X))}).assign(order=order)
    if kind == "clf":
        if y.nunique() < 2 or min(y.value_counts()) < 5:
            return None  # caller skips single-class / tiny minority
        try:
            return train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
        except ValueError:
            return None
    cut = int(len(X) * 0.8)
    if cut < 10 or len(X) - cut < 5:
        return train_test_split(X, y, test_size=0.2, random_state=42)
    train_idx = df_order.sort_values("order").iloc[:cut]["idx"].to_numpy()
    test_idx = df_order.sort_values("order").iloc[cut:]["idx"].to_numpy()
    return X.iloc[train_idx], X.iloc[test_idx], y.iloc[train_idx], y.iloc[test_idx]


def _evaluate(model, Xte, yte, kind):
    pred = model.predict(Xte)
    if kind == "reg":
        mae = float(mean_absolute_error(yte, pred))
        rmse = float(np.sqrt(mean_squared_error(yte, pred)))
        return {"MAE": mae, "RMSE": rmse}, rmse  # lower better
    acc = float(accuracy_score(yte, pred))
    auc = None
    if hasattr(model, "predict_proba") and yte.nunique() > 1:
        try:
            auc = float(roc_auc_score(yte, model.predict_proba(Xte)[:, 1]))
        except Exception:
            auc = None
    score = auc if auc is not None else acc
    return {"accuracy": acc, "roc_auc": auc}, score  # higher better


def _train_one(target, X, y, kind, order, tune=False, bundle_kind="store"):
    split = _split(X, y, kind, order)
    if split is None:
        print(f"Skipping {target}: insufficient / single-class data.", flush=True)
        return None
    Xtr, Xte, ytr, yte = split

    def _better(score, incumbent):
        if incumbent is None:
            return True
        return score < incumbent[0] if kind == "reg" else score > incumbent[0]

    # 1) Model selection across families (untuned defaults).
    best = None  # (score, name, fitted, metrics, params, template_est)
    for name, est in _candidates(kind).items():
        pipe = Pipeline([("scaler", StandardScaler()), ("model", est)])
        try:
            pipe.fit(Xtr, ytr)
            metrics, score = _evaluate(pipe, Xte, yte, kind)
        except Exception as exc:  # one family failing must not kill training
            print(f"  {target} / {name} failed: {exc}", flush=True)
            continue
        print(f"  {target} [{name}] metrics="
              f"{ {k: (round(v, 3) if v is not None else None) for k, v in metrics.items()} }",
              flush=True)
        if _better(score, best):
            best = (score, name, pipe, metrics, json.dumps(est.get_params(), default=str), est)

    if best is None:
        print(f"Skipping {target}: all candidate models failed.", flush=True)
        return None

    # 2) Optional weekly fine-tuning: GridSearchCV on the champion family only.
    kept_tuned = False
    if tune and _tune_grid(best[1]):
        from sklearn.base import clone
        scoring = "roc_auc" if kind == "clf" else "neg_root_mean_squared_error"
        pipe = Pipeline([("scaler", StandardScaler()), ("model", clone(best[5]))])
        gs = GridSearchCV(pipe, _tune_grid(best[1]), cv=3, scoring=scoring, n_jobs=1)
        try:
            gs.fit(Xtr, ytr)
            t_metrics, t_score = _evaluate(gs.best_estimator_, Xte, yte, kind)
            print(f"  {target} [{best[1]} TUNED] best={gs.best_params_} metrics={t_metrics}",
                  flush=True)
            keep_tuned = t_score < best[0] if kind == "reg" else t_score >= best[0]
            if keep_tuned:
                kept_tuned = True
                best = (t_score, best[1], gs.best_estimator_, t_metrics,
                        json.dumps(gs.best_params_, default=str), best[5])
        except Exception as exc:
            print(f"  {target} tuning failed ({exc}); keeping untuned champion.", flush=True)

    _, best_name, fitted, metrics, params, _ = best
    bundle = {
        "model": fitted, "features": list(X.columns), "target": target,
        "model_name": best_name, "kind": bundle_kind,
        "metrics": metrics, "tuned": bool(kept_tuned),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    MODELS.mkdir(parents=True, exist_ok=True)
    fname = "cashier_efficiency.joblib" if bundle_kind == "cashier" else f"{target}.joblib"
    joblib.dump(bundle, MODELS / fname, compress=3)
    print(f"Saved models/{fname} ({best_name}{' tuned' if kept_tuned else ''})", flush=True)
    records = [{"target": target, "model_name": best_name, "metric_name": k,
                "metric_value": v, "params": params} for k, v in metrics.items() if v is not None]
    return {"bundle": bundle, "records": records}


def _prepare_store(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["store_id", "business_date"]).copy()
    df["theft_frequency_30d_lag1"] = df.groupby("store_id")["theft_frequency_30d"].shift(1)
    df["theft_frequency_30d_lag1"] = df["theft_frequency_30d_lag1"].fillna(0)
    return df


def train_all(tune: bool = False):
    df, shifts, _, _ = build_features()
    if df.empty or len(df) < 30:
        raise SystemExit("Need at least 30 store-day records. Run scripts/seed_demo.py first.")
    df = _prepare_store(df)
    X = df[STORE_FEATURES].copy().fillna(0)
    order = pd.to_datetime(df["business_date"]).astype("int64")
    all_records, bundles = [], {}

    for target in STORE_REG_TARGETS:
        print(f"Training {target} ...")
        res = _train_one(target, X, df[target].astype(float), "reg", order, tune=tune)
        if res:
            all_records += res["records"]; bundles[target] = res["bundle"]

    print("Training theft_flag (classifier) ...")
    res = _train_one("theft_flag", X, df["theft_flag"].astype(int), "clf", order, tune=tune)
    if res:
        all_records += res["records"]; bundles["theft_flag"] = res["bundle"]

    # Cashier performance forecast (efficiency score from trailing history)
    if not shifts.empty and len(shifts) >= 30 and "efficiency_score" in shifts.columns:
        print("Training cashier_efficiency ...")
        Xs = shifts[CASHIER_FEATURES].copy().fillna(0)
        order_s = pd.to_datetime(shifts["business_date"]).astype("int64")
        res = _train_one("cashier_efficiency", Xs, shifts["efficiency_score"].astype(float),
                         "reg", order_s, tune=tune, bundle_kind="cashier")
        if res:
            all_records += res["records"]; bundles["cashier_efficiency"] = res["bundle"]
    else:
        print("Skipping cashier_efficiency: insufficient shift data.")

    try:
        save_model_metrics(all_records)
    except Exception as exc:
        print(f"Warning: could not persist metrics to DB ({exc})")
    MODELS.mkdir(parents=True, exist_ok=True)
    (MODELS / "metrics.json").write_text(json.dumps(
        {t: {"model_name": b["model_name"], "metrics": b["metrics"],
             "tuned": b["tuned"], "trained_at": b["trained_at"]}
         for t, b in bundles.items()}, indent=2))
    print(f"Training complete ({len(all_records)} metrics). Tuned={tune}")
    return bundles


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Train store-analytics models")
    ap.add_argument("--tune", action="store_true",
                    help="GridSearchCV hyperparameter tuning (weekly fine-tuning)")
    args = ap.parse_args(argv)
    train_all(tune=args.tune)


if __name__ == "__main__":
    main()
