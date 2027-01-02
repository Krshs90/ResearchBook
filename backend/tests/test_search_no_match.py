from app.db import connect, new_id, now_iso
from app.retrieval import retrieve
from app.routers.retrieval import global_search
from app.services.chunker import estimate_tokens


def test_global_search_returns_empty_for_missing_term(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        sid = new_id()
        ts = now_iso()
        text = "Trees grow tall in tropical forests and produce oxygen."
        with db:
            db.execute(
                "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
                " VALUES (?, ?, 'text', 'Forests', 'ready', 1, ?, ?, ?, ?)",
                (sid, nb_id, len(text), estimate_tokens(text), ts, ts),
            )
            db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, ?)", (sid, text))
            db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
                " VALUES (?, ?, 0, ?, ?, 0, ?, ?)",
                (sid, nb_id, text, text.lower(), len(text), estimate_tokens(text)),
            )
        assert retrieve(db, nb_id, "xylopqvwzz193734", mode="search", fallback_leading=False).chunks == []
        assert global_search(db, "xylopqvwzz193734", 5).hits == []
    finally:
        db.close()
