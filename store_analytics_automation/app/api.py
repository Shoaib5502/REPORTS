from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from app.config import REPORTS
app=FastAPI(title="Store Analytics Reports API",version="1.0.0")
@app.get("/health")
def health(): return {"status":"ok"}
@app.get("/reports/company")
def company():
    p=REPORTS/"company"/"company_report.pdf"
    if not p.exists(): raise HTTPException(404,"Generate reports first.")
    return FileResponse(p,media_type="application/pdf",filename=p.name)
@app.get("/reports/stores/{store_id}")
def store(store_id:str):
    p=(REPORTS/"stores"/store_id/"store_report.pdf").resolve()
    if REPORTS.resolve() not in p.parents or not p.exists(): raise HTTPException(404,"Store report not found.")
    return FileResponse(p,media_type="application/pdf",filename=f"store_{store_id}.pdf")
@app.get("/reports/cashiers/{cashier_id}")
def cashier(cashier_id:str):
    p=(REPORTS/"cashiers"/cashier_id/"cashier_report.pdf").resolve()
    if REPORTS.resolve() not in p.parents or not p.exists(): raise HTTPException(404,"Cashier report not found.")
    return FileResponse(p,media_type="application/pdf",filename=f"cashier_{cashier_id}.pdf")
