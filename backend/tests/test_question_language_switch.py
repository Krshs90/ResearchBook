from app.chat.service import question_language
from app.providers.base import ChatMessage


def test_short_english_question_after_vietnamese_does_not_inherit_previous_language():
    history = [
        ChatMessage("user", "Nhân vật chính trong câu chuyện là ai?"),
        ChatMessage("assistant", "Nhân vật chính là Lan."),
    ]
    assert question_language("Compare the two methods", history) is None
    assert question_language("và?", history) == "vi"
    assert question_language("ok", history) == "vi"
