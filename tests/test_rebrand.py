"""Pivocut identity and compatibility for existing installations."""
import importlib
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_pivocut_public_api():
    package = importlib.import_module("pivocut")
    assert package.Pipeline.__module__ == "pivocut.pipeline"
    assert package.PipelineOptions.__module__ == "pivocut.options"


def test_legacy_imports_share_module_state():
    for name in ("config", "cli", "parts.cli", "core.run_state", "web.server"):
        current = importlib.import_module(f"pivocut.{name}")
        legacy = importlib.import_module(f"hooky.{name}")
        assert legacy is current
        assert current.__spec__.name == f"pivocut.{name}"


@pytest.mark.parametrize("module", ["pivocut", "hooky", "hooky.parts", "pivocut.parts"])
def test_module_commands_still_run(module):
    result = subprocess.run([sys.executable, "-m", module, "--help"],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "pivocut" in result.stdout.lower()


def test_project_root_environment_aliases(tmp_path):
    legacy = tmp_path / "legacy"
    current = tmp_path / "current"
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("HOOKY_", "PIVOCUT_"))}
    environment["HOOKY_PROJECT_ROOT"] = str(legacy)
    command = [sys.executable, "-c", "from pivocut.config import PROJECT_ROOT; print(PROJECT_ROOT)"]
    first = subprocess.run(command, env=environment, capture_output=True, text=True, check=True, timeout=30)
    assert Path(first.stdout.strip()) == legacy
    environment["PIVOCUT_PROJECT_ROOT"] = str(current)
    second = subprocess.run(command, env=environment, capture_output=True, text=True, check=True, timeout=30)
    assert Path(second.stdout.strip()) == current


def test_existing_state_and_studio_authentication(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from pivocut.core import run_state
    from pivocut.web import server

    monkeypatch.delenv("STATE_DIR", raising=False)
    monkeypatch.setattr(run_state, "PROJECT_ROOT", tmp_path)
    assert run_state.state_dir() == tmp_path / ".hooky-state"
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server, "_MANAGER", None)
    monkeypatch.setattr(server, "_JOBS", {})
    monkeypatch.setattr(server, "_STABLE_SETTINGS", {"STATE_DIR": str(tmp_path / ".hooky-state")})
    with TestClient(server.app) as client:
        for header in ("X-Pivocut-Token", "X-Hooky-Token"):
            assert client.get("/api/jobs", headers={header: server.get_web_token()}).status_code == 200
        for cookie in ("pivocut_token", "hooky_token"):
            client.cookies.clear()
            client.cookies.set(cookie, server.get_web_token())
            assert client.get("/api/jobs").status_code == 200
        client.cookies.clear()
        assert client.get("/api/jobs").status_code == 401
        assert client.get("/api/jobs", headers={"X-Hooky-Token": server.get_web_token(),
                                                 "Origin": "https://attacker.example"}).status_code == 403


def test_legacy_settings_preserve_setup_and_secret_redaction():
    from pivocut.dotenv import parse_dotenv
    from pivocut.setup.cli import _parse_overrides
    from pivocut.web.server import _sanitized_settings

    values = parse_dotenv("HOOKY_SETUP_COMPLETE=1\nHOOKY_PROFILE=low\nHOOKY_WEB_TOKEN=private-legacy-token\n")
    assert values["PIVOCUT_SETUP_COMPLETE"] == "1"
    assert values["PIVOCUT_PROFILE"] == "low"
    assert values["PIVOCUT_WEB_TOKEN"] == "private-legacy-token"
    assert "private-legacy-token" not in str(_sanitized_settings(values))
    assert _parse_overrides(["HOOKY_PROFILE=low"]) == {"PIVOCUT_PROFILE": "low"}
    assert parse_dotenv("HOOKY_PROFILE=low\nPIVOCUT_PROFILE=quality\n")["PIVOCUT_PROFILE"] == "quality"


def test_legacy_process_settings_override_dotenv(tmp_path):
    (tmp_path / ".env").write_text("PIVOCUT_WEB_TOKEN=file-token\n", encoding="utf-8")
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("HOOKY_", "PIVOCUT_"))}
    environment.update(HOOKY_PROJECT_ROOT=str(tmp_path), HOOKY_WEB_TOKEN="process-token")
    result = subprocess.run([sys.executable, "-c",
        "from pivocut.config import PROJECT_ROOT; from pivocut.compat import env; print(env('PIVOCUT_WEB_TOKEN'))"],
        env=environment, capture_output=True, text=True, check=True, timeout=30)
    assert result.stdout.strip() == "process-token"
