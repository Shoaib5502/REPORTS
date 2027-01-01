import joblib
from app.config import MODELS
from app.etl import build_features
def predict_latest():
    df,_,_=build_features()
    if df.empty: return df
    latest=df.sort_values("business_date").groupby("store_id").tail(1).copy()
    for target in ["total_customer_visit","customer_purchase","theft_flag","cashiers_count_in_store"]:
        path=MODELS/f"{target}.joblib"
        if not path.exists(): continue
        b=joblib.load(path); X=latest[b["features"]].copy()
        X["delivery_received"]=X.delivery_received.astype(int); X=X.fillna(0)
        latest[f"pred_{target}"]=b["model"].predict_proba(X)[:,1] if target=="theft_flag" and hasattr(b["model"],"predict_proba") else b["model"].predict(X)
    return latest
