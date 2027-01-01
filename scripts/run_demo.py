from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from scripts.ingest_kb import ingest_to_chromadb
from scripts.seed_database import seed_deployments

from pair.config.settings import load_settings


def _prepare_runtime_data(skip_chroma: bool = False) -> None:
    seeded = seed_deployments()
    print(f"[PAIR] Seeded {seeded} deployment records into SQLite.")
    if skip_chroma:
        print("[PAIR] Skipping ChromaDB ingestion (--skip-chroma).")
        return
    try:
        chunks = ingest_to_chromadb()
        print(f"[PAIR] Indexed {chunks} knowledge-base chunks into ChromaDB.")
    except Exception as exc:
        print(f"[PAIR] Warning: ChromaDB ingestion skipped due to error: {exc}")


def _build_commands(
    settings_host: str,
    api_port: int,
    a2a_port: int,
    ui_port: int,
) -> list[list[str]]:
    py = sys.executable
    ui_script = str(Path(__file__).resolve().parents[1] / "src" / "pair" / "api" / "ui.py")
    return [
        [
            py,
            "-m",
            "uvicorn",
            "pair.a2a.server:app",
            "--host",
            settings_host,
            "--port",
            str(a2a_port),
        ],
        [
            py,
            "-m",
            "uvicorn",
            "pair.api.main:app",
            "--host",
            settings_host,
            "--port",
            str(api_port),
        ],
        [
            py,
            "-m",
            "streamlit",
            "run",
            ui_script,
            "--server.port",
            str(ui_port),
        ],
    ]


def main() -> int:
    """Launch A2A DB Specialist, FastAPI backend, and Streamlit demo UI locally."""
    parser = argparse.ArgumentParser(description="Run the PAIR local demo stack.")
    parser.add_argument("--skip-chroma", action="store_true", help="Skip ChromaDB ingestion.")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate configuration and print launch commands without starting servers.",
    )
    args = parser.parse_args()

    settings = load_settings()
    _prepare_runtime_data(skip_chroma=args.skip_chroma)
    commands = _build_commands(
        settings_host=settings.api_host,
        api_port=settings.api_port,
        a2a_port=settings.a2a_db_port,
        ui_port=settings.ui_port,
    )

    if args.check_only:
        print("[PAIR] Check-only mode. Planned commands:")
        for cmd in commands:
            print("  " + " ".join(cmd))
        return 0

    env = dict(os.environ)
    src_dir = str(settings.repo_root / "src")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir
    env["PAIR_API_URL"] = f"http://{settings.api_host}:{settings.api_port}"

    procs: list[subprocess.Popen[bytes]] = []
    try:
        for cmd in commands:
            print(f"[PAIR] Starting: {' '.join(cmd)}")
            procs.append(subprocess.Popen(cmd, cwd=str(settings.repo_root), env=env))
        print(
            f"[PAIR] Stack running: "
            f"A2A=http://{settings.a2a_db_host}:{settings.a2a_db_port} | "
            f"API=http://{settings.api_host}:{settings.api_port} | "
            f"UI=http://localhost:{settings.ui_port}"
        )
        print("[PAIR] Press Ctrl+C to stop all services.")
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[PAIR] Shutting down services...")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
