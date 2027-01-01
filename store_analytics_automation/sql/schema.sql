CREATE TABLE IF NOT EXISTS stores (
  store_id VARCHAR(50) PRIMARY KEY, store_name VARCHAR(200) NOT NULL
);
CREATE TABLE IF NOT EXISTS store_daily_operations (
  operation_id BIGSERIAL PRIMARY KEY,
  store_id VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  business_date DATE NOT NULL, store_open_datetime TIMESTAMPTZ, store_close_datetime TIMESTAMPTZ,
  delivery_received BOOLEAN NOT NULL DEFAULT FALSE,
  theft_type VARCHAR(20) NOT NULL DEFAULT 'None'
    CHECK (theft_type IN ('customer','cashier','crime','fight','None')),
  customer_purchase INTEGER NOT NULL DEFAULT 0 CHECK (customer_purchase >= 0),
  customer_not_purchase INTEGER NOT NULL DEFAULT 0 CHECK (customer_not_purchase >= 0),
  total_customer_visit INTEGER NOT NULL DEFAULT 0 CHECK (total_customer_visit >= 0),
  UNIQUE(store_id,business_date)
);
CREATE TABLE IF NOT EXISTS store_cashier_summary (
  summary_id BIGSERIAL PRIMARY KEY, store_id VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  business_date DATE NOT NULL, cashiers_count_in_store INTEGER NOT NULL DEFAULT 0,
  paperwork_count INTEGER NOT NULL DEFAULT 0, counting_cash_count INTEGER NOT NULL DEFAULT 0,
  UNIQUE(store_id,business_date)
);
CREATE TABLE IF NOT EXISTS cashier_shifts (
  shift_id BIGSERIAL PRIMARY KEY, store_id VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  cashier_id VARCHAR(50) NOT NULL, business_date DATE NOT NULL,
  login_time TIMESTAMPTZ, logout_time TIMESTAMPTZ,
  paperwork_count INTEGER NOT NULL DEFAULT 0, counting_cash_count INTEGER NOT NULL DEFAULT 0,
  UNIQUE(store_id,cashier_id,business_date)
);
CREATE TABLE IF NOT EXISTS theft_incidents (
  incident_id BIGSERIAL PRIMARY KEY, store_id VARCHAR(50) NOT NULL REFERENCES stores(store_id),
  incident_datetime TIMESTAMPTZ NOT NULL,
  theft_type VARCHAR(20) NOT NULL CHECK (theft_type IN ('customer','cashier','crime','fight')),
  description TEXT
);
CREATE TABLE IF NOT EXISTS store_whatsapp_map (
  store_id VARCHAR(50) PRIMARY KEY REFERENCES stores(store_id),
  whatsapp_group_id VARCHAR(200) NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_ops_date ON store_daily_operations(business_date);
CREATE INDEX IF NOT EXISTS idx_ops_store_date ON store_daily_operations(store_id,business_date);
CREATE INDEX IF NOT EXISTS idx_shifts_cashier_date ON cashier_shifts(cashier_id,business_date);
CREATE INDEX IF NOT EXISTS idx_incidents_store_time ON theft_incidents(store_id,incident_datetime);
