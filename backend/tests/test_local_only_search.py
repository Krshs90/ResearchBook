"""Tests for local_only embedder selection (#124)."""
from __future__ import annotations

from app.db import connect
from app.retrieval import choice
from app.retrieval.base import Scope
from app.retrieval.embedding import EmbeddingRetriever
from app.retrieval.local_embed import LocalEmbedder
from app.retrieval.registry import default_retrievers


def _seed_two_chunks(conn, nb_id: str):
    ts = "2027-01-01T00:00:00Z"
    conn.execute(
        "INSERT INTO sources (id, notebook_id, title, type, status, enabled, created_at, updated_at)"
        " VALUES ('src-1', ?, 'Doc', 'text', 'ready', 1, ?, ?)",
        (nb_id, ts, ts),
    )
    for idx, cid in enumerate((101, 102)):
        conn.execute(
            "INSERT INTO chunks (id, notebook_id, source_id, position, char_start, char_end, content, search_text, token_estimate)"
            " VALUES (?, ?, 'src-1', ?, ?, ?, 'hello world', 'hello world', 5)",
            (cid, nb_id, idx, idx * 10, (idx + 1) * 10),
        )
    conn.execute(
        "INSERT INTO chunk_vectors (chunk_id, model, vector, half) VALUES (101, 'openai:text-embedding-3-small', X'00', 0),"
        " (102, 'openai:text-embedding-3-small', X'00', 0),"
        " (101, 'local:fake-local', X'00', 0)"
    )
    conn.commit()


def test_for_notebook_local_only_skips_api_embedder(notebook, monkeypatch):
    nb_id = notebook["id"]
    monkeypatch.setattr(choice.settings, "embedding_provider", "auto")
    api_emb = type("FakeAPI", (), {"key": "openai:text-embedding-3-small", "provider": "openai", "ready": lambda self: True})()
    loc_emb = LocalEmbedder.__new__(LocalEmbedder)
    object.__setattr__(loc_emb, "provider", "local")
    monkeypatch.setattr(
        choice,
        "reader_for",
        lambda conn, nid, env=None, off=None: choice.NotebookEmbedding(api_emb, "openai:text-embedding-3-small", api_emb),
    )
    monkeypatch.setattr(
        choice,
        "from_vector_key",
        lambda vkey, env=None, off=None: api_emb if vkey.startswith("openai:") else loc_emb,
    )
    monkeypatch.setattr(choice, "queryable", lambda emb: True)

    conn = connect()
    try:
        _seed_two_chunks(conn, nb_id)
        normal = choice.for_notebook(conn, nb_id)
        assert normal.searcher is api_emb

        local = choice.for_notebook(conn, nb_id, local_only=True)
        assert local.searcher is loc_emb

        scope = Scope(nb_id, ("src-1",))
        revs = default_retrievers(conn, scope, local_only=True)
        emb_revs = [r for r in revs if isinstance(r, EmbeddingRetriever)]
        assert len(emb_revs) == 1 and emb_revs[0].embedder is loc_emb
    finally:
        conn.close()
