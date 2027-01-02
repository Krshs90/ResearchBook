"""Tests for reused chunk_id detection in refresh_citations (#112)."""
from __future__ import annotations

from app.chat.citation_check import refresh_citations
from app.db import connect


def test_reused_chunk_id_with_unrelated_text_relocates(notebook):
    nb_id = notebook["id"]
    ts = "2027-01-01T00:00:00Z"
    conn = connect()
    try:
        full_text = "Unrelated replacement text at the top. The actual quoted sentence sits further down."
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES ('src-1', ?, 'Doc', 'text', 'ready', 1, ?, ?)",
            (nb_id, ts, ts),
        )
        conn.execute(
            "INSERT INTO source_contents (source_id, text) VALUES ('src-1', ?)",
            (full_text,),
        )
        split = full_text.index("The actual")
        conn.execute(
            "INSERT INTO chunks (id, notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (5, ?, 'src-1', 0, 0, ?, ?, ?, 10),"
            " (9, ?, 'src-1', 1, ?, ?, ?, ?, 10)",
            (
                nb_id, split, full_text[:split], full_text[:split],
                nb_id, split, len(full_text), full_text[split:], full_text[split:],
            ),
        )
        conn.commit()

        refreshed = refresh_citations(conn, [{
            "n": 1,
            "source_id": "src-1",
            "chunk_id": 5,
            "quote": "The actual quoted sentence sits further down",
        }])
        assert len(refreshed) == 1
        assert refreshed[0]["chunk_id"] == 9
        assert refreshed[0]["char_start"] == split
        dropped = refresh_citations(conn, [{
            "n": 2,
            "source_id": "src-1",
            "chunk_id": 5,
            "quote": "Words removed completely from this reprocessed source",
        }])
        assert dropped == []
    finally:
        conn.close()


def test_batch_refresh_also_checks_the_quote(notebook):
    """Danh sách ghi chú dùng bản làm mới theo lô: cũng phải nhận ra id đoạn bị dùng lại."""
    from app.chat.citation_check import refresh_citations_batch

    nb_id = notebook["id"]
    ts = "2027-01-01T00:00:00Z"
    conn = connect()
    try:
        text = "Tài liệu mới chỉ mô tả lượng khách du lịch."
        conn.execute("INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
                     " VALUES ('src-b', ?, 'Doc', 'text', 'ready', 1, ?, ?)", (nb_id, ts, ts))
        conn.execute("INSERT INTO source_contents (source_id, text) VALUES ('src-b', ?)", (text,))
        cid = conn.execute(
            "INSERT INTO chunks (notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (?, 'src-b', 0, 0, ?, ?, ?, 10)", (nb_id, len(text), text, text)).lastrowid
        conn.commit()
        old = {"n": 1, "source_id": "src-b", "chunk_id": cid, "quote": "Doanh thu quý một tăng mười phần trăm."}
        new = {"n": 1, "source_id": "src-b", "chunk_id": cid, "quote": text}
        stale, fresh = refresh_citations_batch(conn, [[old], [new]])
        assert stale == [] and fresh[0]["chunk_id"] == cid
    finally:
        conn.close()
