"""Read-only, allow-listed collectors for the GMVPN Admin control plane.

No collector accepts a URL, repository name, command, or SQL statement from a
remote caller. Source endpoints and repository allow-lists come from deployment
configuration only. Raw subscription/configuration lines are never persisted.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import CollectorRun, GithubMetric, SubscriptionSnapshot, WorkflowRunHistory

DEFAULT_REPOSITORIES = (
    "gmvpn/goatvpn",
    "gmvpn/gmvpn-backend",
    "gmvpn/gmvpn-backend-runner",
    "gmvpn/gmvpn-subscription",
    "gmvpn/gmvpn-telegram-scraper",
    "gmvpn/gmvpn-engine",
    "gmvpn/gmvpn-backend-data",
)
GITHUB_API = "https://api.github.com"
MAX_ITEMS_PER_ENDPOINT = 100
SAFE_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class CollectorUnavailable(RuntimeError):
    """A source could not be collected without exposing source credentials."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def configured_repositories() -> tuple[str, ...]:
    raw = settings.github_repositories.strip()
    repositories = tuple(item.strip() for item in raw.split(",") if item.strip()) if raw else DEFAULT_REPOSITORIES
    if not repositories or any(not SAFE_REPOSITORY.fullmatch(item) for item in repositories):
        raise ValueError("Invalid GitHub repository allow-list configuration")
    # Keep order while removing duplicates.
    return tuple(dict.fromkeys(repositories))


def validate_subscription_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
        raise ValueError("Subscription URL must use HTTPS on raw.githubusercontent.com")
    if parsed.username or parsed.password or parsed.port:
        raise ValueError("Subscription URL must not contain credentials or a custom port")
    return url


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _api_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "gmvpn-admin-readonly-collector",
    }
    token = settings.github_api_token.strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_get(client: httpx.Client, path: str, params: dict[str, Any] | None = None) -> Any:
    # Only fixed API paths assembled from validated repository identifiers are used.
    response = client.get(f"{GITHUB_API}{path}", params=params)
    if response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
        raise CollectorUnavailable("GitHub API rate limit reached")
    if response.status_code in (401, 403):
        raise CollectorUnavailable("GitHub API authorization failed or access was denied")
    if response.status_code == 404:
        raise CollectorUnavailable("A configured GitHub resource was not found or is not accessible")
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise CollectorUnavailable("GitHub API returned invalid JSON") from exc


def _acquire_collector_lock(db: Session, collector_name: str) -> None:
    # Transaction-scoped PostgreSQL advisory lock prevents overlapping runs
    # without creating a separate lock table or exposing a lock endpoint.
    acquired = db.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:lock_name, 0))"),
        {"lock_name": f"gmvpn-admin-collector:{collector_name}"},
    )
    if not acquired:
        db.rollback()
        raise CollectorUnavailable(f"{collector_name} collector is already running")


def _save_github_metric(
    db: Session,
    repository: str,
    metric_name: str,
    value: int | float | None,
    captured_at: datetime,
    dimensions: dict[str, Any] | None = None,
) -> None:
    db.add(
        GithubMetric(
            repository=repository,
            captured_at=captured_at,
            metric_name=metric_name,
            metric_value=value,
            dimensions_json=dimensions or {},
        )
    )


def collect_github(db: Session, *, client: httpx.Client | None = None) -> dict[str, Any]:
    _acquire_collector_lock(db, "github")
    started = utcnow()
    run = CollectorRun(
        collector_name="github",
        started_at=started,
        status="RUNNING",
        records_received=0,
        records_rejected=0,
    )
    db.add(run)
    db.flush()
    owned_client = client is None
    http = client or httpx.Client(
        timeout=httpx.Timeout(settings.collector_timeout_seconds),
        headers=_api_headers(),
        follow_redirects=False,
    )
    received = 0
    errors = 0
    try:
        for repository in configured_repositories():
            try:
                repo = _github_get(http, f"/repos/{repository}")
                captured = utcnow()
                dims = {"repository": repository}
                _save_github_metric(db, repository, "repository_stars", repo.get("stargazers_count"), captured, dims)
                _save_github_metric(db, repository, "repository_forks", repo.get("forks_count"), captured, dims)
                _save_github_metric(db, repository, "repository_size_kb", repo.get("size"), captured, dims)
                _save_github_metric(db, repository, "repository_watchers", repo.get("subscribers_count"), captured, dims)
                received += 4

                # GitHub's open_issues_count includes pull requests. Query the
                # dedicated search count so issues and PRs are not conflated.
                try:
                    issue_count = _github_get(
                        http,
                        "/search/issues",
                        {"q": f"repo:{repository} is:issue is:open", "per_page": 1},
                    )
                    pr_count = _github_get(
                        http,
                        "/search/issues",
                        {"q": f"repo:{repository} is:pr is:open", "per_page": 1},
                    )
                    _save_github_metric(db, repository, "repository_open_issues", issue_count.get("total_count"), captured, dims)
                    _save_github_metric(db, repository, "repository_open_prs", pr_count.get("total_count"), captured, dims)
                    received += 2
                except (httpx.HTTPError, CollectorUnavailable, AttributeError, TypeError):
                    # Counts remain absent rather than being inferred from a combined field.
                    pass

                commits = _github_get(http, f"/repos/{repository}/commits", {"per_page": 1})
                latest_commit = commits[0] if isinstance(commits, list) and commits else {}
                commit_data = latest_commit.get("commit", {}) if isinstance(latest_commit, dict) else {}
                commit_author = commit_data.get("author") or {}
                commit_at = _parse_datetime(commit_author.get("date"))
                if commit_at:
                    _save_github_metric(db, repository, "repository_last_commit_timestamp", commit_at.timestamp(), captured, dims)
                    received += 1
                if isinstance(latest_commit, dict) and latest_commit.get("sha"):
                    _save_github_metric(
                        db, repository, "repository_last_commit",
                        None, captured, {**dims, "commit_sha": latest_commit["sha"]},
                    )
                    received += 1

                try:
                    release = _github_get(http, f"/repos/{repository}/releases/latest")
                    published_at = _parse_datetime(release.get("published_at"))
                    _save_github_metric(
                        db, repository, "repository_latest_release",
                        None, captured,
                        {**dims, "tag_name": release.get("tag_name"), "published_at": published_at.isoformat() if published_at else None},
                    )
                    received += 1
                except (httpx.HTTPError, CollectorUnavailable, AttributeError, TypeError):
                    # A repository with no releases is valid; leave this field absent.
                    pass

                runs = _github_get(
                    http,
                    f"/repos/{repository}/actions/runs",
                    {"per_page": MAX_ITEMS_PER_ENDPOINT},
                )
                workflow_runs = runs.get("workflow_runs", []) if isinstance(runs, dict) else []
                for item in workflow_runs:
                    run_id = str(item.get("id", ""))
                    if not run_id:
                        continue
                    started_at = _parse_datetime(item.get("run_started_at") or item.get("created_at"))
                    completed_at = _parse_datetime(item.get("completed_at")) if item.get("status") == "completed" else None
                    duration = (
                        max(int((completed_at - started_at).total_seconds()), 0)
                        if started_at and completed_at else None
                    )
                    existing = db.scalar(
                        select(WorkflowRunHistory).where(WorkflowRunHistory.run_id == run_id)
                    )
                    values = {
                        "repository": repository,
                        "workflow_id": str(item.get("workflow_id")) if item.get("workflow_id") is not None else None,
                        "run_number": item.get("run_number"),
                        "status": str(item.get("status") or "unknown"),
                        "conclusion": item.get("conclusion"),
                        "started_at": started_at,
                        "completed_at": completed_at,
                        "duration_seconds": duration,
                        "branch": item.get("head_branch"),
                        "commit_sha": item.get("head_sha"),
                        "actor": (item.get("actor") or {}).get("login"),
                    }
                    if existing is None:
                        db.add(WorkflowRunHistory(run_id=run_id, **values))
                    else:
                        for key, value in values.items():
                            setattr(existing, key, value)
                    received += 1

                completed = [item for item in workflow_runs if item.get("status") == "completed"]
                successes = sum(1 for item in completed if item.get("conclusion") == "success")
                failures = sum(1 for item in completed if item.get("conclusion") == "failure")
                _save_github_metric(db, repository, "workflow_runs_seen", len(workflow_runs), captured, dims)
                _save_github_metric(db, repository, "workflow_runs_completed", len(completed), captured, dims)
                _save_github_metric(db, repository, "workflow_runs_success", successes, captured, dims)
                _save_github_metric(db, repository, "workflow_runs_failure", failures, captured, dims)
                received += 4
            except (httpx.HTTPError, CollectorUnavailable, KeyError, TypeError, ValueError):
                errors += 1
                # Continue other allow-listed repositories; never persist response bodies or tokens.
                continue

        run.completed_at = utcnow()
        run.records_received = received
        run.records_rejected = errors
        run.status = "SUCCESS" if errors == 0 else ("PARTIAL" if received else "FAILED")
        run.error_message = None if errors == 0 else f"{errors} repository collection(s) failed; details withheld"
        db.commit()
        return {"collector": "github", "status": run.status.lower(), "records_received": received, "repositories_failed": errors}
    except Exception:
        db.rollback()
        raise
    finally:
        if owned_client:
            http.close()


def _subscription_counts(content: bytes) -> tuple[int, dict[str, int], str]:
    """Return unique count, protocol counts and SHA-256; never return raw lines."""
    digest = hashlib.sha256(content).hexdigest()
    unique_hashes: set[str] = set()
    counts: dict[str, int] = {}
    for raw_line in content.decode("utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
        if line_hash in unique_hashes:
            continue
        unique_hashes.add(line_hash)
        protocol = line.split("://", 1)[0].lower() if "://" in line else "other"
        if protocol not in {"vless", "vmess", "trojan", "ss", "ssr", "hysteria", "hysteria2", "tuic", "wireguard"}:
            protocol = "other"
        counts[protocol] = counts.get(protocol, 0) + 1
    return len(unique_hashes), counts, digest


def collect_subscription(db: Session, *, client: httpx.Client | None = None) -> dict[str, Any]:
    _acquire_collector_lock(db, "subscription")
    started = utcnow()
    run = CollectorRun(
        collector_name="subscription",
        started_at=started,
        status="RUNNING",
        records_received=0,
        records_rejected=0,
    )
    db.add(run)
    db.flush()
    owned_client = client is None
    http = client or httpx.Client(
        timeout=httpx.Timeout(settings.collector_timeout_seconds),
        follow_redirects=False,
        headers={"User-Agent": "gmvpn-admin-readonly-collector"},
    )
    try:
        url = validate_subscription_url(settings.subscription_raw_url)
        response = http.get(url)
        response.raise_for_status()
        # Guard against unexpectedly large source responses; only hash/count in memory.
        if len(response.content) > settings.subscription_max_bytes:
            raise CollectorUnavailable("Subscription source exceeds configured size limit")
        total, protocol_counts, content_hash = _subscription_counts(response.content)
        commit_sha = None
        try:
            commits = http.get(
                f"{GITHUB_API}/repos/gmvpn/gmvpn-subscription/commits",
                params={"path": "subscription.txt", "sha": "gh-pages", "per_page": 1},
                headers=_api_headers(),
            )
            commits.raise_for_status()
            commit_items = commits.json()
            if isinstance(commit_items, list) and commit_items:
                commit_sha = commit_items[0].get("sha")
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            # The content snapshot remains useful; missing Git metadata is explicit.
            commit_sha = None
        previous = db.scalar(
            select(SubscriptionSnapshot)
            .where(SubscriptionSnapshot.content_hash == content_hash)
            .order_by(SubscriptionSnapshot.captured_at.desc())
            .limit(1)
        )
        if previous is None:
            db.add(
                SubscriptionSnapshot(
                    captured_at=utcnow(),
                    commit_sha=commit_sha,
                    total_configs=total,
                    protocol_counts=protocol_counts,
                    content_hash=content_hash,
                )
            )
            received = 1
        else:
            received = 0
        run.completed_at = utcnow()
        run.records_received = received
        run.records_rejected = 0
        run.status = "SUCCESS"
        run.error_message = None
        db.commit()
        return {
            "collector": "subscription",
            "status": "success",
            "snapshot_created": previous is None,
            "total_configs": total,
            "protocol_counts": protocol_counts,
            "content_hash": content_hash,
        }
    except (httpx.HTTPError, ValueError, CollectorUnavailable) as exc:
        db.rollback()
        failed = CollectorRun(
            collector_name="subscription",
            started_at=started,
            completed_at=utcnow(),
            status="FAILED",
            records_received=0,
            records_rejected=1,
            error_message=(
                "Subscription URL configuration is invalid"
                if isinstance(exc, ValueError)
                else "Subscription source unavailable; response details withheld"
            ),
        )
        db.add(failed)
        db.commit()
        raise CollectorUnavailable(failed.error_message) from None
    finally:
        if owned_client:
            http.close()


def collect_backend_status(db: Session) -> dict[str, Any]:
    """Record the contract limitation without pretending to have source metrics.

    The operational Backend currently has no approved read-only export endpoint.
    This adapter intentionally does not open its SQLite database, inspect Git
    contents, or modify any operational repository.
    """
    _acquire_collector_lock(db, "backend")
    now = utcnow()
    run = CollectorRun(
        collector_name="backend",
        started_at=now,
        completed_at=now,
        status="REQUIRES_SOURCE_CHANGE",
        records_received=0,
        records_rejected=0,
        error_message="A structured read-only export endpoint is required from the operational Backend",
    )
    db.add(run)
    db.commit()
    return {
        "collector": "backend",
        "status": "requires_source_change",
        "records_received": 0,
        "reason": "Operational Backend has no approved structured read-only export endpoint",
    }
