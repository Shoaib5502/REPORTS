-- PostgreSQL schema for Store Analytics Automation (production target).
-- Equivalent MySQL DDL: sql/schema_mysql.sql. The app also creates these
-- tables via SQLAlchemy (app/db.py) so SQLite works for demos without Docker.

CREATE TABLE IF NOT EXISTS stores (
  store_id            VARCHAR(50) PRIMARY KEY,
  store_name          VARCHAR(200) NOT NULL,
  expected_open_time  VARCHAR(5),          -- 'HH:MM' local time, optional
  expected_close_time VARCHAR(5)           -- 'HH:MM' local time, optional
);

-- Source table 1: one row per store per day
CREATE TABLE IF NOT EXISTS store_daily_operations (
  operation_id         BIGSERIAL PRIMARY KEY,
  store_id             VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  business_date        DATE NOT NULL,
  store_open_datetime  TIMESTAMPTZ,
  store_close_datetime TIMESTAMPTZ,
  delivery_received    BOOLEAN NOT NULL DEFAULT FALSE,
  theft_type           VARCHAR(20) NOT NULL DEFAULT 'None'
                         CHECK (theft_type IN ('customer','cashier','crime','fight','None')),
  customer_purchase     INTEGER NOT NULL DEFAULT 0 CHECK (customer_purchase >= 0),
  customer_not_purchase INTEGER NOT NULL DEFAULT 0 CHECK (customer_not_purchase >= 0),
  total_customer_visit  INTEGER NOT NULL DEFAULT 0 CHECK (total_customer_visit >= 0),
  UNIQUE (store_id, business_date)
);

-- Source table 2: store/day cashier aggregates
CREATE TABLE IF NOT EXISTS store_cashier_summary (
  summary_id             BIGSERIAL PRIMARY KEY,
  store_id               VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  business_date          DATE NOT NULL,
  cashiers_count_in_store INTEGER NOT NULL DEFAULT 0 CHECK (cashiers_count_in_store >= 0),
  paperwork_count        INTEGER NOT NULL DEFAULT 0 CHECK (paperwork_count >= 0),
  counting_cash_count    INTEGER NOT NULL DEFAULT 0 CHECK (counting_cash_count >= 0),
  UNIQUE (store_id, business_date)
);

-- Source table 3: one row per cashier per day
CREATE TABLE IF NOT EXISTS cashier_shifts (
  shift_id          BIGSERIAL PRIMARY KEY,
  store_id          VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  cashier_id        VARCHAR(50) NOT NULL,
  business_date     DATE NOT NULL,
  login_time        TIMESTAMPTZ,
  logout_time       TIMESTAMPTZ,
  paperwork_count   INTEGER NOT NULL DEFAULT 0 CHECK (paperwork_count >= 0),
  counting_cash_count INTEGER NOT NULL DEFAULT 0 CHECK (counting_cash_count >= 0),
  UNIQUE (store_id, cashier_id, business_date)
);

-- Source table 4: timestamped theft events
CREATE TABLE IF NOT EXISTS theft_incidents (
  incident_id       BIGSERIAL PRIMARY KEY,
  store_id          VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  incident_datetime TIMESTAMPTZ NOT NULL,
  theft_type        VARCHAR(20) NOT NULL
                      CHECK (theft_type IN ('customer','cashier','crime','fight')),
  description       TEXT
);

-- OPTIONAL: hourly customer flow if your POS/people-counter provides it.
-- If this table is empty, reports use daily visits-per-open-hour instead.
CREATE TABLE IF NOT EXISTS hourly_customer_flow (
  flow_id             BIGSERIAL PRIMARY KEY,
  store_id            VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  flow_datetime       TIMESTAMPTZ NOT NULL,
  customer_visits     INTEGER NOT NULL DEFAULT 0 CHECK (customer_visits >= 0),
  customer_purchases  INTEGER NOT NULL DEFAULT 0 CHECK (customer_purchases >= 0)
);

-- store_id -> WhatsApp group mapping ('HQ' row = company report destination)
CREATE TABLE IF NOT EXISTS store_whatsapp_map (
  store_id          VARCHAR(50) PRIMARY KEY,
  whatsapp_group_id VARCHAR(200) NOT NULL UNIQUE,
  group_name        VARCHAR(200)
);

-- Generated alerts / predictions / model metrics (written by the app)
CREATE TABLE IF NOT EXISTS alerts (
  alert_id    BIGSERIAL PRIMARY KEY,
  store_id    VARCHAR(50),
  cashier_id  VARCHAR(50),
  alert_type  VARCHAR(50) NOT NULL,
  severity    VARCHAR(20) NOT NULL DEFAULT 'medium',
  message     TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions (
  prediction_id    BIGSERIAL PRIMARY KEY,
  store_id         VARCHAR(50) NOT NULL,
  prediction_date  DATE NOT NULL,
  target           VARCHAR(50) NOT NULL,
  predicted_value  DOUBLE PRECISION NOT NULL,
  model_name       VARCHAR(100),
  created_at       TIMESTAMPTZ NOT NULL,
  UNIQUE (store_id, prediction_date, target)
);

CREATE TABLE IF NOT EXISTS model_metrics (
  metric_id     BIGSERIAL PRIMARY KEY,
  target        VARCHAR(50) NOT NULL,
  model_name    VARCHAR(100) NOT NULL,
  metric_name   VARCHAR(50) NOT NULL,
  metric_value  DOUBLE PRECISION,
  params        TEXT,
  trained_at    TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ops_date            ON store_daily_operations(business_date);
CREATE INDEX IF NOT EXISTS idx_ops_store_date      ON store_daily_operations(store_id, business_date);
CREATE INDEX IF NOT EXISTS idx_shifts_cashier_date ON cashier_shifts(cashier_id, business_date);
CREATE INDEX IF NOT EXISTS idx_shifts_store_date   ON cashier_shifts(store_id, business_date);
CREATE INDEX IF NOT EXISTS idx_incidents_store_time ON theft_incidents(store_id, incident_datetime);
CREATE INDEX IF NOT EXISTS idx_hourly_store_time   ON hourly_customer_flow(store_id, flow_datetime);
