from app.ingest.markup import canonical_encoding, extract_html_file, parse_html
from app.ingest.text import decode_bytes
from app.ingest.url import _decode_html


def test_browser_encoding_aliases():
    assert canonical_encoding("gb2312") == "gb18030"
    assert canonical_encoding("shift_jis") == "cp932"
    assert canonical_encoding("iso-8859-1") == "cp1252"


def test_gb2312_html_decodes_gb18030_chars_without_truncating(tmp_path):
    raw = (
        '<html><head><meta charset="gb2312"></head>'
        "<body><p>朱镕基曾经担任国务院总理，并在经济改革中发挥了重要作用。</p>"
        "<p>后续段落完整保留，确保扩展汉字不会导致整篇文章被截断。</p></body></html>"
    ).encode("gb18030")
    p = tmp_path / "cn.html"
    p.write_bytes(raw)
    doc = extract_html_file(p)
    assert "朱镕基" in doc.text
    assert "后续段落完整保留" in doc.text
    assert "朱镕基" in _decode_html(raw, "gb2312")


def test_shift_jis_html_decodes_cp932_chars():
    raw = '<html><head><meta charset="shift_jis"></head><body><p>髙①</p></body></html>'.encode("cp932")
    root = parse_html(raw)
    assert root is not None
    assert "髙①" in "".join(root.itertext())


def test_xhtml_with_xml_declaration_parses():
    raw = b'<?xml version="1.0" encoding="utf-8"?><html><body><p>Chapter text inside EPUB.</p></body></html>'
    root = parse_html(raw)
    assert root is not None
    assert "Chapter text inside EPUB." in "".join(root.itertext())


def test_cp1252_wins_tie_over_cp1250():
    es = "El año pasado estuvimos en España con el niño pequeño y mañana volvemos allí.".encode("cp1252")
    fr = "Il était près de la fenêtre quand elle est arrivée à Paris avec son frère.".encode("cp1252")
    assert "año" in decode_bytes(es)
    assert "près" in decode_bytes(fr)
