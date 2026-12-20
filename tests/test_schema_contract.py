from app.models import Base, IngestionEvent


def test_contract_core_tables_exist():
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
    }
    assert expected.issubset(set(Base.metadata.tables))


def test_ingestion_event_has_contract_idempotency_constraint():
    constraints = {
        tuple(column.name for column in constraint.columns)
        for constraint in IngestionEvent.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("source", "source_instance_id", "event_id") in constraints


def test_event_envelope_persists_required_timestamps_and_payload():
    columns = set(IngestionEvent.__table__.columns.keys())
    assert {"event_id", "schema_version", "source", "source_instance_id",
            "event_type", "occurred_at", "sent_at", "received_at",
            "sequence_number", "correlation_id", "session_id",
            "payload_json", "metadata_json"}.issubset(columns)
