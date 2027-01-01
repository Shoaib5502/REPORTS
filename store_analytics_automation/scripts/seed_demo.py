from datetime import date,datetime,time,timedelta,timezone
import random
from sqlalchemy import text
from app.db import engine
random.seed(21)
with engine.begin() as c:
    for s in range(1,6):
        sid=f"S{s:03d}"
        c.execute(text("INSERT INTO stores(store_id,store_name) VALUES(:i,:n) ON CONFLICT DO NOTHING"),
                  {"i":sid,"n":f"Demo Store {s}"})
        for d in range(120):
            day=date.today()-timedelta(days=120-d)
            visits=random.randint(45,180); purchases=int(visits*random.uniform(.35,.78))
            theft=random.choices(["None","customer","cashier","crime","fight"],[.86,.07,.025,.025,.02])[0]
            op=datetime.combine(day,time(9,random.choice([0,5,10])),tzinfo=timezone.utc)
            close=datetime.combine(day,time(21,random.choice([0,5,10])),tzinfo=timezone.utc)
            c.execute(text("""INSERT INTO store_daily_operations
              (store_id,business_date,store_open_datetime,store_close_datetime,delivery_received,theft_type,
               customer_purchase,customer_not_purchase,total_customer_visit)
              VALUES(:s,:d,:o,:cl,:del,:t,:p,:np,:v) ON CONFLICT(store_id,business_date) DO NOTHING"""),
              {"s":sid,"d":day,"o":op,"cl":close,"del":random.random()<.25,"t":theft,
               "p":purchases,"np":visits-purchases,"v":visits})
            count=random.randint(1,5)
            c.execute(text("""INSERT INTO store_cashier_summary
              (store_id,business_date,cashiers_count_in_store,paperwork_count,counting_cash_count)
              VALUES(:s,:d,:cc,:p,:k) ON CONFLICT(store_id,business_date) DO NOTHING"""),
              {"s":sid,"d":day,"cc":count,"p":random.randint(5,30),"k":random.randint(3,15)})
            for cashier in range(1,count+1):
                cid=f"{sid}-C{cashier:02d}"
                login=op+timedelta(minutes=random.randint(0,40)); logout=close-timedelta(minutes=random.randint(0,30))
                c.execute(text("""INSERT INTO cashier_shifts
                  (store_id,cashier_id,business_date,login_time,logout_time,paperwork_count,counting_cash_count)
                  VALUES(:s,:c,:d,:l,:o,:p,:k) ON CONFLICT(store_id,cashier_id,business_date) DO NOTHING"""),
                  {"s":sid,"c":cid,"d":day,"l":login,"o":logout,"p":random.randint(1,10),"k":random.randint(1,5)})
            if theft!="None":
                c.execute(text("INSERT INTO theft_incidents(store_id,incident_datetime,theft_type) VALUES(:s,:dt,:t)"),
                          {"s":sid,"dt":op+timedelta(hours=random.randint(1,10)),"t":theft})
print("Demo data inserted. Replace it with validated operational data.")
