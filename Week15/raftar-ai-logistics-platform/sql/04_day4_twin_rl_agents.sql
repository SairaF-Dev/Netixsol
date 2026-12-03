-- Day 4: Digital Twin Policy Benchmarks, RL Repositioning & Grounded Agent Audit Tables

CREATE TABLE IF NOT EXISTS twin_policy_benchmarks (
    id SERIAL PRIMARY KEY,
    policy_name VARCHAR(64) NOT NULL,
    sim_date DATE NOT NULL,
    regime_label VARCHAR(48) NOT NULL,
    orders_total INTEGER NOT NULL,
    delivered_count INTEGER NOT NULL,
    canceled_count INTEGER NOT NULL,
    failed_cod_count INTEGER NOT NULL,
    on_time_pct DOUBLE PRECISION NOT NULL,
    km_per_order DOUBLE PRECISION NOT NULL,
    utilization_pct DOUBLE PRECISION NOT NULL,
    cost_per_order_pkr DOUBLE PRECISION NOT NULL,
    evaluated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (policy_name, sim_date)
);

CREATE TABLE IF NOT EXISTS rl_repositioning_eval (
    id SERIAL PRIMARY KEY,
    policy_name VARCHAR(64) NOT NULL,
    regime VARCHAR(48) NOT NULL,
    mean_episode_reward DOUBLE PRECISION NOT NULL,
    on_time_pct DOUBLE PRECISION NOT NULL,
    avg_wait_mins DOUBLE PRECISION NOT NULL,
    reposition_km_per_day DOUBLE PRECISION NOT NULL,
    total_cost_pkr DOUBLE PRECISION NOT NULL,
    evaluated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (policy_name, regime)
);

CREATE TABLE IF NOT EXISTS agent_action_audit (
    audit_id SERIAL PRIMARY KEY,
    order_id BIGINT,
    tool_name VARCHAR(64) NOT NULL,
    user_query TEXT NOT NULL,
    tool_result_json JSONB NOT NULL,
    agent_reply TEXT NOT NULL,
    hallucination_check_passed BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ops_daily_summaries (
    summary_date DATE PRIMARY KEY,
    headline_kpis_json JSONB NOT NULL,
    hub_diagnostics_json JSONB NOT NULL,
    summary_markdown TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
