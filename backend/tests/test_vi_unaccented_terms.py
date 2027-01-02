from app.services.vi_text import query_terms


def test_unaccented_vietnamese_keeps_ambiguous_content_words():
    assert "bao" in query_terms("te bao la gi")
    assert "anh" in query_terms("anh sang la gi")
    assert "trong" in query_terms("trong lua nuoc")


def test_accented_compound_term_kept():
    terms = query_terms("từ trường là gì")
    assert "từ" in terms and "trường" in terms


def test_question_with_only_common_accents_still_drops_stopwords():
    """"Có gì trong sách" chỉ có dấu sắc / huyền nhưng vẫn là câu gõ đủ dấu."""
    assert "trong" not in query_terms("Có gì trong sách", lang="vi")


def test_unaccented_rule_works_together_with_acronyms():
    terms = query_terms("te bao ung thu va AI")
    assert "bao" in terms and "ai" in terms
