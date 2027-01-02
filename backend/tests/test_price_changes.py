"""Giá đổi theo ngày và token ghi cache của Gemini 4 (#17)."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
from test_long_context_cache_pricing import _model
from test_providers import collect, make, sse_body

from app.providers import pricing
from app.providers.gemini import GeminiProvider
from app.providers.model_info import ModelInfo
from app.providers.pricing import estimate_cost, parse_price, usage_cost
from app.studio.service import _Usage

BEFORE, START = dt.date(2027, 1, 11), dt.date(2027, 1, 12)
M = 1_000_000


def _price(raw):
    price, err = parse_price(raw)
    assert err is None, err
    return price


def _set_today(monkeypatch, day):
    monkeypatch.setattr(pricing, "_today", lambda: day)


def test_price_doubles_on_the_start_date():
    # Số liệu trong issue #17 (Gemini 3.8 Flash).
    p = _price({"input": 0.75, "output": 3.75, "cached_input": 0.075,
                "changes": [{"from": "2027-01-01", "input": 1.5, "output": 7.5, "cached_input": 0.15}]})
    assert estimate_cost(p, M, M, day=dt.date(2026, 12, 31)) == 4.5
    assert estimate_cost(p, M, M, day=dt.date(2027, 1, 1)) == 9.0
    assert estimate_cost(p, M, 0, cached_input_tokens=M, day=dt.date(2027, 1, 1)) == 0.15


def test_bundled_gemini_flash_uses_the_2027_price():
    assert estimate_cost(_price(_model("gemini", "gemini-3.8-flash")["price"]), M, M) == 9.0


def test_later_changes_keep_earlier_ones_in_any_order():
    p = _price({"input": 1, "output": 2, "changes": [{"from": "2027-03-01", "output": 5},
                                                     {"from": "2027-02-01", "input": 3, "cache_write": 4}]})
    assert (p.on(dt.date(2027, 1, 31)).input, p.on(dt.date(2027, 1, 31)).output) == (1, 2)
    assert (p.on(dt.date(2027, 2, 1)).input, p.on(dt.date(2027, 2, 1)).output) == (3, 2)
    march = p.on(dt.date(2027, 3, 1))
    assert (march.input, march.output, march.cache_write) == (3, 5, 4)


@pytest.mark.parametrize("changes, field", [
    ({"from": "2027-01-12"}, "price.changes"),
    (["2027-01-12"], "price.changes"),
    ([{"cache_write": 1}], "price.changes[0].from"),
    ([{"from": "12/01/2027", "cache_write": 1}], "price.changes[0].from"),
    ([{"from": 20270112, "cache_write": 1}], "price.changes[0].from"),
    ([{"from": "2027-01-12"}, {"from": "2027-02-12", "cache_write": -1}], "price.changes[1].cache_write"),
])
def test_bad_changes_are_reported(changes, field):
    price, err = parse_price({"input": 1, "output": 2, "changes": changes})
    assert price is None and f'"{field}"' in str(err)


def test_as_dict_returns_only_todays_price(monkeypatch):
    # /api/models trả as_dict() cho giao diện.
    neon = _price(_model("gemini", "gemini-4-neon")["price"])
    _set_today(monkeypatch, BEFORE)
    assert neon.as_dict() == {"input": 3.0, "output": 15.0, "cached_input": 0.15}
    _set_today(monkeypatch, START)
    assert neon.as_dict() == {"input": 3.0, "output": 15.0, "cached_input": 0.15, "cache_write": 3.75}


def _usage(model: str, prompt: int, cached: int | None = None):
    um = {"promptTokenCount": prompt, "candidatesTokenCount": 100}
    if cached is not None:
        um["cachedContentTokenCount"] = cached
    body = sse_body([(None, {"candidates": [{"content": {"parts": [{"text": "Ok"}]}, "finishReason": "STOP"}],
                             "usageMetadata": um})])
    info = ModelInfo(id=f"gemini:{model}", provider="gemini", model=model, label=model,
                     price=_price(_model("gemini", model)["price"]))
    return collect(make(GeminiProvider, lambda r: httpx.Response(200, content=body)), info)[-1], info


@pytest.mark.parametrize("model", ["gemini-helium", "gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon",
                                   "gemini-4-argon"])
def test_gemini_4_cache_writes_cost_more_from_12_january(monkeypatch, model):
    _set_today(monkeypatch, BEFORE)
    ev, info = _usage(model, 10_000, 4_000)
    old = usage_cost(info.price, ev.usage.as_dict())
    assert ev.usage.cache_write_tokens is None

    _set_today(monkeypatch, START)
    ev, info = _usage(model, 10_000, 4_000)
    assert ev.usage.cache_write_tokens == 6_000  # phần chưa đọc từ cache
    rate = info.price.input
    assert usage_cost(info.price, ev.usage.as_dict()) == pytest.approx(old + 6_000 * rate * 0.25 / M, abs=1e-6)


@pytest.mark.parametrize("model, prompt, cached", [
    ("gemini-4-neon", 4_095, None),        # ngắn hơn mức được cache
    ("gemini-4-neon", 10_000, 10_000),     # đọc hết từ cache
    ("gemini-3.8-flash", 10_000, None),    # Gemini 3 không đổi
])
def test_no_cache_write_when_nothing_is_charged(monkeypatch, model, prompt, cached):
    _set_today(monkeypatch, START)
    assert _usage(model, prompt, cached)[0].usage.cache_write_tokens is None


def test_short_calls_are_not_added_up_to_a_cache_write(monkeypatch):
    # Studio / OCR cộng token của nhiều lần gọi: mức 4.096 token phải xét theo từng lần.
    _set_today(monkeypatch, START)
    total = _Usage()
    for prompt in (3_000, 3_000, 5_000):
        ev, info = _usage("gemini-4-neon", prompt)
        total.add(ev)
    assert total.data["input_tokens"] == 11_000 and total.data["cache_write_tokens"] == 5_000
    assert usage_cost(info.price, total.data) == pytest.approx((6_000 * 3 + 5_000 * 3.75 + 300 * 15) / M)
