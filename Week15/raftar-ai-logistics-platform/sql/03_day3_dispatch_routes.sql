-- ============================================================================
-- RaftarExpress AI Last-Mile Logistics Platform (Lahore)
-- Migration 03: Day 3 VRP Benchmarks, Route Stops & Pareto Trade-offs
-- ============================================================================

CREATE TABLE IF NOT EXISTS dispatch_benchmarks (
    benchmark_id        SERIAL PRIMARY KEY,
    scenario_name       VARCHAR(60) NOT NULL,
    method_name         VARCHAR(80) NOT NULL,
    vehicles_used       INTEGER NOT NULL,
    stops_served        INTEGER NOT NULL,
    total_road_km       REAL NOT NULL,
    total_time_mins     REAL NOT NULL,
    on_time_pct         REAL NOT NULL,
    km_reduction_pct    REAL NOT NULL,
    workload_gini       REAL NOT NULL DEFAULT 0.0,
    solve_ms            REAL NOT NULL DEFAULT 0.0,
    extra_json          JSONB,
    evaluated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (scenario_name, method_name)
);

CREATE TABLE IF NOT EXISTS dispatch_route_stops (
    stop_row_id         SERIAL PRIMARY KEY,
    run_tag             VARCHAR(60) NOT NULL,
    rider_id            VARCHAR(30) NOT NULL,
    stop_seq            SMALLINT NOT NULL,
    node_type           VARCHAR(20) NOT NULL,
    order_id            BIGINT,
    lat                 DOUBLE PRECISION NOT NULL,
    lon                 DOUBLE PRECISION NOT NULL,
    arrival_min         REAL NOT NULL,
    deadline_min        REAL NOT NULL,
    cumulative_kg       REAL NOT NULL,
    is_on_time          BOOLEAN NOT NULL,
    stop_geom           GEOGRAPHY(POINT, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dispatch_stops_run ON dispatch_route_stops (run_tag, rider_id, stop_seq);
CREATE INDEX IF NOT EXISTS idx_dispatch_stops_geom ON dispatch_route_stops USING GIST (stop_geom);
