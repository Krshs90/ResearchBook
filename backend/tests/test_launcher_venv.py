"""Tests for detecting and recreating broken Python virtual environments."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_launcher():
    spec = importlib.util.spec_from_file_location("rb_launcher", ROOT / "scripts" / "launcher.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_venv_python_works_handles_missing_and_broken_python(tmp_path: Path):
    launcher = _load_launcher()
    assert not launcher.venv_python_works(tmp_path / "missing-python", require_pip=False)

    fake_py = tmp_path / "broken.exe"
    fake_py.write_text("not a real executable", encoding="utf-8")
    assert not launcher.venv_python_works(fake_py, require_pip=False)

    assert launcher.venv_python_works(Path(sys.executable), require_pip=False)


def test_ensure_venv_removes_and_recreates_broken_venv(tmp_path: Path, monkeypatch):
    launcher = _load_launcher()
    venv = tmp_path / "venv"
    venv_py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("stale broken venv", encoding="utf-8")
    stale_marker = venv / "stale.txt"
    stale_marker.write_text("old", encoding="utf-8")

    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "requirements.txt").write_text("", encoding="utf-8")

    calls: list[list[str]] = []
    messages: list[str] = []

    def fake_run(cmd, cwd, label, stage=None):
        calls.append(cmd)
        venv_py.parent.mkdir(parents=True, exist_ok=True)
        venv_py.write_text("rebuilt", encoding="utf-8")

    monkeypatch.setattr(launcher, "VENV", venv)
    monkeypatch.setattr(launcher, "VENV_PY", venv_py)
    monkeypatch.setattr(launcher, "BACKEND", backend)
    monkeypatch.setattr(launcher, "UV", None)
    monkeypatch.setattr(launcher, "run", fake_run)
    monkeypatch.setattr(launcher, "say", messages.append)

    launcher.ensure_venv()

    assert not stale_marker.exists()
    assert any(str(venv) in " ".join(c) and "venv" in c for c in calls)
    assert any("bộ cài thêm" in m.lower() or "cài lại" in m.lower() for m in messages)
