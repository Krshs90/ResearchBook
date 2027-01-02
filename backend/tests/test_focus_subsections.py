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

from app.retrieval.focus import find_focus, focus_tokens, select_focus_chunks
from app.retrieval.service import _CHUNK_COLUMNS, resolve_scope


def test_chapter_includes_subsections_until_next_chapter(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        full_md = (
            "# Chapter 2\n\nIntro 2.\n\n"
            "# Chapter 3\n\nIntro 3.\n\n"
            "## 3.1 Setup\n\nSetup text.\n\n"
            "## 3.2 Results\n\nResults text.\n\n"
            "# Chapter 4\n\nIntro 4."
        )
        _insert_source(db, nb_id, "Book", [
            ("Chapter 2", "Intro 2."),
            ("Chapter 3", "Intro 3."),
            ("3.1 Setup", "Setup text."),
            ("3.2 Results", "Results text."),
            ("Chapter 4", "Intro 4."),
        ], full_text=full_md)
        scope, _ = resolve_scope(db, nb_id)

        focus = find_focus(db, scope, "What does chapter 3 say?")
        rows = select_focus_chunks(db, focus, 5000, {}, _CHUNK_COLUMNS)
        assert [r["heading"] for r in rows] == ["Chapter 3", "3.1 Setup", "3.2 Results"]
        assert focus_tokens(db, focus) == sum(r["token_estimate"] for r in rows)

        f32 = find_focus(db, scope, "What does section 3.2 say?")
        rows32 = select_focus_chunks(db, f32, 5000, {}, _CHUNK_COLUMNS)
        assert [r["heading"] for r in rows32] == ["3.2 Results"]
    finally:
        db.close()


def test_heading_used_twice_in_a_source_reads_both_places(notebook):
    db = connect()
    try:
        heads = ["Luật A", "Điều 5", "Điều 6", "Luật B", "Điều 5", "Điều 6"]
        _insert_source(db, notebook["id"], "Tập luật", [(h, f"Nội dung {i}.") for i, h in enumerate(heads)],
                       full_text="\n\n".join(f"# {h}\n\nNội dung {i}." for i, h in enumerate(heads)))
        scope, _ = resolve_scope(db, notebook["id"])
        focus = find_focus(db, scope, "Điều 5 nói gì?")
        rows = select_focus_chunks(db, focus, 5000, {}, _CHUNK_COLUMNS)
        assert [r["content"] for r in rows] == ["Nội dung 1.", "Nội dung 4."]
        assert focus_tokens(db, focus) == sum(r["token_estimate"] for r in rows)
    finally:
        db.close()
