from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    AdminUser,
    AppEvent,
    AppSessionHistory,
    BackendMetric,
    BackendRunHistory,
    CollectorRun,
    DailyUsageMetric,
    GithubMetric,
    IngestionEvent,
    MetricDefinition,
    ProbeBatchHistory,
    ProbeEvent,
    ProbeHeartbeatHistory,
    Project,
    SourceInstance,
    SubscriptionSnapshot,
    SystemSnapshot,
    VpnConnectionHistory,
    WorkflowRunHistory,
)
from app.security import get_current_admin

router = APIRouter(prefix="/api/v1", tags=["read-only query"])
MAX_PAGE_SIZE = 200
SOURCE_FRESHNESS_SECONDS = {
    "backend": 600,
    "probe": 1800,
    "goatvpn": 3600,
    "github": 1800,
    "subscription": 3600,
    "telegram_scraper": 3600,
    "engine": 3600,
}


def _iso(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _iso(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_iso(v) for v in value]
    return value


def _model_dict(row: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: _iso(getattr(row, field, None)) for field in fields}


def _event_dict(row: IngestionEvent) -> dict[str, Any]:
    return {
        "event_id": str(row.event_id),
        "source": row.source,
        "source_instance_id": row.source_instance_id,
        "event_type": row.event_type,
        "occurred_at": _iso(row.occurred_at),
        "sent_at": _iso(row.sent_at),
        "received_at": _iso(row.received_at),
        "sequence_number": row.sequence_number,
        "correlation_id": _iso(row.correlation_id),
        "session_id": _iso(row.session_id),
        "payload": _iso(row.payload_json or {}),
        "metadata": _iso(row.metadata_json or {}),
        "processing_status": row.processing_status,
    }


def _page(limit: int, offset: int) -> tuple[int, int]:
    return min(max(limit, 1), MAX_PAGE_SIZE), max(offset, 0)


def _records(
    db: Session,
    model: Any,
    timestamp_column: Any,
    *,
    limit: int,
    offset: int,
    from_: datetime | None = None,
    to: datetime | None = None,
    status: str | None = None,
    extra_filters: tuple[Any, ...] = (),
    fields: tuple[str, ...],
) -> dict[str, Any]:
    limit, offset = _page(limit, offset)
    stmt = select(model)
    count_stmt = select(func.count()).select_from(model)
    filters = list(extra_filters)
    if from_ is not None:
        filters.append(timestamp_column >= from_)
    if to is not None:
        filters.append(timestamp_column <= to)
    if status is not None and hasattr(model, "status"):
        filters.append(model.status == status)
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    rows = db.scalars(stmt.order_by(timestamp_column.desc().nullslast()).offset(offset).limit(limit)).all()
    return {
        "items": [_model_dict(row, fields) for row in rows],
        "total": int(db.scalar(count_stmt) or 0),
        "limit": limit,
        "offset": offset,
        "status": "available" if rows else "not_implemented",
    }


def _event_records(
    db: Session,
    source: str,
    *,
    limit: int,
    offset: int,
    from_: datetime | None = None,
    to: datetime | None = None,
    event_type: str | None = None,
) -> dict[str, Any]:
    limit, offset = _page(limit, offset)
    filters = [IngestionEvent.source == source]
    if from_ is not None:
        filters.append(IngestionEvent.occurred_at >= from_)
    if to is not None:
        filters.append(IngestionEvent.occurred_at <= to)
    if event_type:
        filters.append(IngestionEvent.event_type == event_type)
    rows = db.scalars(
        select(IngestionEvent).where(*filters)
        .order_by(IngestionEvent.received_at.desc())
        .offset(offset).limit(limit)
    ).all()
    total = db.scalar(select(func.count()).select_from(IngestionEvent).where(*filters)) or 0
    return {
        "items": [_event_dict(row) for row in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
        "status": "available" if rows else "not_implemented",
    }


def _latest_source_time(db: Session, source: str) -> datetime | None:
    if source in {"goatvpn", "probe", "telegram_scraper", "engine"}:
        return db.scalar(select(func.max(IngestionEvent.received_at)).where(IngestionEvent.source == source))
    if source == "backend":
        return db.scalar(select(func.max(BackendMetric.captured_at)))
    if source == "github":
        return db.scalar(select(func.max(GithubMetric.captured_at)))
    if source == "subscription":
        return db.scalar(select(func.max(SubscriptionSnapshot.captured_at)))
    return None


def _source_health(db: Session, source: str, now: datetime) -> dict[str, Any]:
    latest = _latest_source_time(db, source)
    if latest is None:
        return {"source": source, "status": "UNKNOWN", "last_received_at": None, "age_seconds": None}
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    age = max(int((now - latest).total_seconds()), 0)
    threshold = SOURCE_FRESHNESS_SECONDS.get(source, 3600)
    state = "HEALTHY" if age <= threshold else ("DEGRADED" if age <= threshold * 3 else "OFFLINE")
    return {"source": source, "status": state, "last_received_at": latest.isoformat(), "age_seconds": age}


def _metric(db: Session, key: str, *, source: str, unit: str | None = None) -> dict[str, Any]:
    definition = db.scalar(select(MetricDefinition).where(MetricDefinition.metric_key == key))
    value = None
    updated_at = None
    actual_unit = unit
    status = definition.availability_status if definition else "not_implemented"
    if source == "github":
        row = db.scalar(select(GithubMetric).where(GithubMetric.metric_name == key).order_by(GithubMetric.captured_at.desc()).limit(1))
        if row is not None:
            value, updated_at, actual_unit, status = row.metric_value, row.captured_at, actual_unit, "available"
    elif source == "subscription":
        row = db.scalar(select(SubscriptionSnapshot).order_by(SubscriptionSnapshot.captured_at.desc()).limit(1))
        if row is not None and key == "subscription_total_published":
            value, updated_at, status = row.total_configs, row.captured_at, "available"
    elif source == "installations":
        value = _count(db, SourceInstance, SourceInstance.instance_type == "goatvpn")
        updated_at = db.scalar(select(func.max(SourceInstance.last_seen_at)).where(SourceInstance.instance_type == "goatvpn"))
        status = "available" if value > 0 else "requires_source_change"
    elif source == "probe":
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
        latest_per_probe = select(
            ProbeHeartbeatHistory.probe_id,
            func.max(ProbeHeartbeatHistory.sent_at).label("last_seen"),
        ).group_by(ProbeHeartbeatHistory.probe_id).subquery()
        value = int(db.scalar(select(func.count()).select_from(latest_per_probe).where(latest_per_probe.c.last_seen >= cutoff)) or 0)
        updated_at = db.scalar(select(func.max(ProbeHeartbeatHistory.sent_at)))
        status = "available" if updated_at is not None else "requires_source_change"
    elif source == "daily":
        row = db.scalar(select(DailyUsageMetric).where(DailyUsageMetric.metric_key == key).order_by(DailyUsageMetric.metric_date.desc()).limit(1))
        if row is not None:
            value, updated_at, status = row.metric_value, row.metric_date, row.source_status
    else:
        row = db.scalar(select(BackendMetric).where(BackendMetric.metric_name == key).order_by(BackendMetric.captured_at.desc()).limit(1))
        if row is not None:
            value, updated_at, actual_unit, status = row.metric_value, row.captured_at, row.unit or actual_unit, row.source_status or "available"
    return {
        "metric": key,
        "value": _iso(value),
        "unit": actual_unit or (definition.unit if definition else None),
        "status": status,
        "updated_at": _iso(updated_at),
        "source": source,
    }


def _count(db: Session, model: Any, *filters: Any) -> int:
    stmt = select(func.count()).select_from(model)
    if filters:
        stmt = stmt.where(*filters)
    return int(db.scalar(stmt) or 0)


def _overview(db: Session, source: str, now: datetime) -> dict[str, Any]:
    health = _source_health(db, source, now)
    return {
        "source": source,
        "source_status": health["status"],
        "last_received_at": health["last_received_at"],
        "age_seconds": health["age_seconds"],
    }


@router.get("/dashboard")
def dashboard(
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    sources = [_source_health(db, source, now) for source in SOURCE_FRESHNESS_SECONDS]
    metrics = [
        _metric(db, "total_configs", source="backend", unit="configs"),
        _metric(db, "active_configs", source="backend", unit="configs"),
        _metric(db, "healthy_configs", source="backend", unit="configs"),
        _metric(db, "probe_pending_jobs", source="backend", unit="jobs"),
        _metric(db, "probe_online_devices", source="probe", unit="devices"),
        _metric(db, "goatvpn_installations_total", source="installations", unit="installations"),
        _metric(db, "goatvpn_dau", source="daily", unit="users"),
        _metric(db, "goatvpn_wau", source="daily", unit="users"),
        _metric(db, "goatvpn_mau", source="daily", unit="users"),
        _metric(db, "subscription_total_published", source="subscription", unit="configs"),
        _metric(db, "github_workflow_success_rate_24h", source="github", unit="percent"),
    ]
    latest_events = db.scalars(select(IngestionEvent).order_by(IngestionEvent.received_at.desc()).limit(10)).all()
    recent_errors = db.scalars(
        select(IngestionEvent)
        .where(IngestionEvent.event_type.in_(("APP_ERROR", "APP_CRASH", "PROBE_BATCH_FAILED", "BACKEND_ERROR", "COLLECTOR_FAILED")))
        .order_by(IngestionEvent.received_at.desc()).limit(10)
    ).all()
    recent_workflows = db.scalars(select(WorkflowRunHistory).order_by(WorkflowRunHistory.started_at.desc()).limit(5)).all()
    return {
        "generated_at": now.isoformat(),
        "mode": "read_only",
        "metrics": metrics,
        "sources": sources,
        "recent_events": [_event_dict(row) for row in latest_events],
        "recent_errors": [_event_dict(row) for row in recent_errors],
        "recent_workflows": [
            _model_dict(row, ("repository", "workflow_id", "run_id", "run_number", "status", "conclusion", "started_at", "completed_at", "duration_seconds", "branch", "commit_sha", "actor"))
            for row in recent_workflows
        ],
        "counts": {
            "projects": _count(db, Project, Project.enabled.is_(True)),
            "probe_devices": _count(db, SourceInstance, SourceInstance.instance_type == "probe"),
            "goatvpn_installations": _count(db, SourceInstance, SourceInstance.instance_type == "goatvpn"),
            "workflow_runs_24h": _count(db, WorkflowRunHistory, WorkflowRunHistory.started_at >= now - timedelta(hours=24)),
            "ingestion_events_24h": _count(db, IngestionEvent, IngestionEvent.received_at >= now - timedelta(hours=24)),
        },
    }


@router.get("/projects")
def projects(
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.scalars(select(Project).order_by(Project.project_key)).all()
    return {"items": [_model_dict(row, ("project_key", "name", "repository", "source_type", "enabled", "created_at")) for row in rows], "total": len(rows), "status": "available" if rows else "not_implemented"}


@router.get("/backend/overview")
def backend_overview(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        **_overview(db, "backend", now),
        "metrics": [_metric(db, key, source="backend") for key in ("total_configs", "active_configs", "inactive_configs", "published_configs", "unpublished_configs", "average_speed_kbps", "average_latency_ms", "pass_rate", "failure_rate")],
        "status": "available" if _latest_source_time(db, "backend") else "not_implemented",
    }


@router.get("/backend/configs")
def backend_configs(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _records(db, BackendMetric, BackendMetric.captured_at, limit=100, offset=0, fields=("captured_at", "metric_name", "metric_value", "unit", "dimensions_json", "source_status"))


@router.get("/backend/tests")
def backend_tests(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _event_records(db, "backend", limit=limit, offset=offset, event_type="CONFIG_TEST_COMPLETED")


@router.get("/backend/probe-queue")
def backend_probe_queue(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _records(db, SystemSnapshot, SystemSnapshot.captured_at, limit=20, offset=0, extra_filters=(SystemSnapshot.snapshot_type == "probe_queue",), fields=("captured_at", "source", "snapshot_type", "data_json"))


@router.get("/backend/scheduler")
def backend_scheduler(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _records(db, CollectorRun, CollectorRun.started_at, limit=50, offset=0, extra_filters=(CollectorRun.collector_name.ilike("%backend%scheduler%"),), fields=("collector_name", "started_at", "completed_at", "status", "records_received", "records_rejected", "error_message"))


@router.get("/backend/runs")
def backend_runs(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, BackendRunHistory, BackendRunHistory.started_at, limit=limit, offset=offset, fields=("workflow_run_id", "started_at", "completed_at", "status", "configs_discovered", "configs_tested", "configs_passed", "configs_failed", "configs_published", "probe_jobs_created", "probe_jobs_completed", "error_count", "summary_json"))


@router.get("/backend/errors")
def backend_errors(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE)) -> dict[str, Any]:
    return _records(db, CollectorRun, CollectorRun.started_at, limit=limit, offset=0, extra_filters=(CollectorRun.status.in_(("FAILED", "ERROR", "PARTIAL")),), fields=("collector_name", "started_at", "completed_at", "status", "records_received", "records_rejected", "error_message"))


@router.get("/goatvpn/overview")
def goatvpn_overview(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {**_overview(db, "goatvpn", now), "events_24h": _count(db, IngestionEvent, IngestionEvent.source == "goatvpn", IngestionEvent.received_at >= now - timedelta(hours=24)), "status": "available" if _latest_source_time(db, "goatvpn") else "not_implemented"}


@router.get("/goatvpn/installations")
def goatvpn_installations(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, SourceInstance, SourceInstance.last_seen_at, limit=limit, offset=offset, extra_filters=(SourceInstance.instance_type == "goatvpn",), fields=("instance_id", "instance_type", "app_version", "registered_at", "last_seen_at", "status", "metadata_json"))


@router.get("/goatvpn/active-users")
def goatvpn_active_users(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    metrics = [_metric(db, f"goatvpn_{period}", source="daily", unit="users") for period in ("dau", "wau", "mau")]
    return {"metrics": metrics, "status": "available" if any(item["updated_at"] for item in metrics) else "requires_source_change", "as_of": now.isoformat()}


@router.get("/goatvpn/sessions")
def goatvpn_sessions(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, AppSessionHistory, AppSessionHistory.started_at, limit=limit, offset=offset, fields=("installation_id", "session_id", "started_at", "ended_at", "duration_seconds", "app_version", "termination_reason"))


@router.get("/goatvpn/connections")
def goatvpn_connections(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, VpnConnectionHistory, VpnConnectionHistory.occurred_at, limit=limit, offset=offset, fields=("installation_id", "session_id", "event_type", "occurred_at", "config_hash", "duration_seconds"))


@router.get("/goatvpn/speed-tests")
def goatvpn_speed_tests(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _event_records(db, "goatvpn", limit=limit, offset=offset, event_type="SPEED_TEST_COMPLETED")


@router.get("/goatvpn/errors")
def goatvpn_errors(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE)) -> dict[str, Any]:
    return _event_records(db, "goatvpn", limit=limit, offset=0, event_type="APP_ERROR")


@router.get("/goatvpn/versions")
def goatvpn_versions(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(select(SourceInstance.app_version, func.count()).where(SourceInstance.instance_type == "goatvpn", SourceInstance.app_version.is_not(None)).group_by(SourceInstance.app_version).order_by(func.count().desc())).all()
    return {"items": [{"app_version": version, "installations": int(count)} for version, count in rows], "total": len(rows), "status": "available" if rows else "requires_source_change"}


@router.get("/probe/overview")
def probe_overview(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {**_overview(db, "probe", now), "devices": _count(db, SourceInstance, SourceInstance.instance_type == "probe"), "batches": _count(db, ProbeBatchHistory), "status": "available" if _latest_source_time(db, "probe") else "not_implemented"}


@router.get("/probe/devices")
def probe_devices(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, SourceInstance, SourceInstance.last_seen_at, limit=limit, offset=offset, extra_filters=(SourceInstance.instance_type == "probe",), fields=("instance_id", "instance_type", "app_version", "registered_at", "last_seen_at", "status", "metadata_json"))


@router.get("/probe/heartbeats")
def probe_heartbeats(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, ProbeHeartbeatHistory, ProbeHeartbeatHistory.sent_at, limit=limit, offset=offset, fields=("probe_id", "sent_at", "app_version", "network_transport", "battery_percent", "service_status"))


@router.get("/probe/batches")
def probe_batches(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, ProbeBatchHistory, ProbeBatchHistory.started_at, limit=limit, offset=offset, fields=("batch_id", "probe_id", "started_at", "completed_at", "assigned_count", "processed_count", "passed_count", "failed_count", "skipped_count", "average_speed_kbps", "total_bytes_read", "error_count"))


@router.get("/probe/results")
def probe_results(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _event_records(db, "probe", limit=limit, offset=offset)


@router.get("/probe/errors")
def probe_errors(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE)) -> dict[str, Any]:
    return _event_records(db, "probe", limit=limit, offset=0, event_type="PROBE_BATCH_FAILED")


@router.get("/github/repositories")
def github_repositories(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(select(GithubMetric.repository, func.max(GithubMetric.captured_at)).group_by(GithubMetric.repository).order_by(GithubMetric.repository)).all()
    return {"items": [{"full_name": name, "last_metric_at": _iso(captured)} for name, captured in rows], "total": len(rows), "status": "available" if rows else "not_implemented"}


@router.get("/github/workflows")
def github_workflows(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, WorkflowRunHistory, WorkflowRunHistory.started_at, limit=limit, offset=offset, fields=("repository", "workflow_id", "run_id", "run_number", "status", "conclusion", "started_at", "completed_at", "duration_seconds", "branch", "commit_sha", "actor"))


@router.get("/github/releases")
def github_releases(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(
        select(GithubMetric)
        .where(GithubMetric.metric_name == "repository_latest_release")
        .order_by(GithubMetric.captured_at.desc())
        .limit(2000)
    ).all()
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        dimensions = row.dimensions_json or {}
        repository = row.repository
        if repository not in latest and dimensions.get("tag_name"):
            latest[repository] = {
                "repository": repository,
                "tag_name": dimensions.get("tag_name"),
                "published_at": dimensions.get("published_at"),
                "captured_at": _iso(row.captured_at),
            }
    items = list(latest.values())
    return {"items": items, "total": len(items), "status": "available" if items else "not_implemented"}


@router.get("/github/commits")
def github_commits(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(
        select(GithubMetric)
        .where(GithubMetric.metric_name == "repository_last_commit")
        .order_by(GithubMetric.captured_at.desc())
        .limit(2000)
    ).all()
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        dimensions = row.dimensions_json or {}
        repository = row.repository
        if repository not in latest and dimensions.get("commit_sha"):
            latest[repository] = {
                "repository": repository,
                "commit_sha": dimensions.get("commit_sha"),
                "captured_at": _iso(row.captured_at),
            }
    items = list(latest.values())
    return {"items": items, "total": len(items), "status": "available" if items else "not_implemented"}


@router.get("/subscription/overview")
def subscription_overview(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    latest = db.scalar(select(SubscriptionSnapshot).order_by(SubscriptionSnapshot.captured_at.desc()).limit(1))
    if latest is None:
        return {"status": "not_implemented", "value": None, "updated_at": None}
    return {"status": "available", **_model_dict(latest, ("captured_at", "commit_sha", "total_configs", "protocol_counts", "content_hash"))}


@router.get("/subscription/history")
def subscription_history(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    return _records(db, SubscriptionSnapshot, SubscriptionSnapshot.captured_at, limit=limit, offset=offset, fields=("captured_at", "commit_sha", "total_configs", "protocol_counts", "content_hash"))


@router.get("/subscription/protocols")
def subscription_protocols(admin: AdminUser = Depends(get_current_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    latest = db.scalar(select(SubscriptionSnapshot).order_by(SubscriptionSnapshot.captured_at.desc()).limit(1))
    if latest is None or latest.protocol_counts is None:
        return {"value": None, "status": "not_implemented", "updated_at": None}
    return {"value": _iso(latest.protocol_counts), "status": "available", "updated_at": _iso(latest.captured_at)}


@router.get("/history")
def history(
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
    metric: str | None = None,
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    interval: str = Query("raw", pattern="^(raw|hour|day)$"),
    source: str | None = None,
    project: str | None = None,
    status: str | None = None,
    limit: int = Query(500, ge=1, le=2000),
) -> dict[str, Any]:
    if from_ and to and from_ > to:
        raise HTTPException(status_code=422, detail="'from' must be earlier than or equal to 'to'")
    samples: list[dict[str, Any]] = []
    if source in (None, "backend"):
        stmt = select(BackendMetric)
        if metric:
            stmt = stmt.where(BackendMetric.metric_name == metric)
        if from_:
            stmt = stmt.where(BackendMetric.captured_at >= from_)
        if to:
            stmt = stmt.where(BackendMetric.captured_at <= to)
        if status:
            stmt = stmt.where(BackendMetric.source_status == status)
        for row in db.scalars(stmt.order_by(BackendMetric.captured_at.desc()).limit(limit)).all():
            samples.append({"source": "backend", "metric": row.metric_name, "value": _iso(row.metric_value), "unit": row.unit, "timestamp": _iso(row.captured_at), "status": row.source_status, "dimensions": _iso(row.dimensions_json)})
    if source in (None, "github"):
        stmt = select(GithubMetric)
        if metric:
            stmt = stmt.where(GithubMetric.metric_name == metric)
        if from_:
            stmt = stmt.where(GithubMetric.captured_at >= from_)
        if to:
            stmt = stmt.where(GithubMetric.captured_at <= to)
        for row in db.scalars(stmt.order_by(GithubMetric.captured_at.desc()).limit(limit)).all():
            samples.append({"source": "github", "metric": row.metric_name, "value": _iso(row.metric_value), "unit": None, "timestamp": _iso(row.captured_at), "status": "available", "dimensions": _iso(row.dimensions_json)})
    if source in (None, "daily"):
        stmt = select(DailyUsageMetric)
        if metric:
            stmt = stmt.where(DailyUsageMetric.metric_key == metric)
        if from_:
            stmt = stmt.where(DailyUsageMetric.metric_date >= from_.date())
        if to:
            stmt = stmt.where(DailyUsageMetric.metric_date <= to.date())
        if status:
            stmt = stmt.where(DailyUsageMetric.source_status == status)
        for row in db.scalars(stmt.order_by(DailyUsageMetric.metric_date.desc()).limit(limit)).all():
            samples.append({"source": "daily", "metric": row.metric_key, "value": _iso(row.metric_value), "unit": None, "timestamp": _iso(row.metric_date), "status": row.source_status, "dimensions": _iso(row.dimensions_json)})
    if project:
        samples = [item for item in samples if (item.get("dimensions") or {}).get("project") == project]
    samples.sort(key=lambda item: item["timestamp"], reverse=True)
    samples = samples[:limit]
    if interval == "raw":
        points = samples
    else:
        buckets: dict[tuple[str, str, str], list[float]] = defaultdict(list)
        for item in samples:
            if item["value"] is None:
                continue
            stamp = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
            bucket = stamp.strftime("%Y-%m-%dT%H:00:00+00:00") if interval == "hour" else stamp.strftime("%Y-%m-%d")
            try:
                buckets[(item["source"], item["metric"], bucket)].append(float(item["value"]))
            except (TypeError, ValueError):
                continue
        points = [
            {"source": key[0], "metric": key[1], "timestamp": key[2], "value": sum(values) / len(values), "sample_count": len(values), "status": "derived"}
            for key, values in sorted(buckets.items(), key=lambda entry: entry[0][2], reverse=True)
        ]
    return {"items": points, "total": len(points), "interval": interval, "filters": {"metric": metric, "from": _iso(from_), "to": _iso(to), "source": source, "project": project, "status": status}, "status": "available" if points else "not_implemented"}
