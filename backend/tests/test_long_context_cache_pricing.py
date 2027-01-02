"""Tests for long-context cached-token pricing (#18)."""
from __future__ import annotations

import json
from pathlib import Path

from app.providers.pricing import estimate_cost, parse_price


def _model(provider: str, model_id: str) -> dict:
    data = json.loads((Path(__file__).resolve().parents[1] / "models.json").read_text(encoding="utf-8"))
    return next(m for m in data["models"] if m["provider"] == provider and m["model"] == model_id)


def test_long_context_cached_rates_match_issue_table():
    haiku, err = parse_price(_model("anthropic", "claude-haiku-5-5")["price"])
    assert err is None
    assert estimate_cost(haiku, 110_000, 0, cache_write_tokens=110_000) == 0.06875
    assert estimate_cost(haiku, 110_000, 0, cached_input_tokens=110_000) == 0.0055

    gpt62, err = parse_price(_model("openai", "gpt-6.2-astra")["price"])
    assert err is None
    assert estimate_cost(gpt62, 200_000, 0, cache_write_tokens=200_000) == 2.0

    gpt63, err = parse_price(_model("openai", "gpt-6.3-astra")["price"])
    assert err is None
    assert estimate_cost(gpt63, 300_000, 0, cached_input_tokens=300_000) == 0.24


def test_gpt54_gpt55_have_no_cache_write_or_explicit_cache():
    for mid in ("gpt-5.4", "gpt-5.5"):
        m = _model("openai", mid)
        assert "cache_write" not in m["price"]
        assert not (m.get("options") or {}).get("explicit_cache")
