from app.database import Base
import app.models  # noqa: F401


def test_all_registered_contract_and_auth_tables():
    expected = {
        "admin_users",
        "projects",
        "source_instances",
        "ingestion_events",
        "backend_metrics",
        "app_events",
        "probe_events",
        "github_metrics",
        "system_snapshots",
        "metric_definitions",
        "collector_runs",
        "schema_versions",
        "backend_run_history",
        "probe_batch_history",
        "probe_heartbeat_history",
        "subscription_snapshots",
        "workflow_run_history",
        "vpn_connection_history",
        "app_session_history",
        "daily_usage_metrics",
        "audit_logs",
        "admin_sessions",
        "api_credentials",
        "login_attempts",
    }
    assert expected == set(Base.metadata.tables)


def test_ingestion_event_has_idempotency_constraint():
    table = Base.metadata.tables["ingestion_events"]
    unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("source", "source_instance_id", "event_id") in unique_columns


def test_auth_credentials_store_hash_and_scope_not_raw_secret():
    table = Base.metadata.tables["api_credentials"]
    columns = set(table.columns.keys())
    assert {"token_hash", "token_prefix", "scopes", "revoked_at", "expires_at"} <= columns
    assert "token" not in columns


def test_admin_sessions_store_refresh_token_hash_only():
    table = Base.metadata.tables["admin_sessions"]
    columns = set(table.columns.keys())
    assert "refresh_token_hash" in columns
    assert "refresh_token" not in columns
