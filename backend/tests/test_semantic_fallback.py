from app.db import connect, new_id, now_iso
from app.retrieval.base import Scope
from app.retrieval.embedding import EmbeddingRetriever
from app.services.chunker import estimate_tokens


class _BrokenEmbedder:
    provider = "local"
    key = "local:broken:384:v1"

    def ready(self):
        return True

    def embed(self, texts, *, query=False):
        raise RuntimeError("ONNX runtime OOM")


def test_embedding_retriever_falls_back_on_runtime_error(notebook):
    nb_id = notebook["id"]
    db = connect()
    try:
        sid = new_id()
        ts = now_iso()
        with db:
            db.execute(
                "INSERT INTO sources (id, notebook_id, type, title, status, enabled, char_count, token_estimate, created_at, updated_at)"
                " VALUES (?, ?, 'text', 'Doc', 'ready', 1, 10, 3, ?, ?)",
                (sid, nb_id, ts, ts),
            )
            db.execute("INSERT INTO source_contents (source_id, text) VALUES (?, 'hello world')", (sid,))
            cur = db.execute(
                "INSERT INTO chunks (source_id, notebook_id, position, content, search_text, char_start, char_end, token_estimate)"
                " VALUES (?, ?, 0, 'hello world', 'hello world', 0, 11, ?)",
                (sid, nb_id, estimate_tokens("hello world")),
            )
            db.execute(
                "INSERT INTO chunk_vectors (chunk_id, model, vector, half) VALUES (?, ?, ?, 0)",
                (cur.lastrowid, _BrokenEmbedder.key, b"\x00" * 16),
            )
        retriever = EmbeddingRetriever(_BrokenEmbedder())
        hits = retriever.search(db, "hello", Scope(nb_id, (sid,)), 5)
        assert hits == []
        assert retriever.skipped == "model_error"
    finally:
        db.close()
