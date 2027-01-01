-- MySQL 8 equivalent of sql/schema.sql (use ONE of the two dialects).
-- Note: older MySQL ignores CHECK constraints; the app validates values in ETL.

CREATE TABLE IF NOT EXISTS stores (
  store_id            VARCHAR(50) PRIMARY KEY,
  store_name          VARCHAR(200) NOT NULL,
  expected_open_time  VARCHAR(5),
  expected_close_time VARCHAR(5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS store_daily_operations (
  operation_id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id             VARCHAR(50) NOT NULL,
  business_date        DATE NOT NULL,
  store_open_datetime  DATETIME,
  store_close_datetime DATETIME,
  delivery_received    TINYINT(1) NOT NULL DEFAULT 0,
  theft_type           VARCHAR(20) NOT NULL DEFAULT 'None',
  customer_purchase     INT NOT NULL DEFAULT 0,
  customer_not_purchase INT NOT NULL DEFAULT 0,
  total_customer_visit  INT NOT NULL DEFAULT 0,
  UNIQUE KEY uq_ops_store_date (store_id, business_date),
  CONSTRAINT fk_ops_store FOREIGN KEY (store_id) REFERENCES stores(store_id),
  KEY idx_ops_date (business_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS store_cashier_summary (
  summary_id             BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id               VARCHAR(50) NOT NULL,
  business_date          DATE NOT NULL,
  cashiers_count_in_store INT NOT NULL DEFAULT 0,
  paperwork_count        INT NOT NULL DEFAULT 0,
  counting_cash_count    INT NOT NULL DEFAULT 0,
  UNIQUE KEY uq_summary_store_date (store_id, business_date),
  CONSTRAINT fk_summary_store FOREIGN KEY (store_id) REFERENCES stores(store_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS cashier_shifts (
  shift_id          BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id          VARCHAR(50) NOT NULL,
  cashier_id        VARCHAR(50) NOT NULL,
  business_date     DATE NOT NULL,
  login_time        DATETIME,
  logout_time       DATETIME,
  paperwork_count   INT NOT NULL DEFAULT 0,
  counting_cash_count INT NOT NULL DEFAULT 0,
  UNIQUE KEY uq_shift_cashier_date (store_id, cashier_id, business_date),
  CONSTRAINT fk_shifts_store FOREIGN KEY (store_id) REFERENCES stores(store_id),
  KEY idx_shifts_cashier_date (cashier_id, business_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS theft_incidents (
  incident_id       BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id          VARCHAR(50) NOT NULL,
  incident_datetime DATETIME NOT NULL,
  theft_type        VARCHAR(20) NOT NULL,
  description       TEXT,
  CONSTRAINT fk_incidents_store FOREIGN KEY (store_id) REFERENCES stores(store_id),
  KEY idx_incidents_store_time (store_id, incident_datetime)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS hourly_customer_flow (
  flow_id             BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id            VARCHAR(50) NOT NULL,
  flow_datetime       DATETIME NOT NULL,
  customer_visits     INT NOT NULL DEFAULT 0,
  customer_purchases  INT NOT NULL DEFAULT 0,
  CONSTRAINT fk_hourly_store FOREIGN KEY (store_id) REFERENCES stores(store_id),
  KEY idx_hourly_store_time (store_id, flow_datetime)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS store_whatsapp_map (
  store_id          VARCHAR(50) PRIMARY KEY,
  whatsapp_group_id VARCHAR(200) NOT NULL UNIQUE,
  group_name        VARCHAR(200)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS alerts (
  alert_id    BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id    VARCHAR(50),
  cashier_id  VARCHAR(50),
  alert_type  VARCHAR(50) NOT NULL,
  severity    VARCHAR(20) NOT NULL DEFAULT 'medium',
  message     TEXT NOT NULL,
  created_at  DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS predictions (
  prediction_id    BIGINT AUTO_INCREMENT PRIMARY KEY,
  store_id         VARCHAR(50) NOT NULL,
  prediction_date  DATE NOT NULL,
  target           VARCHAR(50) NOT NULL,
  predicted_value  DOUBLE NOT NULL,
  model_name       VARCHAR(100),
  created_at       DATETIME NOT NULL,
  UNIQUE KEY uq_pred (store_id, prediction_date, target)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS model_metrics (
  metric_id     BIGINT AUTO_INCREMENT PRIMARY KEY,
  target        VARCHAR(50) NOT NULL,
  model_name    VARCHAR(100) NOT NULL,
  metric_name   VARCHAR(50) NOT NULL,
  metric_value  DOUBLE,
  params        TEXT,
  trained_at    DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
