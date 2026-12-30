import importlib

import pytest

REQUIRED_MODULES = [
    "a2a",
    "chromadb",
    "dotenv",
    "fastapi",
    "google.genai",
    "httpx",
    "langgraph",
    "mcp",
    "pydantic",
    "semantic_version",
    "streamlit",
    "uvicorn",
    "yaml",
]


@pytest.mark.parametrize("module_name", REQUIRED_MODULES)
def test_phase3_dependency_importable(module_name: str) -> None:
    """Verify all Phase 3 dependencies import cleanly on Python 3.13.9."""
    module = importlib.import_module(module_name)
    assert module is not None
