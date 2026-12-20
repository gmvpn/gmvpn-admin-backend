from app.database import Base
import app.models  # noqa: F401


def test_core_contract_tables_are_registered():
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
    }
    assert expected.issubset(set(Base.metadata.tables))


def test_ingestion_event_has_idempotency_constraint():
    table = Base.metadata.tables["ingestion_events"]
    unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("source", "source_instance_id", "event_id") in unique_columns
