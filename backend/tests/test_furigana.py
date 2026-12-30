import sys
import types
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from app.ingest.markup import extract_html_file, html_to_text, parse_html
from app.ingest.office import extract_xlsx
from app.ingest.word import _iter_runs


def test_xlsx_skips_phonetic_runs(tmp_path: Path):
    xlsx = tmp_path / "furigana.xlsx"
    with zipfile.ZipFile(xlsx, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
            "</Relationships>",
        )
        z.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<si><t>氏名</t><rPh sb="0" eb="2"><t>シメイ</t></rPh></si>'
            "<si><t>日本語のテスト文書です</t></si>"
            "</sst>",
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1">'
            '<c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="inlineStr"><is><t>東京</t><rPh sb="0" eb="2"><t>トウキョウ</t></rPh></is></c>'
            '<c r="C1" t="s"><v>1</v></c>'
            "</row></sheetData></worksheet>",
        )

    text = extract_xlsx(xlsx).text
    assert "氏名" in text
    assert "シメイ" not in text
    assert "東京" in text
    assert "トウキョウ" not in text


def test_html_and_markup_skip_rt_and_rp(tmp_path: Path):
    html = (
        "<!doctype html><html><body>"
        "<p>私は<ruby>東京<rp>(</rp><rt>とうきょう</rt><rp>)</rp></ruby>に住んでいます。"
        "これはテスト用の日本語の文章です。</p>"
        "</body></html>"
    )
    root = parse_html(html.encode("utf-8"))
    expected = "私は東京に住んでいます。これはテスト用の日本語の文章です。"
    assert html_to_text(root) == expected

    page = tmp_path / "ruby.html"
    page.write_text(html, encoding="utf-8")
    assert extract_html_file(page).text == expected


def test_word_iter_runs_reads_ruby_base_and_skips_rt(monkeypatch):
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def qn(tag: str) -> str:
        _, local = tag.split(":", 1)
        return f"{{{w_ns}}}{local}"

    class FakeRun:
        def __init__(self, el, parent):
            self.text = "".join(t.text or "" for t in el.findall(f"{{{w_ns}}}t"))
            self.parent = parent

    ns_mod = types.SimpleNamespace(qn=qn)
    run_mod = types.SimpleNamespace(Run=FakeRun)
    monkeypatch.setitem(sys.modules, "docx", types.ModuleType("docx"))
    monkeypatch.setitem(sys.modules, "docx.oxml", types.ModuleType("docx.oxml"))
    monkeypatch.setitem(sys.modules, "docx.oxml.ns", ns_mod)
    monkeypatch.setitem(sys.modules, "docx.text", types.ModuleType("docx.text"))
    monkeypatch.setitem(sys.modules, "docx.text.run", run_mod)

    xml = etree.fromstring(
        f'<w:p xmlns:w="{w_ns}">'
        "<w:ruby>"
        "<w:rubyPr/>"
        "<w:rt><w:r><w:t>とうきょう</w:t></w:r></w:rt>"
        "<w:rubyBase><w:r><w:t>東京</w:t></w:r></w:rubyBase>"
        "</w:ruby>"
        '<w:hyperlink><w:r><w:t>へ</w:t></w:r>'
        "<w:ruby><w:rt><w:r><w:t>いく</w:t></w:r></w:rt>"
        "<w:rubyBase><w:r><w:t>行く</w:t></w:r></w:rubyBase></w:ruby>"
        "</w:hyperlink>"
        "</w:p>"
    )
    assert "".join(r.text for r in _iter_runs(xml, object())) == "東京へ行く"


def test_word_extract_docx_with_ruby(tmp_path: Path):
    docx = pytest.importorskip("docx")
    from docx.oxml import parse_xml

    from app.ingest.word import extract_docx

    doc = docx.Document()
    p = doc.add_paragraph("これはテスト用の日本語の文章です。確認のために十分な長さがあります。")
    p._p.append(
        parse_xml(
            '<w:ruby xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:rt><w:r><w:t>とうきょう</w:t></w:r></w:rt>"
            "<w:rubyBase><w:r><w:t>東京</w:t></w:r></w:rubyBase>"
            "</w:ruby>"
        )
    )
    path = tmp_path / "ruby.docx"
    doc.save(path)

    text = extract_docx(path).text
    assert "東京" in text
    assert "とうきょう" not in text


def test_word_reads_ruby_inside_a_run_like_word_writes_it(tmp_path: Path):
    docx = pytest.importorskip("docx")
    from docx.oxml import parse_xml

    from app.ingest.word import extract_docx

    ruby = (
        '<w:ruby><w:rubyPr><w:rubyAlign w:val="distributeSpace"/></w:rubyPr>'
        "<w:rt><w:r><w:t>とうきょう</w:t></w:r></w:rt>"
        "<w:rubyBase><w:r><w:t>東京</w:t></w:r></w:rubyBase></w:ruby>"
    )

    def run(inner: str):
        return parse_xml(
            f'<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{inner}</w:r>'
        )

    doc = docx.Document()
    doc.add_paragraph("これはテスト用の日本語の文章です。確認のために十分な長さがあります。")
    p = doc.add_paragraph("私は")
    p._p.append(run(ruby))
    p.add_run("に住む")
    doc.add_paragraph()._p.append(run(ruby))
    doc.add_paragraph()._p.append(run(f"<w:rPr><w:b/></w:rPr><w:t>前</w:t>{ruby}<w:t>後</w:t>"))
    doc.add_table(1, 1).cell(0, 0).paragraphs[0]._p.append(run(ruby))
    path = tmp_path / "ruby-in-run.docx"
    doc.save(path)

    blocks = extract_docx(path).text.split("\n\n")
    assert blocks[1:] == ["私は東京に住む", "東京", "**前**東京**後**", "| 東京 |"]
