from app.db import connect, new_id, now_iso
from app.retrieval import retrieve
from app.retrieval.service import resolve_scope
from app.services.chunker import estimate_tokens


def _insert_source(db, nb_id, title, chunks):
    sid = new_id()
    ts = now_iso()
    full_text = "\n\n".join(chunks)
    with db:
        db.execute(
            "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
            " VALUES (?, ?, 'text', ?, 'ready', 1, ?, ?, ?, ?)",
            (sid, nb_id, title, len(full_text), estimate_tokens(full_text), ts, ts),
        )
        db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, ?)", (sid, full_text))
        offset = 0
        for pos, content in enumerate(chunks):
            start = offset
            end = start + len(content)
            db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, nb_id, pos, content, content.lower(), start, end, estimate_tokens(content)),
            )
            offset = end + 2
    return sid


def test_oversized_first_chunk_is_truncated_to_max_tokens(notebook):
    nb_id = notebook["id"]
    long_text = " ".join(f"keyword{i}" for i in range(120))
    db = connect()
    try:
        _insert_source(db, nb_id, "Long doc", [long_text])
        res = retrieve(db, nb_id, "keyword0 keyword1", mode="search", max_tokens=10, neighbors=2)
        assert res.used_tokens <= 10
        for c in res.chunks:
            assert c.char_end - c.char_start == len(c.content)
    finally:
        db.close()


def test_leading_fallback_truncates_oversized_first_chunk(notebook):
    nb_id = notebook["id"]
    long_text = " ".join(f"alpha{i}" for i in range(100))
    db = connect()
    try:
        _insert_source(db, nb_id, "Alpha doc", [long_text])
        res = retrieve(db, nb_id, "completelymissingterm", mode="search", max_tokens=8, neighbors=1)
        assert res.used_tokens <= 8
        for c in res.chunks:
            assert c.char_end - c.char_start == len(c.content)
    finally:
        db.close()


def test_neighbors_never_push_used_tokens_over_max_tokens(notebook):
    nb_id = notebook["id"]
    chunks = [f"topic word paragraph {i} " + ("detail " * 25) for i in range(6)]
    db = connect()
    try:
        _insert_source(db, nb_id, "Multi chunk", chunks)
        res = retrieve(db, nb_id, "paragraph 2", mode="search", top_k=1, max_tokens=60, neighbors=2)
        assert res.used_tokens <= 60
    finally:
        db.close()
