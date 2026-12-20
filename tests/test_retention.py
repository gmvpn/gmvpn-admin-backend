from app.models import DailyUsageMetric
from app.retention import RETENTION_POLICIES


def test_retention_matches_contract_and_preserves_daily_aggregates():
    policies = {
        model.__tablename__: (column.key, days)
        for model, column, days in RETENTION_POLICIES
    }

    assert policies["ingestion_events"] == ("received_at", 90)
    assert policies["backend_metrics"] == ("captured_at", 90)
    assert policies["probe_heartbeat_history"] == ("sent_at", 30)
    assert policies["audit_logs"] == ("occurred_at", 90)
    assert DailyUsageMetric.__tablename__ not in policies
