import joblib
from sklearn.ensemble import RandomForestRegressor,RandomForestClassifier
from sklearn.metrics import mean_absolute_error,mean_squared_error,accuracy_score,roc_auc_score
from sklearn.model_selection import train_test_split
from app.etl import build_features
from app.config import MODELS
FEATURES=["weekday","month","open_hours","delivery_received","cashiers_count_in_store",
          "paperwork_count","counting_cash_count","conversion_rate","theft_frequency_30d"]
def main():
    MODELS.mkdir(exist_ok=True)
    df,_,_=build_features()
    if len(df)<30: raise SystemExit("Need at least 30 store-day records.")
    X=df[FEATURES].copy(); X["delivery_received"]=X.delivery_received.astype(int); X=X.fillna(0)
    for target,kind in [("total_customer_visit","reg"),("customer_purchase","reg"),
                        ("theft_flag","clf"),("cashiers_count_in_store","reg")]:
        y=df[target]
        if kind=="clf" and y.nunique()<2: print("Skipping theft model: one target class"); continue
        Xtr,Xte,ytr,yte=train_test_split(X,y,test_size=.2,random_state=42,
                                         stratify=y if kind=="clf" else None)
        model=(RandomForestClassifier(n_estimators=250,class_weight="balanced",random_state=42)
               if kind=="clf" else RandomForestRegressor(n_estimators=250,random_state=42))
        model.fit(Xtr,ytr); pred=model.predict(Xte)
        if kind=="reg": print(target,"MAE",round(mean_absolute_error(yte,pred),2),
                              "RMSE",round(mean_squared_error(yte,pred)**.5,2))
        else:
            print(target,"accuracy",round(accuracy_score(yte,pred),3))
            if yte.nunique()>1: print("ROC-AUC",round(roc_auc_score(yte,model.predict_proba(Xte)[:,1]),3))
        joblib.dump({"model":model,"features":FEATURES},MODELS/f"{target}.joblib")
    print("Cashier performance is descriptive only: no validated outcome label exists.")
if __name__=="__main__": main()
