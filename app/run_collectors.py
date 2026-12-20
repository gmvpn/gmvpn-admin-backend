"""Run allow-listed read-only collectors from a trusted operator environment.

Examples:
    python -m app.run_collectors --collector github
    python -m app.run_collectors --collector subscription
    python -m app.run_collectors --collector backend
    python -m app.run_collectors --collector all

This CLI is not exposed as an HTTP endpoint. Do not schedule it until deployment
secrets, outbound network policy, and operational monitoring are configured.
"""
from __future__ import annotations

import argparse
import json

from app.collectors import (
    CollectorUnavailable,
    collect_backend_status,
    collect_github,
    collect_subscription,
)
from app.database import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(description="Run GMVPN Admin read-only collectors.")
    parser.add_argument(
        "--collector",
        choices=("github", "subscription", "backend", "all"),
        required=True,
    )
    args = parser.parse_args()
    results = []

    with SessionLocal() as db:
        selected = (
            ("github", "subscription", "backend")
            if args.collector == "all"
            else (args.collector,)
        )
        for name in selected:
            try:
                if name == "github":
                    results.append(collect_github(db))
                elif name == "subscription":
                    results.append(collect_subscription(db))
                else:
                    results.append(collect_backend_status(db))
            except CollectorUnavailable as exc:
                # CollectorUnavailable messages are deliberately sanitized.
                results.append({"collector": name, "status": "temporarily_unavailable", "reason": str(exc)})

    print(json.dumps({"results": results}, sort_keys=True))


if __name__ == "__main__":
    main()
