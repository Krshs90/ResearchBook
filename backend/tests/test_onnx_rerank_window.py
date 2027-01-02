"""Tests for sliding-window reranking of long passages (#122)."""
from __future__ import annotations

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

    def encode(self, text, pair=None, add_special_tokens=True):
        ids = text.split() + pair.split() if pair is not None else text.split()
        if add_special_tokens:
            ids = ["<cls>"] + ids + ["<sep>"]
        if self.trunc:
            ids = ids[:self.max_tokens]
        return _Enc(ids)

    def encode_batch(self, items):
        return [self.encode(it[0], it[1]) if isinstance(it, tuple) else self.encode(it) for it in items]

    def decode(self, ids, skip_special_tokens=True):
        return " ".join(ids)


def test_rerank_scores_sees_end_of_long_passage(monkeypatch):
    tok = _FakeTokenizer(max_tokens=24)
    spec = onnx_models.MODELS[2]
    model = onnx_models.OnnxModel(**{**spec.__dict__, "max_tokens": 24})

    class _FakeArray:
        def __init__(self, vals):
            self._vals = vals

        def reshape(self, rows, _cols):
            return self

        def __getitem__(self, key):
            return [self._vals[i] for i in range(len(self._vals))]

    def fake_run(m, encodings):
        # Query contains "needle" once, so >=2 means the doc window also contains it.
        return _FakeArray([4.0 if e.ids.count("needle") >= 2 else -4.0 for e in encodings])

    monkeypatch.setattr(onnx_models, "_load", lambda m: (object(), tok, ("input_ids",)))
    monkeypatch.setattr(onnx_models, "_run", fake_run)

    long_doc = " ".join(["filler"] * 60 + ["needle"])
    short_doc = " ".join(["filler"] * 5)
    scores, tokens = onnx_models.rerank_scores(model, "needle", [long_doc, short_doc])
    assert scores[0] > 0.9
    assert scores[1] < 0.1
    assert tokens > 24
