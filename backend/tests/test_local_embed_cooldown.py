from unittest.mock import patch

from app.retrieval import choice, embedding as emb
from app.retrieval.onnx_models import OnnxError


class _FailingOnnx:
    provider = "onnx"
    key = "onnx:bge-m3:1024"
    contextual = False
    price_per_m = None
    batch = 4

    def ready(self):
        return True

    def prepare(self):
        return True

    def embed(self, texts, *, query=False, titles=None):
        raise OnnxError("model load failed")


def test_local_embed_error_records_failure_and_cooldown(notebook):
    nb_id = notebook["id"]
    emb.clear_errors(nb_id)
    fake_nb = type("NB", (), {"reader": _FailingOnnx(), "total": 1, "spec": "onnx:bge-m3"})()
    from app.db import connect
    db = connect()
    try:
        from app.db import new_id, now_iso
        sid = new_id()
        ts = now_iso()
        with db:
            db.execute(
                "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
                " VALUES (?, ?, 'text', 'Doc', 'ready', 1, 5, 2, ?, ?)",
                (sid, nb_id, ts, ts),
            )
            db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
                " VALUES (?, ?, 0, 'hello', 'hello', 0, 5, 2)",
                (sid, nb_id),
            )
    finally:
        db.close()

    with patch.object(choice, "reader_for", return_value=fake_nb):
        done, ok = emb._embed_once(nb_id, _FailingOnnx(), 10)
    assert done == 0 and ok is False
    assert "model load failed" in (emb.last_error(nb_id) or "")
    assert emb._cooling_down(nb_id) is True
    emb.clear_errors(nb_id)
