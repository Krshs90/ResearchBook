from app.db import connect, new_id, now_iso
from app.services.chunker import estimate_tokens


def _insert_source(db, nb_id, title, chunks, full_text=None):
    sid = new_id()
    ts = now_iso()
    if full_text is None:
        full_text = "\n\n".join(text for _, text in chunks)
    with db:
        db.execute(
            "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
            " VALUES (?, ?, 'text', ?, 'ready', 1, ?, ?, ?, ?)",
            (sid, nb_id, title, len(full_text), estimate_tokens(full_text), ts, ts),
        )
        db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, ?)", (sid, full_text))
        offset = 0
        for pos, (heading, content) in enumerate(chunks):
            start = offset
            end = start + len(content)
            db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, heading, char_start, char_end, token_estimate)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, nb_id, pos, content, content.lower(), heading, start, end, estimate_tokens(content)),
            )
            offset = end + 2
    return sid

from app.retrieval import retrieve
from app.retrieval.focus import find_focus, select_focus_chunks
from app.retrieval.service import _CHUNK_COLUMNS, resolve_scope


def test_long_named_chapter_is_shared_not_dropped(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        chunks = [("Chapter 3", "long chapter detail " * 30) for _ in range(20)]
        chunks += [("Chapter 5", "short chapter detail " * 15) for _ in range(5)]
        _insert_source(db, nb_id, "Book", chunks)
        scope, _ = resolve_scope(db, nb_id)
        focus = find_focus(db, scope, "Compare chapter 3 and chapter 5")
        rows = select_focus_chunks(db, focus, 800, {}, _CHUNK_COLUMNS)
        c3 = [r for r in rows if r["heading"] == "Chapter 3"]
        c5 = [r for r in rows if r["heading"] == "Chapter 5"]
        assert len(c3) > 0
        assert len(c5) == 5
        assert sum(r["token_estimate"] for r in rows) <= 800

        res = retrieve(db, nb_id, "Compare chapter 3 and chapter 5", mode="search", focus_tokens=800)
        assert "một phần" in res.reason.lower() or "part of" in res.reason.lower()
    finally:
        db.close()
