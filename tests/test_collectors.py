from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import delete, select

from app.collectors import _subscription_counts, collect_github, validate_subscription_url
from app.config import settings
from app.database import SessionLocal
from app.models import CollectorRun, GithubMetric, WorkflowRunHistory


def test_subscription_parser_hashes_without_returning_raw_content():
    body = b"vless://secret-one\\nvless://secret-one\\nss://secret-two\\n# comment\\n"
    total, protocols, digest = _subscription_counts(body)

    assert total == 2
    assert protocols == {"vless": 1, "ss": 1}
    assert len(digest) == 64
    assert "secret-one" not in str((total, protocols, digest))


def test_subscription_url_is_restricted_to_expected_https_host():
    assert validate_subscription_url(
        "https://raw.githubusercontent.com/gmvpn/gmvpn-subscription/gh-pages/subscription.txt"
    ).startswith("https://")
    with pytest.raises(ValueError):
        validate_subscription_url("http://raw.githubusercontent.com/owner/repo/file")
    with pytest.raises(ValueError):
        validate_subscription_url("https://example.com/subscription.txt")


def test_github_collector_persists_metadata_and_upserts_workflow(monkeypatch):
    repository = "gmvpn/admin-collector-test"
    monkeypatch.setattr(settings, "github_repositories", repository)
    monkeypatch.setattr(settings, "github_api_token", "")

    def handler(request):
        path = request.url.path
        if path == f"/repos/{repository}":
            return httpx.Response(200, json={
                "stargazers_count": 7,
                "forks_count": 2,
                "open_issues_count": 3,
                "size": 100,
                "subscribers_count": 4,
            })
        if path == f"/repos/{repository}/commits":
            return httpx.Response(200, json=[{
                "sha": "b" * 40,
                "commit": {"author": {"date": "2026-12-20T08:00:00Z"}}
            }])
        if path == f"/repos/{repository}/actions/runs":
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 987654321,
                "workflow_id": 123,
                "run_number": 9,
                "status": "completed",
                "conclusion": "success",
                "run_started_at": "2026-12-20T08:00:00Z",
                "updated_at": "2026-12-20T08:00:30Z",
                "completed_at": "2026-12-20T08:00:30Z",
                "head_branch": "main",
                "head_sha": "a" * 40,
                "actor": {"login": "test-actor"},
            }]})
        return httpx.Response(404, json={"message": "unexpected request"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    test_started_at = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.execute(delete(WorkflowRunHistory).where(WorkflowRunHistory.run_id == "987654321"))
        db.execute(delete(GithubMetric).where(GithubMetric.repository == repository))
        db.commit()
        try:
            first = collect_github(db, client=client)
            second = collect_github(db, client=client)
            assert first["status"] == "success"
            assert second["status"] == "success"
            workflows = db.scalars(
                select(WorkflowRunHistory).where(WorkflowRunHistory.run_id == "987654321")
            ).all()
            assert len(workflows) == 1
            assert workflows[0].duration_seconds == 30
            metrics = db.scalars(
                select(GithubMetric).where(GithubMetric.repository == repository)
            ).all()
            assert any(row.metric_name == "repository_stars" and float(row.metric_value) == 7 for row in metrics)
        finally:
            db.execute(delete(WorkflowRunHistory).where(WorkflowRunHistory.run_id == "987654321"))
            db.execute(delete(GithubMetric).where(GithubMetric.repository == repository))
            db.execute(
                delete(CollectorRun).where(
                    CollectorRun.collector_name == "github",
                    CollectorRun.started_at >= test_started_at,
                )
            )
            db.commit()
            client.close()
