from app.retrieval.focus import tokens


def test_vietnamese_words_not_read_as_section_numbers():
    assert "4" not in tokens("Phân tử là gì?")
    assert "4" not in tokens("phần tử hoá học")
    assert "4" not in tokens("tuần tự thực hiện")
    assert "6" not in tokens("tuần sau kiểm tra")


def test_french_un_peu_not_read_as_part_one():
    assert "1" not in tokens("cette partie un peu plus")


def test_real_section_references_still_match():
    assert tokens("phần tư nói gì") == ["phan", "4", "noi", "gi"]
    assert tokens("phan 4") == ["phan", "4"]
    assert tokens("chương IV") == ["chuong", "4"]


def test_decomposed_accents_are_read_like_composed_ones():
    import unicodedata

    assert "4" not in tokens(unicodedata.normalize("NFD", "Phân tử là gì?"))
    assert "4" in tokens(unicodedata.normalize("NFD", "phần tư nói gì"))


def test_expanding_chapter_lists_keeps_the_accents_around_them():
    """Mở rộng "chương 1 và 3" không được bỏ dấu phần còn lại, nếu không "phân tử" lại thành "phần 4"."""
    from app.retrieval.focus import _expand_focus_query

    assert "4" not in tokens(_expand_focus_query("Phân tử là gì?"))
    both = tokens(_expand_focus_query("phân tử ở chương 1 và 3"))
    assert "4" not in both and both[-4:] == ["chuong", "1", "chuong", "3"]
