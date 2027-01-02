"""Tests for dropping stale vectors when a source is renamed (#130)."""
from __future__ import annotations

from app.db import connect, new_id
from app.routers.sources import update_source
from app.schemas import SourceUpdate


def test_rename_drops_stale_vectors_and_noop_keeps_them(notebook, monkeypatch):
    nb_id = notebook["id"]
    sid = f"src-{new_id()}"
    ts = "2027-01-01T00:00:00Z"
    triggered = []
    monkeypatch.setattr("app.retrieval.embedding.embed_in_background", lambda nid: triggered.append(nid))
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES (?, ?, 'T1', 'text', 'ready', 1, ?, ?)",
            (sid, nb_id, ts, ts),
        )
        cid = conn.execute(
            "INSERT INTO chunks (notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (?, ?, 0, 0, 5, 'hello', 'hello', 2)",
            (nb_id, sid),
        ).lastrowid
        conn.execute("INSERT INTO chunk_vectors (chunk_id, model, vector, half) VALUES (?, 'm', X'00', 0)", (cid,))
        conn.commit()

        # No-op rename keeps existing vectors.
        update_source(sid, SourceUpdate(title="T1"), conn)
        assert conn.execute("SELECT COUNT(*) FROM chunk_vectors WHERE chunk_id = ?", (cid,)).fetchone()[0] == 1
        assert triggered == []

        # Actual rename drops stale vectors and triggers background re-index.
        updated = update_source(sid, SourceUpdate(title="T2"), conn)
        assert updated.title == "T2"
        assert conn.execute("SELECT COUNT(*) FROM chunk_vectors WHERE chunk_id = ?", (cid,)).fetchone()[0] == 0
        assert triggered == [nb_id]
    finally:
        conn.close()
