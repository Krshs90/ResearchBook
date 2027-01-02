from unittest.mock import patch

from app.db import connect, new_id, now_iso
from app.retrieval import embedding as emb
from app.services.chunker import estimate_tokens


def _insert_source(db, nb_id, title, text):
    sid = new_id()
    ts = now_iso()
    with db:
        db.execute(
            "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
            " VALUES (?, ?, 'text', ?, 'ready', 1, ?, ?, ?, ?)",
            (sid, nb_id, title, len(text), estimate_tokens(text), ts, ts),
        )
        db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, ?)", (sid, text))
        db.execute(
            "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
            " VALUES (?, ?, 0, ?, ?, 0, ?, ?)",
            (sid, nb_id, text, text.lower(), len(text), estimate_tokens(text)),
        )


def test_index_status_auto_start_false_does_not_trigger_embedding(client, notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        _insert_source(db, nb_id, "Doc", "Hello world passage.")
    finally:
        db.close()
    st = {"enabled": True, "provider": "openai", "label": "OpenAI", "total": 10, "embedded": 3,
          "phase": "indexing", "downloaded": 0, "download_total": 0, "message": None, "notice": None,
          "embedding": None, "search_label": None}
    with patch.object(emb, "index_status", return_value=st), patch.object(emb, "embed_in_background") as bg:
        r = client.get(f"/api/notebooks/{nb_id}/index-status?auto_start=false")
        assert r.status_code == 200
        assert r.json()["embedded"] == 3
        assert r.json()["total"] == 10
        bg.assert_not_called()

        r2 = client.get(f"/api/notebooks/{nb_id}/index-status")
        assert r2.status_code == 200
        bg.assert_called_once_with(nb_id)
