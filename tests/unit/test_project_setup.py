from pathlib import Path

from dotenv import dotenv_values


def test_pair_package_importable() -> None:
    """Verify the pair package can be imported."""
    import pair

    assert pair is not None


def test_project_configuration_files_exist() -> None:
    """Verify essential project configuration files exist at the repo root."""
    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / "pyproject.toml").is_file()
    assert (repo_root / ".env.example").is_file()
    assert (repo_root / "requirements.txt").is_file()


def test_env_example_loads_without_real_secrets() -> None:
    """Verify .env.example can be parsed without requiring real API keys."""
    repo_root = Path(__file__).resolve().parents[2]
    env_values = dotenv_values(repo_root / ".env.example")

    assert "GEMINI_API_KEY" in env_values
    assert "DATABASE_URL" in env_values
    assert env_values.get("LOG_LEVEL") == "INFO"
    assert env_values.get("APP_ENV") == "development"
