"""Seed realistic demo data (5 stores x 180 days) - idempotent, portable.

Stores have distinct personalities so every report/alert/assertion fires:
  S001  healthy high performer
  S002  frequent late openings
  S003  theft hotspot (evenings), higher risk
  S004  short hours / early closing, excess staff on quiet days
  S005  high visits, low conversion (staffing/service issue proxy)

Also seeds hourly_customer_flow (so peak-hour analytics have real hourly
grain) and placeholder WhatsApp mappings (replace JIDs with real group ids).

  python scripts/seed_demo.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import random
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select

from app.db import HOURLY, INCIDENTS, OPS, SHIFTS, STORES, SUMMARY, WHATSAPP_MAP, engine, init_db

random.seed(21)
DAYS = 180

#            base_visits  conv_range      theft_weights                        open_h   close_h  cashiers
PROFILE = {
    "S001": dict(visits=(120, 190), conv=(0.55, 0.78), theft=[.94, .03, .01, .01, .01], open_h=9,  close_h=21, cash=(3, 5)),
    "S002": dict(visits=(80, 140),  conv=(0.45, 0.65), theft=[.90, .06, .015, .015, .01], open_h=11, close_h=21, cash=(2, 4)),
    "S003": dict(visits=(90, 160),  conv=(0.40, 0.60), theft=[.80, .10, .04, .04, .02], open_h=9,  close_h=22, cash=(2, 4)),
    "S004": dict(visits=(45, 90),   conv=(0.50, 0.70), theft=[.93, .04, .01, .01, .01], open_h=10, close_h=18, cash=(2, 5)),
    "S005": dict(visits=(150, 230), conv=(0.28, 0.42), theft=[.88, .07, .02, .015, .015], open_h=9,  close_h=21, cash=(1, 3)),
}
THEFT_TYPES = ["None", "customer", "cashier", "crime", "fight"]
HOUR_WEIGHTS = {9: 1, 10: 2, 11: 4, 12: 6, 13: 6, 14: 4, 15: 3, 16: 4, 17: 6, 18: 6, 19: 5, 20: 3, 21: 2}


def _exists(conn, table, **where):
    stmt = select(table.c[table.primary_key.columns.keys()[0]]).limit(1)
    for k, v in where.items():
        stmt = stmt.where(table.c[k] == v)
    return conn.execute(stmt).fetchone() is not None


def seed():
    init_db()
    today = date.today()
    with engine.begin() as c:
        ops_rows, sum_rows, shift_rows, inc_rows, hourly_rows = [], [], [], [], []
        for idx, (sid, prof) in enumerate(PROFILE.items(), start=1):
            if _exists(c, OPS, store_id=sid):
                continue  # demo data for this store already seeded (idempotent)
            if not _exists(c, STORES, store_id=sid):
                c.execute(STORES.insert(), [{
                    "store_id": sid, "store_name": f"Demo Store {idx}",
                    "expected_open_time": f"{prof['open_h']:02d}:00",
                    "expected_close_time": f"{prof['close_h']:02d}:00",
                }])
            for d in range(DAYS):
                day = today - timedelta(days=DAYS - d)
                weekend_boost = 1.25 if day.weekday() >= 5 else 1.0
                visits = int(random.randint(*prof["visits"]) * weekend_boost)
                purchases = int(visits * random.uniform(*prof["conv"]))
                theft = random.choices(THEFT_TYPES, prof["theft"])[0]
                open_min = random.choice([0, 0, 5, 10]) if sid != "S002" else random.choice([0, 30, 45, 60])
                close_min = random.choice([0, 5, 10]) if sid != "S004" else random.choice([0, 0, 60, 120])
                op = datetime.combine(day, time(prof["open_h"], 0), tzinfo=timezone.utc) + timedelta(minutes=open_min)
                close = datetime.combine(day, time(prof["close_h"], 0), tzinfo=timezone.utc) - timedelta(minutes=close_min)
                if not _exists(c, OPS, store_id=sid, business_date=day):
                    ops_rows.append({
                        "store_id": sid, "business_date": day,
                        "store_open_datetime": op, "store_close_datetime": close,
                        "delivery_received": random.random() < 0.25, "theft_type": theft,
                        "customer_purchase": purchases,
                        "customer_not_purchase": visits - purchases,
                        "total_customer_visit": visits,
                    })
                count = random.randint(*prof["cash"])
                if not _exists(c, SUMMARY, store_id=sid, business_date=day):
                    sum_rows.append({
                        "store_id": sid, "business_date": day,
                        "cashiers_count_in_store": count,
                        "paperwork_count": random.randint(5, 30),
                        "counting_cash_count": random.randint(3, 15),
                    })
                # rotating cashier pool C01..C05, first `count` after a daily rotation
                pool = [f"{sid}-C{n:02d}" for n in range(1, 6)]
                rot = d % 5
                todays = [pool[(rot + i) % 5] for i in range(count)]
                for cid in todays:
                    if _exists(c, SHIFTS, store_id=sid, cashier_id=cid, business_date=day):
                        continue
                    login = op + timedelta(minutes=random.randint(0, 40))
                    logout = close - timedelta(minutes=random.randint(0, 30))
                    # S003-C02: deliberately discrepancy-prone demo pattern
                    if cid == "S003-C02" and random.random() < 0.5:
                        pw, cc = random.randint(18, 30), random.randint(1, 3)
                    else:
                        pw, cc = random.randint(1, 10), random.randint(1, 5)
                    shift_rows.append({
                        "store_id": sid, "cashier_id": cid, "business_date": day,
                        "login_time": login, "logout_time": logout,
                        "paperwork_count": pw, "counting_cash_count": cc,
                    })
                if theft != "None" and not _exists(c, INCIDENTS, store_id=sid, incident_datetime=op):
                    hour = random.choices(list(HOUR_WEIGHTS), weights=list(HOUR_WEIGHTS.values()))[0]
                    if sid == "S003":  # evening hotspot
                        hour = random.choice([18, 19, 19, 20, 21])
                    inc_rows.append({
                        "store_id": sid,
                        "incident_datetime": datetime.combine(day, time(hour, random.randint(0, 59)), tzinfo=timezone.utc),
                        "theft_type": theft, "description": "demo incident",
                    })
                # hourly flow: distribute the day's visits by hour weights
                total_w = sum(HOUR_WEIGHTS.values())
                remaining = visits
                hours_sorted = sorted(HOUR_WEIGHTS)
                for j, h in enumerate(hours_sorted):
                    if j == len(hours_sorted) - 1:
                        hv = remaining
                    else:
                        hv = int(round(visits * HOUR_WEIGHTS[h] / total_w))
                        remaining -= hv
                    hourly_rows.append({
                        "store_id": sid,
                        "flow_datetime": datetime.combine(day, time(h, 0), tzinfo=timezone.utc),
                        "customer_visits": max(hv, 0),
                        "customer_purchases": int(max(hv, 0) * (purchases / visits if visits else 0)),
                    })
        if ops_rows:
            c.execute(OPS.insert(), ops_rows)
        if sum_rows:
            c.execute(SUMMARY.insert(), sum_rows)
        if shift_rows:
            c.execute(SHIFTS.insert(), shift_rows)
        if inc_rows:
            c.execute(INCIDENTS.insert(), inc_rows)
        if hourly_rows:
            c.execute(HOURLY.insert(), hourly_rows)
        # Placeholder WhatsApp mappings (replace with real group JIDs)
        for sid in list(PROFILE) + ["HQ"]:
            if not _exists(c, WHATSAPP_MAP, store_id=sid):
                c.execute(WHATSAPP_MAP.insert(), [{
                    "store_id": sid,
                    "whatsapp_group_id": f"DEMO-GROUP-{sid}@g.us",
                    "group_name": f"{sid} daily reports (DEMO - replace me)",
                }])
    print(f"Demo data ready: {len(PROFILE)} stores x {DAYS} days. Replace with validated operational data for production.")


if __name__ == "__main__":
    seed()
