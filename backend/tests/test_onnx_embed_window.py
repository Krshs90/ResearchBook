"""Tests for overlapping-window embedding of long passages (#121)."""
from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")

from app.retrieval import onnx_models


class _Enc:
    def __init__(self, ids):
        self.ids = ids


class _FakeTokenizer:
    def __init__(self, max_tokens: int):
        self.max_tokens = max_tokens
        self.trunc = True

    def no_truncation(self):
        self.trunc = False

    def enable_truncation(self, max_length: int):
        self.max_tokens = max_length
        self.trunc = True

    def encode(self, text, add_special_tokens=True):
        ids = text.split()
        if add_special_tokens:
            ids = ["<cls>"] + ids + ["<sep>"]
        if self.trunc:
            ids = ids[:self.max_tokens]
        return _Enc(ids)

    def encode_batch(self, items):
        return [self.encode(t) for t in items]

    def decode(self, ids, skip_special_tokens=True):
        return " ".join(ids)


def test_embed_texts_pools_end_of_long_passage(monkeypatch):
    tok = _FakeTokenizer(max_tokens=20)
    spec = onnx_models.MODELS[0]
    model = onnx_models.OnnxModel(**{**spec.__dict__, "max_tokens": 20})

    def fake_run(m, encodings):
        rows = [[1.0, 1.0] if "TAILCODE" in e.ids else [1.0, 0.0] for e in encodings]
        return np.array(rows, dtype=float)

    monkeypatch.setattr(onnx_models, "_load", lambda m: (object(), tok, ("input_ids",)))
    monkeypatch.setattr(onnx_models, "_run", fake_run)

    long_text = " ".join(["12345"] * 50 + ["TAILCODE"])
    short_text = "12345 67890"
    vecs, tokens = onnx_models.embed_texts(model, [long_text, short_text])
    assert len(vecs) == 2
    assert tokens > 20
    assert abs(vecs[1][1]) < 1e-9
    assert vecs[0][1] > 0.05
    assert abs(float(np.linalg.norm(vecs[0])) - 1.0) < 1e-6
