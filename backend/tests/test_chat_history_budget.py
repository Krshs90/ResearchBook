import json

import pytest
from conftest import wait_for_source
from test_chat import FakeProvider, chat

from app.chat.service import trim_history
from app.main import app
from app.providers.base import ChatMessage, StreamEvent, Usage
from app.providers.errors import MESSAGES
from app.providers.registry import ModelRegistry, get_registry
from app.services import tokencal
from app.services.chunker import estimate_tokens


def test_trim_history_keeps_small_history_unchanged():
    history = [
        ChatMessage("user", "Câu hỏi 1"),
        ChatMessage("assistant", "Trả lời ngắn."),
    ]
    assert trim_history(history, 1000) == history


def test_trim_history_drops_oldest_turns_first():
    history = []
    for i in range(10):
        history.append(ChatMessage("user", f"Question {i}: " + ("word " * 40)))
        history.append(ChatMessage("assistant", f"Answer {i}: " + ("detail " * 180)))
    budget = 1200
    trimmed = trim_history(history, budget)
    assert trimmed
    assert sum(estimate_tokens(m.text) for m in trimmed) <= budget
    assert trimmed[-1].text.startswith("Answer 9:")
    assert trimmed[0].role == "user"


def test_trim_history_shortens_oversized_single_turn():
    history = [
        ChatMessage("user", "Follow up?"),
        ChatMessage("assistant", "x" * 6000),
    ]
    budget = 300
    trimmed = trim_history(history, budget)
    assert trimmed
    assert sum(estimate_tokens(m.text) for m in trimmed) <= budget


def test_trim_history_ten_turns_on_8k_model():
    system_and_turn = 3500
    reserve = 2000
    history = []
    for turn in range(10):
        history_budget = 8000 - reserve - system_and_turn
        trimmed = trim_history(history, history_budget)
        total = system_and_turn + reserve + sum(estimate_tokens(m.text) for m in trimmed)
        assert total <= 8000
        history.append(ChatMessage("user", f"Q{turn} " + ("abc " * 30)))
        history.append(ChatMessage("assistant", f"A{turn} " + ("reply " * 250)))


def test_context_too_long_mentions_new_chat():
    assert "bắt đầu cuộc trò chuyện mới" in MESSAGES["context_too_long"]


class LimitedProvider(FakeProvider):
    """Từ chối mọi request lớn hơn 8.000 token, như gói miễn phí của Groq."""

    limit = 8000
    ratio = 1.0
    refused = 0

    def stream_chat(self, messages, system, model, reasoning_level=None, *, max_output_tokens=None):
        size = int(self.ratio * (estimate_tokens(system) + sum(estimate_tokens(m.text) for m in messages)))
        if size + (max_output_tokens or model.max_output_tokens) > self.limit:
            self.refused += 1
            self.script = [StreamEvent.make_error(self.error("too_large_for_plan", model.model))]
        else:
            self.script = [StreamEvent.token("Chương này kể về một triều đại [1]. " * 50),
                           StreamEvent.make_usage(Usage(size, 450), "stop")]
        return super().stream_chat(messages, system, model, reasoning_level, max_output_tokens=max_output_tokens)


@pytest.mark.parametrize("ratio", [1.0, 1.3])
def test_ten_questions_in_a_row_fit_an_8k_model(client, tmp_path, ratio):
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"models": [
        {"provider": "fake", "model": "small", "label": "Small", "context_window": 131072, "max_output_tokens": 16000,
         "options": {"max_request_tokens": 8000}},
    ]}), encoding="utf-8")
    provider = LimitedProvider()
    provider.ratio = ratio
    registry = ModelRegistry({"fake": provider}, models)
    app.dependency_overrides[get_registry] = lambda: registry
    nid = client.post("/api/notebooks", json={"title": "Dài"}).json()["id"]
    text = "\n\n".join(f"# Chương {i}\n\n" + f"Chương {i} nói về lịch sử và các triều đại. " * 40 for i in range(1, 40))
    sid = client.post(f"/api/notebooks/{nid}/sources/text", json={"title": "Sách", "text": text}).json()["id"]
    wait_for_source(client, sid)
    try:
        for i in range(1, 11):
            _, events = chat(client, nid, question=f"Chương {i} nói về điều gì và có những nhân vật nào?")
            assert events[-1][0] == "done", events[-1]
        if ratio == 1.0:
            assert provider.refused == 0 and len(provider.calls[-1]["messages"]) > 1
    finally:
        client.delete(f"/api/notebooks/{nid}")
        app.dependency_overrides.pop(get_registry, None)
        tokencal.reset_cache()
