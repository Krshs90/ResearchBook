"""Tests for per-request query embedding cache (#135)."""
from __future__ import annotations

import struct

from app.db import connect, new_id
from app.retrieval.base import Scope
from app.retrieval.embedding import EmbeddingRetriever, query_embedding_cache


class _FakeEmbedder:
    def __init__(self, key: str):
        self.key = key
        self.provider = "onnx"
        self.price_per_m = None
        self.calls = 0

    def ready(self) -> bool:
        return True

    def embed(self, texts, query=True):
        self.calls += 1
        return [[1.0, 0.0]], 3


def test_query_cache_reuses_same_model_and_isolates_models(notebook):
    nb_id = notebook["id"]
    sid = f"src-{new_id()}"
    ts = "2027-01-01T00:00:00Z"
    vec = struct.pack("<2f", 1.0, 0.0)
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES (?, ?, 'Doc', 'text', 'ready', 1, ?, ?)",
            (sid, nb_id, ts, ts),
        )
        cid = conn.execute(
            "INSERT INTO chunks (notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (?, ?, 0, 0, 5, 'hello', 'hello', 2)",
            (nb_id, sid),
        ).lastrowid
        conn.execute(
            "INSERT INTO chunk_vectors (chunk_id, model, vector, half) VALUES (?, 'onnx:m1', ?, 0), (?, 'onnx:m2', ?, 0)",
            (cid, vec, cid, vec),
        )
        conn.commit()
        scope = Scope(nb_id, (sid,))
        e1 = _FakeEmbedder("onnx:m1")
        e2 = _FakeEmbedder("onnx:m2")
        r1, r2 = EmbeddingRetriever(e1), EmbeddingRetriever(e2)

        with query_embedding_cache():
            for _ in range(4):
                assert len(r1.search(conn, "what is this", scope, 5)) == 1
            assert e1.calls == 1
            assert len(r2.search(conn, "what is this", scope, 5)) == 1
            assert e2.calls == 1

        # Outside the context manager, nothing is cached across requests.
        assert len(r1.search(conn, "what is this", scope, 5)) == 1
        assert e1.calls == 2
    finally:
        conn.close()
