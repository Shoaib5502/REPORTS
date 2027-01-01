from datetime import datetime
from zoneinfo import ZoneInfo
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import text
from app.db import engine
from app.config import REPORT_TIME,TIMEZONE,REPORTS
from app.reports import generate_all
from app.whatsapp import send_store_pdf
def daily_job():
    generated=generate_all()
    with engine.connect() as c:
        mappings=dict(c.execute(text("SELECT store_id,whatsapp_group_id FROM store_whatsapp_map")).all())
    # Store isolation: only send the report path for the matching store_id.
    for sid,destination in mappings.items():
        path=REPORTS/"stores"/sid/"store_report.pdf"
        if path.exists(): send_store_pdf(sid,destination,path)
    print(f"Generated {len(generated)} PDFs at {datetime.now(ZoneInfo(TIMEZONE)).isoformat()}")
if __name__=="__main__":
    h,m=map(int,REPORT_TIME.split(":"))
    scheduler=BlockingScheduler(timezone=TIMEZONE)
    scheduler.add_job(daily_job,"cron",hour=h,minute=m,id="daily_reports",replace_existing=True)
    print(f"Automation scheduled daily at {REPORT_TIME} {TIMEZONE}; Ctrl+C stops it.")
    scheduler.start()
