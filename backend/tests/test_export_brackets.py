from app.studio.export import _drop_dangling, export_doc, note_to_markdown


def test_drop_dangling_preserves_code_math_and_non_citation_brackets():
    content = (
        "Dùng `scores[0]` và `np.zeros([64, 64])`.\n\n"
        "```python\n"
        "arr = data[0]\n"
        "x = np.zeros([64, 64])\n"
        "```\n\n"
        "Giá trị là [12, 18] điểm, khoảng [0, 1], đều nói vậy [1-3]. Ý đã xoá [9]."
    )
    out = _drop_dangling(content, {1, 2, 3})
    assert "`scores[0]`" in out
    assert "`np.zeros([64, 64])`" in out
    assert "arr = data[0]" in out
    assert "np.zeros([64, 64])" in out
    assert "là [12, 18] điểm" in out
    assert "khoảng [0, 1]" in out
    assert "đều nói vậy [1][2][3]." in out
    assert "[9]" not in out
    assert "Ý đã xoá." in out


def test_drop_dangling_preserves_reference_list_when_no_citations():
    refs = "[1] Nguyễn Văn An (2021) — Nghiên cứu mẫu."
    assert _drop_dangling(refs, set()) == refs
    note = {
        "id": "n1",
        "title": "Refs",
        "kind": "manual",
        "content": refs,
        "citations": [],
        "updated_at": "2026-12-31T00:00:00Z",
        "meta": {"lang": "vi"},
    }
    assert refs in note_to_markdown(note)
    assert refs in export_doc(note).body
    # Inline dangling citations are still removed even after deleting all sources.
    assert _drop_dangling("- Ý [1]", set()) == "- Ý"
    assert _drop_dangling("Nội dung **đậm** [9].", set()) == "Nội dung **đậm**."


def test_bracketed_year_is_not_a_dangling_citation():
    assert _drop_dangling("Theo Smith [2019], kết quả tốt [1].", {1}) == "Theo Smith [2019], kết quả tốt [1]."
    assert _drop_dangling("Ý [1000] và [1001].", {1000}) == "Ý [1000] và [1001]."
