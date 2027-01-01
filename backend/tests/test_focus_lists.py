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

from app.retrieval.focus import find_focus
from app.retrieval.service import resolve_scope


def test_focus_lists_ranges_and_plurals(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        _insert_source(db, nb_id, "Book", [
            ("Chương 1: Mở đầu", "Nội dung chương 1."),
            ("Chương 2: Phương pháp", "Nội dung chương 2."),
            ("Chương 3: Kết quả", "Nội dung chương 3."),
        ])
        scope, _ = resolve_scope(db, nb_id)
        for q, expected in [
            ("so sánh chương 1 và chương 3", {"Chương 1: Mở đầu", "Chương 3: Kết quả"}),
            ("so sánh chương 1 và 3", {"Chương 1: Mở đầu", "Chương 3: Kết quả"}),
            ("chương 1, 2 và 3 nói gì", {"Chương 1: Mở đầu", "Chương 2: Phương pháp", "Chương 3: Kết quả"}),
            ("chương 1-3", {"Chương 1: Mở đầu", "Chương 2: Phương pháp", "Chương 3: Kết quả"}),
            ("compare chapters 1 and 3", {"Chương 1: Mở đầu", "Chương 3: Kết quả"}),
        ]:
            got = {h for _, h in find_focus(db, scope, q).sections}
            assert got == expected, f"{q}: got {got}"

        for q in ["in 2 chapters", "10 chương"]:
            assert not find_focus(db, scope, q), f"unexpected match for {q}"
    finally:
        db.close()


def test_focus_range_is_capped(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        _insert_source(db, nb_id, "Long Book", [
            (f"Chapter {i}", f"Body {i}.") for i in range(1, 35)
        ])
        scope, _ = resolve_scope(db, nb_id)
        got = {h for _, h in find_focus(db, scope, "chapters 1-30").sections}
        assert got == {"Chapter 1", "Chapter 30"}
    finally:
        db.close()
