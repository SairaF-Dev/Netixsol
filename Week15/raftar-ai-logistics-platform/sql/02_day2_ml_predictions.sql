-- ============================================================================
-- RaftarExpress AI Last-Mile Logistics Platform (Lahore)
-- Migration 02: Day 2 ML Model Registry, 24h H3 Demand Forecasts & COD Risk
-- ============================================================================

-- 1. Central Model Evaluation Registry (tracks Day 2+ model benchmarks)
CREATE TABLE IF NOT EXISTS ml_model_metrics (
    metric_id       SERIAL PRIMARY KEY,
    day_tag         VARCHAR(15) NOT NULL DEFAULT 'day2',
    task_name       VARCHAR(50) NOT NULL,
    model_name      VARCHAR(80) NOT NULL,
    metrics_json    JSONB NOT NULL,
    evaluated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (day_tag, task_name, model_name)
);

-- 2. 24-Hour Ahead H3 Hexagon Hourly Demand Forecasts
CREATE TABLE IF NOT EXISTS h3_demand_forecasts_24h (
    forecast_origin     TIMESTAMP NOT NULL,
    target_timestamp    TIMESTAMP NOT NULL,
    h3_res8             VARCHAR(20) NOT NULL,
    horizon_hr          SMALLINT NOT NULL,
    actual_orders       INTEGER NOT NULL,
    seasonal_naive_pred REAL NOT NULL,
    lgbm_pred           REAL NOT NULL,
    is_ramadan          BOOLEAN NOT NULL,
    is_sale_day         BOOLEAN NOT NULL,
    is_rain             BOOLEAN NOT NULL,
    PRIMARY KEY (forecast_origin, target_timestamp, h3_res8)
);

CREATE INDEX IF NOT EXISTS idx_h3_forecast_target ON h3_demand_forecasts_24h (target_timestamp);
CREATE INDEX IF NOT EXISTS idx_h3_forecast_cell ON h3_demand_forecasts_24h (h3_res8);

-- 3. COD Failed-Delivery Risk Predictions & Actionable Tiers (Test Split)
CREATE TABLE IF NOT EXISTS cod_risk_predictions (
    order_id                BIGINT PRIMARY KEY REFERENCES orders(order_id),
    order_date              DATE NOT NULL,
    hub_id                  VARCHAR(20) NOT NULL,
    area_name               VARCHAR(80) NOT NULL,
    order_value_pkr         INTEGER NOT NULL,
    address_confidence      REAL NOT NULL,
    eta_p50_mins            REAL NOT NULL,
    eta_p90_mins            REAL NOT NULL,
    customer_eta_range      VARCHAR(40) NOT NULL,
    refusal_probability     REAL NOT NULL,
    risk_tier               VARCHAR(20) NOT NULL,
    recommended_action      VARCHAR(120) NOT NULL,
    actual_is_cod_refused   BOOLEAN NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cod_risk_tier ON cod_risk_predictions (risk_tier);
CREATE INDEX IF NOT EXISTS idx_cod_risk_prob ON cod_risk_predictions (refusal_probability DESC);
