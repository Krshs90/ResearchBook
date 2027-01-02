"""Tests ensuring disabled sources are skipped during embedding (#131)."""
from __future__ import annotations

from app.db import connect
from app.retrieval import choice, embedding


def test_disabled_source_not_pending_or_counted_in_coverage(notebook):
    nb_id = notebook["id"]
    ts = "2027-01-01T00:00:00Z"
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES ('s-on', ?, 'On', 'text', 'ready', 1, ?, ?),"
            " ('s-off', ?, 'Off', 'text', 'ready', 0, ?, ?)",
            (nb_id, ts, ts, nb_id, ts, ts),
        )
        conn.execute(
            "INSERT INTO chunks (id, notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (1, ?, 's-on', 0, 0, 4, 'keep', 'keep', 2),"
            " (2, ?, 's-off', 0, 0, 4, 'skip', 'skip', 2)",
            (nb_id, nb_id),
        )
        conn.commit()
        fake = type("E", (), {"key": "openai:test"})()
        assert embedding.pending_count(conn, fake, nb_id) == 1
        total, _tokens, _covered = choice.coverage(conn, nb_id)
        assert total == 1
        # Re-enabling makes it pending and included in coverage again.
        conn.execute("UPDATE sources SET enabled = 1 WHERE id = 's-off'")
        conn.commit()
        assert embedding.pending_count(conn, fake, nb_id) == 2
        assert choice.coverage(conn, nb_id)[0] == 2
    finally:
        conn.close()
