from __future__ import annotations

import json
from pathlib import Path

from pair.config.database import get_connection, init_database
from pair.config.settings import load_settings


def seed_deployments(db_path: Path | None = None, deployments_dir: Path | None = None) -> int:
    """Idempotently seed the SQLite deployments table from data/deployments/*.json."""
    settings = load_settings()
    target_db = db_path or settings.db_path
    dep_dir = deployments_dir or (settings.data_dir / "deployments")
    init_database(target_db)

    if not dep_dir.is_dir():
        return 0

    count = 0
    with get_connection(target_db) as conn:
        for file_path in sorted(dep_dir.glob("*.json")):
            records = json.loads(file_path.read_text(encoding="utf-8"))
            items = records if isinstance(records, list) else [records]
            for rec in items:
                conn.execute(
                    """
                    INSERT INTO deployments (
                        service, current_version, previous_version, commit_sha, updated_at, status
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(service) DO UPDATE SET
                        current_version = excluded.current_version,
                        previous_version = excluded.previous_version,
                        commit_sha = excluded.commit_sha,
                        updated_at = excluded.updated_at,
                        status = excluded.status
                    """,
                    (
                        rec["service"],
                        rec["current_version"],
                        rec.get("previous_version"),
                        rec["commit_sha"],
                        rec["updated_at"],
                        rec["status"],
                    ),
                )
                count += 1
    return count


if __name__ == "__main__":
    seeded = seed_deployments()
    print(f"Seeded {seeded} deployment records into SQLite.")
