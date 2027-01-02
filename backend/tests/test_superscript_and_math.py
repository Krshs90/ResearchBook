from app.ingest.markup import html_to_text, parse_html


def test_html_preserves_superscripts_subscripts_and_math():
    raw = b"<html><body><p>3,2 x 10<sup>6</sup> CFU/ml, H<sub>2</sub>O, 10<sup>-5</sup></p><p>Result: <math><mi>r</mi><mo>=</mo><mn>0.85</mn></math></p></body></html>"
    root = parse_html(raw)
    text = html_to_text(root)
    assert "10⁶" in text
    assert "10⁻⁵" in text
    assert "H₂O" in text
    assert "r = 0.85" in text or "r=0.85" in text


def _text(inner: str) -> str:
    return html_to_text(parse_html(f"<html><body><p>{inner}</p></body></html>".encode()))


def test_ordinals_and_footnote_marks_stay_plain_text():
    assert _text("the 4<sup>th</sup> edition") == "the 4th edition"
    assert _text("1<sup>er</sup> chapitre") == "1er chapitre"
    assert _text("fact<sup><a href='#r1'>[1]</a></sup> next") == "fact[1] next"


def test_exponent_expressions_and_unicode_minus():
    assert _text("x<sup>k+1</sup>") == "x^k+1"
    assert _text("10<sup>\u22125</sup>") == "10⁻⁵"


def test_math_is_not_repeated_by_its_latex_annotation():
    math = ("<math><semantics><mrow><mi>x</mi><mo>=</mo><mn>2</mn></mrow>"
            "<annotation encoding='application/x-tex'>{\\displaystyle x=2}</annotation></semantics></math> end")
    assert _text(math) == "x=2 end"
