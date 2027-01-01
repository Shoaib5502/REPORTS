import pandas as pd
from app.db import read_sql
def build_features():
    ops=read_sql("SELECT * FROM store_daily_operations")
    summary=read_sql("SELECT * FROM store_cashier_summary")
    shifts=read_sql("SELECT * FROM cashier_shifts")
    incidents=read_sql("SELECT * FROM theft_incidents")
    stores=read_sql("SELECT * FROM stores")
    if ops.empty: return pd.DataFrame(),shifts,incidents
    for col in ["store_open_datetime","store_close_datetime"]:
        ops[col]=pd.to_datetime(ops[col],utc=True,errors="coerce")
    ops["store_name"]=ops.store_id.map(stores.set_index("store_id").store_name).fillna("Unknown")
    ops["open_hours"]=((ops.store_close_datetime-ops.store_open_datetime).dt.total_seconds()/3600).clip(0,24)
    denom=ops.total_customer_visit.replace(0,pd.NA)
    ops["conversion_rate"]=(ops.customer_purchase/denom).fillna(0)
    ops["non_purchase_rate"]=(ops.customer_not_purchase/denom).fillna(0)
    ops["theft_flag"]=(ops.theft_type!="None").astype(int)
    ops["weekday"]=pd.to_datetime(ops.business_date).dt.dayofweek
    ops["month"]=pd.to_datetime(ops.business_date).dt.month
    df=ops.merge(summary,on=["store_id","business_date"],how="left")
    cols=["cashiers_count_in_store","paperwork_count","counting_cash_count"]
    df[cols]=df[cols].fillna(0)
    df["paperwork_per_cashier"]=df.paperwork_count/df.cashiers_count_in_store.replace(0,pd.NA)
    df["cash_count_per_cashier"]=df.counting_cash_count/df.cashiers_count_in_store.replace(0,pd.NA)
    df[["paperwork_per_cashier","cash_count_per_cashier"]]=df[["paperwork_per_cashier","cash_count_per_cashier"]].fillna(0)
    df["store_performance_proxy"]=df.conversion_rate*60+(df.total_customer_visit.clip(upper=250)/250)*40
    df=df.sort_values("business_date")
    df["theft_frequency_30d"]=df.groupby("store_id").theft_flag.transform(lambda x:x.rolling(30,min_periods=1).sum())
    shifts["login_time"]=pd.to_datetime(shifts.login_time,utc=True,errors="coerce")
    shifts["logout_time"]=pd.to_datetime(shifts.logout_time,utc=True,errors="coerce")
    shifts["working_hours"]=((shifts.logout_time-shifts.login_time).dt.total_seconds()/3600).clip(0,24)
    shifts["paperwork_per_hour"]=shifts.paperwork_count/shifts.working_hours.replace(0,pd.NA)
    shifts["cash_count_per_hour"]=shifts.counting_cash_count/shifts.working_hours.replace(0,pd.NA)
    return df,shifts,incidents
