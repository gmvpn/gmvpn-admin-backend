"""Contract-driven retention for raw Admin data.

Run once per day from a trusted deployment scheduler:
    python -m app.retention
Use --dry-run to inspect eligible row counts without deleting anything.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    AppEvent,
    AppSessionHistory,
    AuditLog,
    BackendMetric,
    BackendRunHistory,
    CollectorRun,
    GithubMetric,
    IngestionEvent,
    LoginAttempt,
    ProbeBatchHistory,
    ProbeEvent,
    ProbeHeartbeatHistory,
    SubscriptionSnapshot,
    SystemSnapshot,
    VpnConnectionHistory,
    WorkflowRunHistory,
)


# DailyUsageMetric is deliberately absent: contract section 6.3 requires
# aggregated daily metrics to survive raw-data retention.
RETENTION_POLICIES = (
    (IngestionEvent, IngestionEvent.received_at, 90),
    (BackendMetric, BackendMetric.captured_at, 90),
    (AppEvent, AppEvent.occurred_at, 90),
    (ProbeEvent, ProbeEvent.occurred_at, 90),
    (GithubMetric, GithubMetric.captured_at, 90),
    (SystemSnapshot, SystemSnapshot.captured_at, 90),
    (CollectorRun, CollectorRun.started_at, 90),
    (BackendRunHistory, BackendRunHistory.started_at, 90),
    (ProbeBatchHistory, ProbeBatchHistory.started_at, 90),
    (ProbeHeartbeatHistory, ProbeHeartbeatHistory.sent_at, 30),
    (SubscriptionSnapshot, SubscriptionSnapshot.captured_at, 90),
    (WorkflowRunHistory, WorkflowRunHistory.started_at, 90),
    (VpnConnectionHistory, VpnConnectionHistory.occurred_at, 90),
    (AppSessionHistory, AppSessionHistory.started_at, 90),
    (AuditLog, AuditLog.occurred_at, 90),
)


def prune_expired_data(
    db: Session,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    reference_time = now or datetime.now(timezone.utc)
    if reference_time.tzinfo is None or reference_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    counts: dict[str, int] = {}
    try:
        for model, timestamp_column, retention_days in RETENTION_POLICIES:
            cutoff = reference_time - timedelta(days=retention_days)
            if dry_run:
                count = db.scalar(
                    select(func.count()).select_from(model).where(timestamp_column < cutoff)
                )
                counts[model.__tablename__] = int(count or 0)
            else:
                result = db.execute(delete(model).where(timestamp_column < cutoff))
                counts[model.__tablename__] = max(result.rowcount or 0, 0)

        login_cutoff = reference_time - timedelta(days=1)
        if dry_run:
            count = db.scalar(
                select(func.count())
                .select_from(LoginAttempt)
                .where(LoginAttempt.window_started_at < login_cutoff)
            )
            counts[LoginAttempt.__tablename__] = int(count or 0)
        else:
            result = db.execute(
                delete(LoginAttempt).where(LoginAttempt.window_started_at < login_cutoff)
            )
            counts[LoginAttempt.__tablename__] = max(result.rowcount or 0, 0)

        if dry_run:
            db.rollback()
        else:
            db.commit()
        return counts
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply GMVPN Admin data-retention policies.")
    parser.add_argument("--dry-run", action="store_true", help="Report eligible rows without deleting.")
    args = parser.parse_args()

    with SessionLocal() as db:
        counts = prune_expired_data(db, dry_run=args.dry_run)

    print(json.dumps({"dry_run": args.dry_run, "deleted_or_eligible_rows": counts}, sort_keys=True))


if __name__ == "__main__":
    main()
