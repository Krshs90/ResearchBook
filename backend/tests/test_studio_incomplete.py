"""Tests ensuring Studio rejects truncated or empty outputs (#21)."""
from __future__ import annotations

import asyncio
import pytest

from app.providers.base import StreamEvent, Usage
from app.studio import service


class _FakeProvider:
    def __init__(self, events):
        self._events = events

    async def stream_chat(self, *args, **kwargs):
        for ev in self._events:
            yield ev


def _req(events):
    from types import SimpleNamespace
    return SimpleNamespace(
        provider=_FakeProvider(events),
        model=SimpleNamespace(id="fake", context_window=10000, max_output_tokens=1000),
        reasoning_level="off",
        map_reasoning_level=None,
        lang="vi",
    )


def test_call_rejects_truncated_and_empty_output():
    usage = service._Usage()
    with pytest.raises(service.StudioError) as exc_trunc:
        asyncio.run(service._call(
            _req([StreamEvent.token("partial"), StreamEvent("usage", usage=Usage(), finish_reason="length")]),
            [], usage, 100,
        ))
    assert exc_trunc.value.code == "truncated"

    with pytest.raises(service.StudioError) as exc_empty:
        asyncio.run(service._call(
            _req([StreamEvent.token("   "), StreamEvent("usage", usage=Usage(), finish_reason="stop")]),
            [], usage, 100,
        ))
    assert exc_empty.value.code == "empty"

    ok = asyncio.run(service._call(
        _req([StreamEvent.token("Complete note"), StreamEvent("usage", usage=Usage(), finish_reason="stop")]),
        [], usage, 100,
    ))
    assert ok == "Complete note"
