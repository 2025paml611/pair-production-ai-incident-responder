from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class PairSettings(BaseModel):
    """Typed application settings loaded from environment and configs/services.yaml."""

    repo_root: Path = Field(default_factory=_default_repo_root)
    app_env: str = "development"
    log_level: str = "INFO"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    ui_port: int = 8501
    a2a_db_host: str = "127.0.0.1"
    a2a_db_port: int = 8001

    mcp_tool_timeout_seconds: int = 10
    a2a_task_timeout_seconds: int = 30
    investigation_proposal_timeout_seconds: int = 180
    approval_wait_timeout_seconds: int = 300

    max_verification_attempts: int = 3
    max_tool_retries: int = 2
    max_rag_query_rewrites: int = 2
    max_log_fetch_limit: int = 500

    allowed_services: list[str] = Field(default_factory=list)
    authorized_demo_operators: list[str] = Field(default_factory=list)

    @property
    def data_dir(self) -> Path:
        return self.repo_root / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pair.db"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma_db"

    @property
    def knowledge_base_dir(self) -> Path:
        return self.data_dir / "knowledge_base"


def load_settings(
    repo_root: Path | None = None,
    config_path: Path | None = None,
) -> PairSettings:
    """Load PairSettings from .env and configs/services.yaml."""
    root = repo_root or _default_repo_root()
    load_dotenv(root / ".env", override=False)

    cfg_file = config_path or (root / "configs" / "services.yaml")
    yaml_data: dict[str, Any] = {}
    if cfg_file.is_file():
        loaded = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            yaml_data = loaded

    thresholds = yaml_data.get("thresholds", {})
    if not isinstance(thresholds, dict):
        thresholds = {}

    return PairSettings(
        repo_root=root,
        app_env=os.getenv("APP_ENV", "development"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        gemini_embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
        allowed_services=list(yaml_data.get("allowed_services", [])),
        authorized_demo_operators=list(yaml_data.get("authorized_demo_operators", [])),
        mcp_tool_timeout_seconds=int(thresholds.get("mcp_tool_timeout_seconds", 10)),
        a2a_task_timeout_seconds=int(thresholds.get("a2a_task_timeout_seconds", 30)),
        investigation_proposal_timeout_seconds=int(
            thresholds.get("investigation_proposal_timeout_seconds", 180)
        ),
        approval_wait_timeout_seconds=int(thresholds.get("approval_wait_timeout_seconds", 300)),
        max_verification_attempts=int(thresholds.get("max_verification_attempts", 3)),
        max_tool_retries=int(thresholds.get("max_tool_retries", 2)),
        max_rag_query_rewrites=int(thresholds.get("max_rag_query_rewrites", 2)),
        max_log_fetch_limit=int(thresholds.get("max_log_fetch_limit", 500)),
    )
