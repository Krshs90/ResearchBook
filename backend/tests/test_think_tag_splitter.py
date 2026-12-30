from app.providers.openai_compat import _ThinkTagSplitter


def _run(chunks):
    s = _ThinkTagSplitter()
    events = []
    for c in chunks:
        events.extend(s.feed(c))
    events.extend(s.flush())
    thinking = "".join(t for k, t in events if k == "thinking")
    answer = "".join(t for k, t in events if k == "token")
    return thinking, answer


def test_leading_think_block_across_split_chunks():
    thinking, answer = _run(["<th", "ink>step 1 ", "step 2</th", "ink>\nFinal answer."])
    assert thinking == "step 1 step 2"
    assert answer == "Final answer."


def test_lone_closing_think_tag():
    thinking, answer = _run(["reasoning text", "</think>\nAnswer here."])
    assert thinking == "reasoning text"
    assert answer == "Answer here."


def test_think_tag_later_in_answer_is_untouched():
    thinking, answer = _run(["Here is an example: ", "<think>not reasoning</think>."])
    assert thinking == ""
    assert answer == "Here is an example: <think>not reasoning</think>."
