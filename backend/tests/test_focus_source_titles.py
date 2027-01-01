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


def test_source_titles_match_chapter_number_and_canon(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        s3 = _insert_source(db, nb_id, "Chapter 3 - Genetics.docx", [(None, "Genetics content.")])
        s13 = _insert_source(db, nb_id, "Chapter 13 - Evolution.docx", [(None, "Evolution content.")])
        b3 = _insert_source(db, nb_id, "Bài 3 - Quang hợp.pdf", [(None, "Nội dung quang hợp.")])
        b30 = _insert_source(db, nb_id, "Bài 30 - Sinh thái.pdf", [(None, "Nội dung sinh thái.")])
        scope, _ = resolve_scope(db, nb_id)

        got_en = set(find_focus(db, scope, "What does chapter 3 say?").source_ids)
        assert s3 in got_en
        assert s13 not in got_en

        got_short = set(find_focus(db, scope, "Summarize ch. 3").source_ids)
        assert got_short == {s3}

        got_cross = set(find_focus(db, scope, "Tóm tắt chương 3").source_ids)
        assert got_cross == {s3}

        got_lesson = set(find_focus(db, scope, "Summarize lesson 3").source_ids)
        assert got_lesson == {b3}

        got_vi = set(find_focus(db, scope, "Bài 3 nói gì?").source_ids)
        assert got_vi == {b3}
    finally:
        db.close()
