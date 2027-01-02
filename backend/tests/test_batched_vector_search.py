"""Tests for batched semantic vector scoring (#136)."""
from __future__ import annotations

import struct

from app.db import connect, new_id
from app.retrieval.base import Scope
from app.retrieval.embedding import EmbeddingRetriever, SCORE_BATCH, _cosine_scores


class _ConstEmbedder:
    key = "onnx:b"
    provider = "onnx"
    price_per_m = None

    def ready(self) -> bool:
        return True

    def embed(self, texts, query=True):
        return [[1.0, 0.0, 0.0, 0.0]], 1


def test_batched_search_matches_full_top_k_with_float32_float16_and_multivector(notebook):
    nb_id = notebook["id"]
    sid = f"src-{new_id()}"
    ts = "2027-01-01T00:00:00Z"
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
            " VALUES (?, ?, 'Doc', 'text', 'ready', 1, ?, ?)",
            (sid, nb_id, ts, ts),
        )
        total = SCORE_BATCH + 25
        expected = []
        for i in range(1, total + 1):
            score = i / total
            cid = conn.execute(
                "INSERT INTO chunks (notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
                " VALUES (?, ?, ?, 0, 1, 'x', 'x', 1)",
                (nb_id, sid, i),
            ).lastrowid
            if i % 3 == 0:
                blob = struct.pack("<4e", score, 0.0, 0.0, 0.0)
                half = 1
            elif i % 5 == 0:
                blob = struct.pack("<4f", 0.1, 0.0, 0.0, 0.0) + struct.pack("<4f", score, 0.0, 0.0, 0.0)
                half = 0
            else:
                blob = struct.pack("<4f", score, 0.0, 0.0, 0.0)
                half = 0
            conn.execute(
                "INSERT INTO chunk_vectors (chunk_id, model, vector, half) VALUES (?, 'onnx:b', ?, ?)",
                (cid, blob, half),
            )
            expected.append((round(score, 4), cid))
        conn.commit()
        expected.sort(reverse=True)
        hits = EmbeddingRetriever(_ConstEmbedder()).search(conn, "q", Scope(nb_id, (sid,)), 10)
        assert [h.chunk_id for h in hits] == [cid for _, cid in expected[:10]]
        assert all(abs(h.score - s) < 1e-3 for h, (s, _) in zip(hits, expected[:10]))

        rows = conn.execute(
            "SELECT v.chunk_id, v.vector, v.half FROM chunk_vectors v JOIN chunks c ON c.id = v.chunk_id"
            " WHERE v.model = 'onnx:b' AND c.source_id = ?",
            (sid,),
        ).fetchall()
        full = sorted(_cosine_scores([1.0, 0.0, 0.0, 0.0], rows), reverse=True)
        assert [cid for _, cid in full[:10]] == [cid for _, cid in expected[:10]]
    finally:
        conn.close()
