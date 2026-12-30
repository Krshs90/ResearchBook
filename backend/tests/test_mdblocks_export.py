from app.studio.mdblocks import inline_runs, parse_blocks, plain
from app.studio.pptx_export import Item, Slide, _Ctx, _Lang, _items_xml, _steps_slide, parse_deck, resolve_theme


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
    assert 'startAt="5"' in xml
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
