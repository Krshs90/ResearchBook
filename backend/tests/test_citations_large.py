from app.chat.citations import classify_citations


def test_citations_support_four_and_five_digits():
    used, invalid = classify_citations("Fact [1000] and sources [1001-1002] plus year [2024].", {1000, 1001, 1002})
    assert used == [1000, 1001, 1002]
    assert invalid == [2024]


def test_year_in_group_stays_plain_when_not_in_known():
    used, invalid = classify_citations("Study [1, 2024] and solo [1].", {1, 2})
    assert used == [1]
    assert invalid == []
