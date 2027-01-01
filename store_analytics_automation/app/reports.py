from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Image
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from app.config import REPORTS
from app.etl import build_features
from app.predict import predict_latest
def pdf(path,title,lines,table=None,chart=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    story=[Paragraph(title,getSampleStyleSheet()["Title"]),Spacer(1,12)]
    for line in lines: story += [Paragraph(str(line),getSampleStyleSheet()["BodyText"]),Spacer(1,6)]
    if chart and Path(chart).exists(): story += [Image(str(chart),width=470,height=230),Spacer(1,8)]
    if table:
        t=Table(table,repeatRows=1); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#24364b")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),("FONTSIZE",(0,0),(-1,-1),7)]))
        story.append(t)
    SimpleDocTemplate(str(path),pagesize=A4).build(story)
def generate_all():
    df,shifts,_=build_features()
    if df.empty: return []
    pred=predict_latest(); made=[]
    agg=df.groupby(["store_id","store_name"],as_index=False).agg(visits=("total_customer_visit","sum"),
       purchases=("customer_purchase","sum"),theft_days=("theft_flag","sum"),avg_conversion=("conversion_rate","mean"))
    agg["conversion_pct"]=(100*agg.purchases/agg.visits.replace(0,1)).round(1)
    agg=agg.sort_values("avg_conversion",ascending=False)
    chart=REPORTS/"company"/"visits.png"; chart.parent.mkdir(parents=True,exist_ok=True)
    agg.plot(kind="bar",x="store_id",y="visits",legend=False,figsize=(8,4)); plt.tight_layout(); plt.savefig(chart); plt.close()
    table=[["Store","Visits","Purchases","Conv %","Theft days"]]+[[r.store_id,int(r.visits),int(r.purchases),r.conversion_pct,int(r.theft_days)] for r in agg.itertuples()]
    p=REPORTS/"company"/"company_report.pdf"
    pdf(p,"Company Store Analytics",["Ranking uses recorded visits and conversion, not profit.",
        "Cash accuracy/fraud and revenue cannot be calculated from supplied fields."],table,chart); made.append(p)
    for sid,g in df.groupby("store_id"):
        g=g.sort_values("business_date"); last=g.iloc[-1]; q=pred[pred.store_id==sid]
        forecast="No model output available."
        if not q.empty:
            r=q.iloc[0]
            forecast=f"Next-day estimates: visits {r.get('pred_total_customer_visit',0):.0f}; purchases {r.get('pred_customer_purchase',0):.0f}; theft risk {r.get('pred_theft_flag',0):.1%}; cashier count {r.get('pred_cashiers_count_in_store',0):.1f}."
        chart=REPORTS/"stores"/sid/"trend.png"; chart.parent.mkdir(parents=True,exist_ok=True)
        g.plot(x="business_date",y="total_customer_visit",figsize=(8,3),legend=False); plt.tight_layout(); plt.savefig(chart); plt.close()
        p=REPORTS/"stores"/sid/"store_report.pdf"
        pdf(p,"Store Operations Report",[f"{last.store_name} ({sid})",f"Visits: {int(g.total_customer_visit.sum())}",
          f"Conversion: {g.customer_purchase.sum()/max(1,g.total_customer_visit.sum()):.1%}",
          f"Theft incident days: {int(g.theft_flag.sum())}",f"Latest opening duration: {last.open_hours:.1f} hours",
          forecast,"Risk scores are review indicators, not evidence of misconduct."],chart=chart); made.append(p)
    for cid,g in shifts.groupby("cashier_id"):
        p=REPORTS/"cashiers"/cid/"cashier_report.pdf"
        pdf(p,"Cashier Activity Report",[f"Cashier ID: {cid}",f"Shifts recorded: {len(g)}",
          f"Working hours: {g.working_hours.sum():.1f}",f"Paperwork count: {int(g.paperwork_count.sum())}",
          f"Cash counting count: {int(g.counting_cash_count.sum())}",
          "Cash accuracy/fraud requires audited expected-versus-actual till totals."]); made.append(p)
    return made
