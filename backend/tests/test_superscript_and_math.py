from app.ingest.markup import html_to_text, parse_html


def test_html_preserves_superscripts_subscripts_and_math():
    raw = b"<html><body><p>3,2 x 10<sup>6</sup> CFU/ml, H<sub>2</sub>O, 10<sup>-5</sup></p><p>Result: <math><mi>r</mi><mo>=</mo><mn>0.85</mn></math></p></body></html>"
    root = parse_html(raw)
    text = html_to_text(root)
    assert "10⁶" in text
    assert "10⁻⁵" in text
    assert "H₂O" in text
    assert "r = 0.85" in text or "r=0.85" in text
