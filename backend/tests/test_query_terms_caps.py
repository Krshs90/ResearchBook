from app.services.vi_text import query_terms


def test_keeps_acronyms_and_mid_sentence_names():
    assert "ai" in query_terms("Ứng dụng AI trong y tế")
    assert "tb" in query_terms("How is TB transmitted?")
    assert "cad" in query_terms("What is the CAD budget?")
    assert "us" in query_terms("US unemployment rate in 1933")
    assert "who" in query_terms("WHO khuyến cáo gì về muối")
    assert "anh" in query_terms("Nước Anh nằm ở đâu")


def test_still_ignores_lowercase_stopwords():
    assert "ai" not in query_terms("ai là tác giả")
