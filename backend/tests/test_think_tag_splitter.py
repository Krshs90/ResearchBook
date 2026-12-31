import asyncio
import json

import httpx
import pytest
from test_chat import FakeProvider, chat, fake, nb  # noqa: F401

from app.providers.base import ChatMessage, StreamEvent, Usage
from app.providers.custom import CustomOpenAIProvider
from app.providers.model_info import ModelInfo
from app.providers.openai_compat import _ThinkTagSplitter
from app.services import quick_ai


def _run(chunks):
    s = _ThinkTagSplitter()
    events = [e for c in chunks for e in s.feed(c)] + s.flush()
    thinking, answer = "", ""
    for e in events:
        if e.type == "rethink":
            thinking, answer = thinking + e.text, ""
        elif e.type == "thinking":
            thinking += e.text
        else:
            answer += e.text
    return thinking, answer


def _split(text, size):
    return [text[i:i + size] for i in range(0, len(text), size)]


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
def test_leading_think_block_across_split_chunks(size):
    assert _run(_split("\n<think>step 1 < 2</think>\n\nFinal answer.", size)) == ("step 1 < 2", "Final answer.")


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
def test_lone_closing_think_tag(size):
    reasoning = "a long chain of thought " * 400
    assert _run(_split(f"{reasoning}</think>\n\nAnswer here.", size)) == (reasoning, "Answer here.")


@pytest.mark.parametrize("text", [
    "Here is an example: <think>not reasoning</think>.",
    "Models close their reasoning with `</think>` before they answer.",
    "1 < 2 and a <thin> tag",
    "  indented answer",
    "<thi",
])
@pytest.mark.parametrize("size", [1, 5, 1000])
def test_tags_later_in_the_answer_are_untouched(text, size):
    assert _run(_split(text, size)) == ("", text)


def test_ordinary_answer_is_shown_word_by_word():
    s = _ThinkTagSplitter()
    assert [[e.text for e in s.feed(w)] for w in ("Ngô ", "Quyền ", "thắng.")] == [["Ngô "], ["Quyền "], ["thắng."]]


def _gateway(parts):
    def handler(_req):
        rows = [{"choices": [{"delta": {"content": p}}]} for p in parts]
        rows.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        body = "".join(f"data: {json.dumps(r)}\n\n" for r in rows) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})

    provider = CustomOpenAIProvider("custom-think", "Think", "key", "http://127.0.0.1:9/v1")
    provider.transport = httpx.MockTransport(handler)
    return provider, ModelInfo(id="custom-think:m", provider="custom-think", model="m", label="m")


@pytest.mark.parametrize("text", ["<think>Tên gì đây?</think>\nLịch sử Việt Nam", "Tên gì đây?\n</think>\n\nLịch sử Việt Nam"])
def test_short_calls_only_get_the_answer(client, text):
    provider, model = _gateway(_split(text, 4))
    assert asyncio.run(quick_ai.complete(provider, model, "s", "p", kind="title", notebook_id=None)) == "Lịch sử Việt Nam"

    async def types():
        return [e.type async for e in provider.stream_chat([ChatMessage("user", "p")], "s", model)]

    assert ("rethink" in asyncio.run(types())) is (not text.startswith("<think>"))


def test_chat_moves_the_text_before_a_lone_tag_to_reasoning(client, fake, nb):  # noqa: F811
    nid, _ = nb
    reasoning = "Cần viết khối <followups> ở cuối."
    fake.script = [
        StreamEvent.token("Cần viết khối "), StreamEvent.token("<followups> ở cuối."), StreamEvent.rethink(reasoning),
        StreamEvent.token("Ngô Quyền thắng [1]."), StreamEvent.token("\n<followups>\n- Vì sao thắng?\n</followups>"),
        StreamEvent.make_usage(Usage(10, 5), "stop"),
    ]
    _, events = chat(client, nid)
    assert ("rethink", {"text": reasoning}) in events
    assert dict(events)["suggestions"]["questions"] == ["Vì sao thắng?"]
    saved = client.get(f"/api/notebooks/{nid}/messages").json()[-1]
    assert saved["content"] == "Ngô Quyền thắng [1]." and saved["thinking"] == reasoning
