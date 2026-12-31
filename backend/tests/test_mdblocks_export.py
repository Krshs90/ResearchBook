import io
import re
import zipfile

from app.studio.mdblocks import inline_runs, parse_blocks, plain
from app.studio.pptx_export import (
    Item,
    Slide,
    _Ctx,
    _items_xml,
    _Lang,
    _steps_slide,
    build_pptx,
    parse_deck,
    resolve_theme,
)


def test_headings_preserve_trailing_hash_without_space():
    blocks = parse_blocks("## So sánh C và C#\n\n## Title ##")
    assert [b.text for b in blocks] == ["So sánh C và C#", "Title"]
    deck = parse_deck("## So sánh C và C#\n\n- A", set())
    assert deck.slides[0].title == "So sánh C và C#"


def test_inline_code_preserves_backslashes():
    assert plain(r"`\d+\.\d+`") == r"\d+\.\d+"
    assert plain(r"`D:\_backup\.config`") == r"D:\_backup\.config"
    runs = inline_runs(r"Use `\d+` and \*not italic\*")
    assert any(r.code and r.text == r"\d+" for r in runs)
    assert "".join(r.text for r in runs) == r"Use \d+ and *not italic*"


def test_indented_fenced_code_block_under_list_item():
    md = "1. First step\n    ```python\n    print(1)\n    ```\n"
    blocks = parse_blocks(md)
    assert [b.kind for b in blocks] == ["number", "code"]
    assert blocks[1].text == "print(1)"


def test_pptx_preserves_list_start_at_and_step_numbers():
    ctx = _Ctx(resolve_theme("clean"), _Lang("vi"), "vi", "Deck")
    xml = _items_xml([Item("Five", bullet=False, marker="5."), Item("Six", bullet=False, marker="6.")], 18, ctx)
    assert xml.count('startAt="5"') == 2
    slide = Slide(
        title="Steps",
        items=[
            Item("A", bullet=False, marker="5."),
            Item("B", bullet=False, marker="6."),
            Item("C", bullet=False, marker="7."),
            Item("D", bullet=False, marker="8."),
        ],
    )
    step_xml = _steps_slide(slide, ctx)
    assert step_xml is not None
    for n in ("5", "6", "7", "8"):
        assert f">{n}</a:t>" in step_xml


def test_code_keeps_the_formatting_around_it():
    runs = inline_runs("**Dùng `x_1` ngay** và [`foo`](https://a.b)")
    assert [(r.text, r.bold, r.code, r.url) for r in runs] == [
        ("Dùng ", True, False, None), ("x_1", True, True, None), (" ngay", True, False, None),
        (" và ", False, False, None), ("foo", False, True, "https://a.b"),
    ]
    assert plain(r"\`không phải mã\`") == "`không phải mã`"


def test_list_code_keeps_tabs_and_the_list_goes_on():
    md = "- a\n    - b\n        ```make\n        all:\n        \tgcc a.c\n        ```\n    - c"
    assert [(b.kind, b.level, b.text) for b in parse_blocks(md)] == [
        ("bullet", 0, "a"), ("bullet", 1, "b"), ("code", 0, "all:\n\tgcc a.c"), ("bullet", 1, "c"),
    ]


def _numbering(md):
    deck = build_pptx({"id": "n", "title": "T", "content": md, "kind": "presentation", "citations": [], "meta": {}})
    data = deck if isinstance(deck, bytes) else deck[0]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[0]))
        found = [re.findall(r"<a:buAutoNum[^>]*?(?: startAt=\"(\d+)\")?/>", z.read(n).decode()) for n in slides]
    return [starts for starts in found if starts]


def test_long_list_goes_on_counting_on_the_next_slide():
    md = "# T\n\n## Dài\n\n" + "\n".join(f"{i}. Việc {i} " + "nội dung dài " * 18 for i in range(1, 15))
    slides = _numbering(md)
    assert len(slides) > 1 and sum(map(len, slides)) == 14
    shown = 1
    for starts in slides:
        assert set(starts) == {str(shown) if shown > 1 else ""}
        shown += len(starts)


def test_repeated_numbers_still_count_up():
    deck = parse_deck("## Bước\n\n1. a\n1. b\n   - con\n1. c\n\nchữ\n\n1. d", set())
    assert [i.marker for i in deck.slides[0].items] == ["1.", "2.", "", "3.", "", "1."]
