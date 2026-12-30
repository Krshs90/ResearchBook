from app.chat.service import trim_history
from app.providers.base import ChatMessage
from app.providers.errors import MESSAGES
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
