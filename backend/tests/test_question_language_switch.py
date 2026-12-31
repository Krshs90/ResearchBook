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
    assert question_language("Main results?", history) is None
    assert question_language("Compare results", history) is None


def test_follow_up_without_content_keeps_the_previous_language():
    history = [
        ChatMessage("user", "Quels sont les principaux résultats de cette étude ?"),
        ChatMessage("assistant", "Les résultats montrent une nette amélioration."),
    ]
    assert question_language("ok", history) == "fr"
    assert question_language("Et après ?", history) in ("fr", None)
    assert question_language("Compare the two methods", history) is None
