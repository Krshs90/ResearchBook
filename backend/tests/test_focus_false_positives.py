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
