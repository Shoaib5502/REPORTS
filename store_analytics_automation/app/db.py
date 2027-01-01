"""Database layer (SQLAlchemy Core).

One schema definition works on PostgreSQL, MySQL and SQLite.
Primary production target is PostgreSQL (see sql/schema.sql + docker-compose.yml);
SQLite is the zero-setup fallback configured in app/config.py when DATABASE_URL
is not set.

Tables
------
stores                  - master store list (+ expected open/close times)
store_daily_operations  - one row per store per day (source table 1)
store_cashier_summary   - store/day cashier aggregates (source table 2)
cashier_shifts          - one row per cashier per day (source table 3)
theft_incidents         - timestamped theft events (source table 4)
hourly_customer_flow    - OPTIONAL hourly visits/purchases if your POS provides it
store_whatsapp_map      - store_id -> WhatsApp group id mapping (+ 'HQ' row)
alerts                  - generated alert history
predictions             - stored model predictions
model_metrics           - stored training/tuning metrics
"""
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer,
    MetaData, String, Table, Text, UniqueConstraint, create_engine, text,
)

from app.config import DATABASE_URL

_is_sqlite = DATABASE_URL.startswith("sqlite")
engine = create_engine(
    DATABASE_URL, pool_pre_ping=not _is_sqlite, future=True,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)
metadata = MetaData()

STORES = Table(
    "stores", metadata,
    Column("store_id", String(50), primary_key=True),
    Column("store_name", String(200), nullable=False),
    Column("expected_open_time", String(5)),    # "HH:MM" local, optional
    Column("expected_close_time", String(5)),   # "HH:MM" local, optional
)

OPS = Table(
    "store_daily_operations", metadata,
    Column("operation_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), ForeignKey("stores.store_id"), nullable=False),
    Column("business_date", Date, nullable=False),
    Column("store_open_datetime", DateTime(timezone=True)),
    Column("store_close_datetime", DateTime(timezone=True)),
    Column("delivery_received", Boolean, nullable=False, server_default="0"),
    Column("theft_type", String(20), nullable=False, server_default="None"),
    Column("customer_purchase", Integer, nullable=False, server_default="0"),
    Column("customer_not_purchase", Integer, nullable=False, server_default="0"),
    Column("total_customer_visit", Integer, nullable=False, server_default="0"),
    UniqueConstraint("store_id", "business_date", name="uq_ops_store_date"),
)

SUMMARY = Table(
    "store_cashier_summary", metadata,
    Column("summary_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), ForeignKey("stores.store_id"), nullable=False),
    Column("business_date", Date, nullable=False),
    Column("cashiers_count_in_store", Integer, nullable=False, server_default="0"),
    Column("paperwork_count", Integer, nullable=False, server_default="0"),
    Column("counting_cash_count", Integer, nullable=False, server_default="0"),
    UniqueConstraint("store_id", "business_date", name="uq_summary_store_date"),
)

SHIFTS = Table(
    "cashier_shifts", metadata,
    Column("shift_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), ForeignKey("stores.store_id"), nullable=False),
    Column("cashier_id", String(50), nullable=False),
    Column("business_date", Date, nullable=False),
    Column("login_time", DateTime(timezone=True)),
    Column("logout_time", DateTime(timezone=True)),
    Column("paperwork_count", Integer, nullable=False, server_default="0"),
    Column("counting_cash_count", Integer, nullable=False, server_default="0"),
    UniqueConstraint("store_id", "cashier_id", "business_date", name="uq_shift_cashier_date"),
)

INCIDENTS = Table(
    "theft_incidents", metadata,
    Column("incident_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), ForeignKey("stores.store_id"), nullable=False),
    Column("incident_datetime", DateTime(timezone=True), nullable=False),
    Column("theft_type", String(20), nullable=False),
    Column("description", Text),
)

HOURLY = Table(
    "hourly_customer_flow", metadata,
    Column("flow_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), ForeignKey("stores.store_id"), nullable=False),
    Column("flow_datetime", DateTime(timezone=True), nullable=False),
    Column("customer_visits", Integer, nullable=False, server_default="0"),
    Column("customer_purchases", Integer, nullable=False, server_default="0"),
)

WHATSAPP_MAP = Table(
    "store_whatsapp_map", metadata,
    Column("store_id", String(50), primary_key=True),
    Column("whatsapp_group_id", String(200), nullable=False, unique=True),
    Column("group_name", String(200)),
)

ALERTS = Table(
    "alerts", metadata,
    Column("alert_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50)),
    Column("cashier_id", String(50)),
    Column("alert_type", String(50), nullable=False),
    Column("severity", String(20), nullable=False, server_default="medium"),
    Column("message", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

PREDICTIONS = Table(
    "predictions", metadata,
    Column("prediction_id", Integer, primary_key=True, autoincrement=True),
    Column("store_id", String(50), nullable=False),
    Column("cashier_id", String(50)),
    Column("prediction_date", Date, nullable=False),
    Column("target", String(50), nullable=False),
    Column("predicted_value", Float, nullable=False),
    Column("model_name", String(100)),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

MODEL_METRICS = Table(
    "model_metrics", metadata,
    Column("metric_id", Integer, primary_key=True, autoincrement=True),
    Column("target", String(50), nullable=False),
    Column("model_name", String(100), nullable=False),
    Column("metric_name", String(50), nullable=False),
    Column("metric_value", Float),
    Column("params", Text),
    Column("trained_at", DateTime(timezone=True), nullable=False),
)


def _ensure_columns() -> None:
    """Add columns that newer code expects but an older database lacks.

    create_all() never alters existing tables, so a PostgreSQL/MySQL database
    created by an earlier schema version (e.g. store_whatsapp_map without
    group_name) would crash at runtime. This adds any missing columns.
    """
    from sqlalchemy import inspect
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    missing = []
    for table in metadata.tables.values():
        if table.name not in existing:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in have:
                missing.append((table.name, col))
    if not missing:
        return
    with engine.begin() as conn:
        for table_name, col in missing:
            coltype = col.type.compile(dialect=engine.dialect)
            conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col.name} {coltype}"))
            print(f"[db] migrated: added column {table_name}.{col.name}")


def init_db() -> None:
    """Create all tables/indexes if they do not exist (idempotent),
    and add any columns missing from older databases."""
    metadata.create_all(engine)
    _ensure_columns()
    # Indexes (kept in code so SQLite/MySQL/Postgres all get them).
    Index("idx_ops_date", OPS.c.business_date)
    Index("idx_ops_store_date", OPS.c.store_id, OPS.c.business_date)
    Index("idx_shifts_cashier_date", SHIFTS.c.cashier_id, SHIFTS.c.business_date)
    Index("idx_incidents_store_time", INCIDENTS.c.store_id, INCIDENTS.c.incident_datetime)
    Index("idx_hourly_store_time", HOURLY.c.store_id, HOURLY.c.flow_datetime)
    metadata.create_all(engine, checkfirst=True)


def read_sql(query, params=None) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(query), conn, params=params or {})


def table_exists(name: str) -> bool:
    with engine.connect() as conn:
        if _is_sqlite:
            row = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name = :n"),
                {"n": name},
            ).fetchone()
        elif DATABASE_URL.startswith("mysql"):
            row = conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_name = :n"),
                {"n": name},
            ).fetchone()
        else:  # postgresql
            row = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE tablename = :n"),
                {"n": name},
            ).fetchone()
    return row is not None


def save_alerts(alerts, created_at=None) -> int:
    """Persist a batch of alert dicts (store_id, cashier_id, alert_type, severity, message)."""
    if not alerts:
        return 0
    created_at = created_at or datetime.now(timezone.utc)
    rows = [dict(a, created_at=created_at) for a in alerts]
    with engine.begin() as conn:
        conn.execute(ALERTS.insert(), rows)
    return len(rows)


def save_predictions(records, created_at=None) -> int:
    """Persist prediction dicts; replaces any previous run for same store/date/target."""
    if not records:
        return 0
    created_at = created_at or datetime.now(timezone.utc)
    rows = []
    for r in records:
        rows.append(dict(r, created_at=created_at))
    with engine.begin() as conn:
        for r in rows:  # portable replace (delete then insert)
            cashier_cond = (
                PREDICTIONS.c.cashier_id.is_(None) if not r.get("cashier_id")
                else PREDICTIONS.c.cashier_id == r["cashier_id"]
            )
            conn.execute(
                PREDICTIONS.delete().where(
                    (PREDICTIONS.c.store_id == r["store_id"])
                    & cashier_cond
                    & (PREDICTIONS.c.prediction_date == r["prediction_date"])
                    & (PREDICTIONS.c.target == r["target"])
                )
            )
        conn.execute(PREDICTIONS.insert(), rows)
    return len(rows)


def save_model_metrics(records, trained_at=None) -> int:
    if not records:
        return 0
    trained_at = trained_at or datetime.now(timezone.utc)
    rows = []
    for r in records:
        rows.append({
            "target": r["target"], "model_name": r["model_name"],
            "metric_name": r["metric_name"], "metric_value": r.get("metric_value"),
            "params": r.get("params"), "trained_at": trained_at,
        })
    with engine.begin() as conn:
        conn.execute(MODEL_METRICS.insert(), rows)
    return len(rows)
