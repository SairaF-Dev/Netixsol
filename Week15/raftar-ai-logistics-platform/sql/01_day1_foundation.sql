-- ============================================================================
-- RaftarExpress AI Last-Mile Logistics Platform (Lahore)
-- Migration 01: Day 1 Geospatial Foundation, Address Eval & Synthetic Orders
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS postgis;

-- 1. Fulfillment Hubs / Dark Stores across Lahore
CREATE TABLE IF NOT EXISTS hubs (
    hub_id              VARCHAR(20) PRIMARY KEY,
    name                VARCHAR(100) NOT NULL,
    zone                VARCHAR(80) NOT NULL,
    lat                 DOUBLE PRECISION NOT NULL,
    lon                 DOUBLE PRECISION NOT NULL,
    h3_res7             VARCHAR(20) NOT NULL,
    h3_res8             VARCHAR(20) NOT NULL,
    h3_res9             VARCHAR(20) NOT NULL,
    capacity_orders_hr  INTEGER NOT NULL,
    geom                GEOGRAPHY(POINT, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hubs_geom ON hubs USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_hubs_h3_res8 ON hubs (h3_res8);

-- 2. Fleet of 800 Riders
CREATE TABLE IF NOT EXISTS riders (
    rider_id            VARCHAR(20) PRIMARY KEY,
    home_hub_id         VARCHAR(20) NOT NULL REFERENCES hubs(hub_id),
    vehicle_type        VARCHAR(30) NOT NULL,
    experience_tier     VARCHAR(20) NOT NULL,
    shift_pattern       VARCHAR(30) NOT NULL,
    base_lat            DOUBLE PRECISION NOT NULL,
    base_lon            DOUBLE PRECISION NOT NULL,
    h3_res7             VARCHAR(20) NOT NULL,
    h3_res8             VARCHAR(20) NOT NULL,
    h3_res9             VARCHAR(20) NOT NULL,
    geom                GEOGRAPHY(POINT, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_riders_geom ON riders USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_riders_hub ON riders (home_hub_id);
CREATE INDEX IF NOT EXISTS idx_riders_h3_res8 ON riders (h3_res8);

-- 3. Daily Rider Shift & Utilization Metrics (60 days x active riders)
CREATE TABLE IF NOT EXISTS rider_daily_metrics (
    metric_date         DATE NOT NULL,
    rider_id            VARCHAR(20) NOT NULL REFERENCES riders(rider_id),
    hub_id              VARCHAR(20) NOT NULL REFERENCES hubs(hub_id),
    shift_pattern       VARCHAR(30) NOT NULL,
    shift_hours         REAL NOT NULL,
    orders_completed    INTEGER NOT NULL,
    active_delivery_mins REAL NOT NULL,
    deadhead_mins       REAL NOT NULL,
    idle_mins           REAL NOT NULL,
    utilization_pct     REAL NOT NULL,
    is_rain_day         BOOLEAN NOT NULL DEFAULT FALSE,
    is_ramadan          BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (metric_date, rider_id)
);

CREATE INDEX IF NOT EXISTS idx_rider_metrics_date ON rider_daily_metrics (metric_date);
CREATE INDEX IF NOT EXISTS idx_rider_metrics_hub ON rider_daily_metrics (hub_id);

-- 4. 60-Day Last-Mile Orders (~1.5M rows at full scale)
CREATE TABLE IF NOT EXISTS orders (
    order_id                BIGINT PRIMARY KEY,
    created_at              TIMESTAMP NOT NULL,
    order_date              DATE NOT NULL,
    order_hour              SMALLINT NOT NULL,
    hub_id                  VARCHAR(20) NOT NULL REFERENCES hubs(hub_id),
    rider_id                VARCHAR(20) NOT NULL REFERENCES riders(rider_id),
    area_name               VARCHAR(80) NOT NULL,
    pickup_lat              DOUBLE PRECISION NOT NULL,
    pickup_lon              DOUBLE PRECISION NOT NULL,
    dropoff_lat             DOUBLE PRECISION NOT NULL,
    dropoff_lon             DOUBLE PRECISION NOT NULL,
    h3_res7                 VARCHAR(20) NOT NULL,
    h3_res8                 VARCHAR(20) NOT NULL,
    h3_res9                 VARCHAR(20) NOT NULL,
    straight_line_km        REAL NOT NULL,
    road_distance_km        REAL NOT NULL,
    circuity_ratio          REAL NOT NULL,
    traffic_multiplier      REAL NOT NULL,
    prep_wait_mins          REAL NOT NULL,
    promised_eta_mins       REAL NOT NULL,
    actual_delivery_mins    REAL NOT NULL,
    eta_error_mins          REAL NOT NULL,
    is_late                 BOOLEAN NOT NULL,
    payment_method          VARCHAR(15) NOT NULL,
    order_value_pkr         INTEGER NOT NULL,
    address_confidence      REAL NOT NULL,
    is_cod_refused          BOOLEAN NOT NULL,
    weather_condition       VARCHAR(20) NOT NULL,
    is_ramadan              BOOLEAN NOT NULL,
    is_sale_day             BOOLEAN NOT NULL,
    dropoff_geom            GEOGRAPHY(POINT, 4326) NOT NULL
);

-- Note: Heavy indexes on `orders` can also be built/refreshed post-COPY for maximum bulk load speed.
CREATE INDEX IF NOT EXISTS idx_orders_date ON orders (order_date);
CREATE INDEX IF NOT EXISTS idx_orders_hour ON orders (order_hour);
CREATE INDEX IF NOT EXISTS idx_orders_h3_res8 ON orders (h3_res8);
CREATE INDEX IF NOT EXISTS idx_orders_area ON orders (area_name);
CREATE INDEX IF NOT EXISTS idx_orders_hub ON orders (hub_id);
CREATE INDEX IF NOT EXISTS idx_orders_late_refused ON orders (is_late, is_cod_refused);
CREATE INDEX IF NOT EXISTS idx_orders_dropoff_geom ON orders USING GIST (dropoff_geom);

-- 5. Task 3: 200 Labeled Lahore Address Benchmark & Evaluation Results
CREATE TABLE IF NOT EXISTS address_eval_results (
    address_id              INTEGER PRIMARY KEY,
    raw_address             TEXT NOT NULL,
    normalized_address      TEXT NOT NULL,
    parsed_house            VARCHAR(100),
    parsed_street           VARCHAR(150),
    parsed_block            VARCHAR(100),
    parsed_area             VARCHAR(120),
    parsed_landmark         VARCHAR(200),
    true_area               VARCHAR(120) NOT NULL,
    true_lat                DOUBLE PRECISION NOT NULL,
    true_lon                DOUBLE PRECISION NOT NULL,
    pred_lat                DOUBLE PRECISION NOT NULL,
    pred_lon                DOUBLE PRECISION NOT NULL,
    geocode_source          VARCHAR(60) NOT NULL,
    confidence_score        REAL NOT NULL,
    error_meters            REAL NOT NULL,
    within_100m             BOOLEAN NOT NULL,
    true_geom               GEOGRAPHY(POINT, 4326) NOT NULL,
    pred_geom               GEOGRAPHY(POINT, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addr_eval_true_geom ON address_eval_results USING GIST (true_geom);
