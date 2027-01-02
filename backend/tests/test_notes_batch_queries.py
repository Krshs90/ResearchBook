import json

from app.db import connect, new_id, now_iso
from app.services.chunker import estimate_tokens


def test_list_notes_batches_citation_queries(client, notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        sid = new_id()
        ts = now_iso()
        text = "Sample passage for citation batching."
        with db:
            db.execute(
                "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
                " VALUES (?, ?, 'text', 'Source', 'ready', 1, ?, ?, ?, ?)",
                (sid, nb_id, len(text), estimate_tokens(text), ts, ts),
            )
            db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, ?)", (sid, text))
            cid = db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
                " VALUES (?, ?, 0, ?, ?, 0, ?, ?)",
                (sid, nb_id, text, text.lower(), len(text), estimate_tokens(text)),
            ).lastrowid
            cite = json.dumps([{"n": 1, "chunk_id": cid, "source_id": sid, "source_title": "Source", "quote": text}])
            for i in range(20):
                db.execute(
                    "INSERT INTO notes (id, notebook_id, kind, title, content, citations, created_at, updated_at)"
                    " VALUES (?, ?, 'summary', ?, 'body [1]', ?, ?, ?)",
                    (new_id(), nb_id, f"Note {i}", cite, ts, ts),
                )
        queries = []
        db.set_trace_callback(lambda sql: queries.append(sql) if sql.lstrip().upper().startswith("SELECT") else None)
        from app.routers.notes import list_notes
        out = list_notes(nb_id, db)
        db.set_trace_callback(None)
        assert len(out) == 20
        assert all(n.citations and n.citations[0]["chunk_id"] == cid for n in out)
        # Previously 62 SELECTs (2 + 3 * 20); now 5 (notebook + notes + chunks + sources + page_labels).
        assert len(queries) <= 6, f"too many SELECTs: {len(queries)}"
    finally:
        db.close()
