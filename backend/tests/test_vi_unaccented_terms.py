from app.services.vi_text import query_terms


def test_unaccented_vietnamese_keeps_ambiguous_content_words():
    assert "bao" in query_terms("te bao la gi")
    assert "anh" in query_terms("anh sang la gi")
    assert "trong" in query_terms("trong lua nuoc")


def test_accented_compound_term_kept():
    terms = query_terms("từ trường là gì")
    assert "từ" in terms and "trường" in terms
