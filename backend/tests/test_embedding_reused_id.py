"""Tests guarding chunk_vectors inserts against reused chunks.id (#24)."""
from __future__ import annotations

from app.db import connect


def test_guarded_insert_skips_reused_chunk_id(notebook):
    nb_id = notebook["id"]
    ts = "2027-01-01T00:00:00Z"
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES ('src-new', ?, 'New', 'text', 'ready', 1, ?, ?)",
            (nb_id, ts, ts),
        )
        conn.execute(
            "INSERT INTO chunks (id, notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (42, ?, 'src-new', 0, 0, 10, 'new text', 'new text', 3)",
            (nb_id,),
        )
        sql = (
            "INSERT OR REPLACE INTO chunk_vectors (chunk_id, model, vector, half)"
            " SELECT c.id, ?, ?, ? FROM chunks c WHERE c.id = ? AND c.source_id = ? AND c.content = ?"
        )
        # Stale job from deleted source 'src-old' reusing chunk id 42 must NOT insert.
        conn.execute(sql, ("m", b"\x01", 0, 42, "src-old", "old text"))
        assert conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0] == 0
        # Matching source_id + content inserts normally.
        conn.execute(sql, ("m", b"\x02", 0, 42, "src-new", "new text"))
        row = conn.execute("SELECT vector FROM chunk_vectors WHERE chunk_id = 42").fetchone()
        assert row is not None and row[0] == b"\x02"
    finally:
        conn.close()
