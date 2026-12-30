import json
from pathlib import Path

from scripts.seed_database import seed_deployments

from pair.config.schemas import IncidentAlert
from pair.config.settings import load_settings
from pair.rag.ingestion import load_knowledge_base_chunks


def test_ten_seeded_incidents_validate_against_schema() -> None:
    settings = load_settings()
    incidents_dir = settings.data_dir / "incidents"
    files = sorted(incidents_dir.glob("INC-*.json"))
    assert len(files) == 10
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        alert = IncidentAlert(**data)
        assert alert.service in settings.allowed_services


def test_seed_deployments_is_idempotent(tmp_path: Path) -> None:
    settings = load_settings()
    db_path = tmp_path / "seed_test.db"
    first = seed_deployments(db_path=db_path, deployments_dir=settings.data_dir / "deployments")
    second = seed_deployments(db_path=db_path, deployments_dir=settings.data_dir / "deployments")
    assert first == 3
    assert second == 3


def test_knowledge_base_loads_all_three_sources() -> None:
    settings = load_settings()
    chunks = load_knowledge_base_chunks(settings.knowledge_base_dir)
    source_types = {c.source_type for c in chunks}
    assert {"runbook", "postmortem", "service_ownership"}.issubset(source_types)
