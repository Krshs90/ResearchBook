"""Tests for retrying failed pre-update backup (#34)."""
from __future__ import annotations

from app import __version__
from app.services import backup


def test_failed_backup_does_not_mark_version(tmp_path, monkeypatch):
    monkeypatch.setattr(backup.settings, "data_dir", tmp_path)
    (tmp_path / "researchbook.db").write_bytes(b"sqlite-data")
    mark = tmp_path / backup.VERSION_MARK
    mark.write_text("0.0.1", encoding="utf-8")

    def boom(dst):
        raise OSError("disk full")

    monkeypatch.setattr(backup, "_snapshot", boom)
    assert backup.before_update() is None
    assert backup.last_update_backup_error() == "disk full"
    backup.mark_version()
    assert mark.read_text(encoding="utf-8") == "0.0.1"

    def ok(dst):
        dst.write_bytes(b"sqlite-data")

    monkeypatch.setattr(backup, "_snapshot", ok)
    created = backup.before_update()
    assert created is not None and created.exists()
    assert backup.last_update_backup_error() is None
    backup.mark_version()
    assert mark.read_text(encoding="utf-8") == __version__
