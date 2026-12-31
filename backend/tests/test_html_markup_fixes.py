from app.ingest.markup import extract_html_file


def test_keeps_full_page_form_wrapper(tmp_path):
    p = tmp_path / "aspnet.html"
    p.write_text(
        "<html><body><form><p>Main article body with plenty of useful text for readers.</p></form>"
        "<footer>Copyright</footer></body></html>",
        encoding="utf-8",
    )
    doc = extract_html_file(p)
    assert "Main article body" in doc.text
    assert "Copyright" not in doc.text


def test_keeps_article_header_but_drops_site_header(tmp_path):
    p = tmp_path / "wp.html"
    p.write_text(
        "<html><body><header>Site Nav Menu</header>"
        "<article><header><h1>Post Headline</h1><p>By Jane Doe</p></header>"
        "<p>Body text of the post goes right here and is long enough.</p></article>"
        "<footer>Site Footer</footer></body></html>",
        encoding="utf-8",
    )
    doc = extract_html_file(p)
    assert "Post Headline" in doc.text
    assert "By Jane Doe" in doc.text
    assert "Site Nav Menu" not in doc.text
    assert "Site Footer" not in doc.text


def test_keeps_table_caption_and_pre_br_newlines(tmp_path):
    p = tmp_path / "doc.html"
    p.write_text(
        "<html><body><table><caption>Quarterly Revenue</caption><tr><th>Q1</th></tr><tr><td>100</td></tr></table>"
        "<pre>line1<br>line2<br/>line3</pre></body></html>",
        encoding="utf-8",
    )
    doc = extract_html_file(p)
    assert "Quarterly Revenue" in doc.text
    assert doc.text.index("Quarterly Revenue") < doc.text.index("| Q1 |")
    assert "line1\nline2\nline3" in doc.text


def test_small_forms_are_still_left_out(tmp_path):
    p = tmp_path / "forms.html"
    body = "<p>Main article body with plenty of useful text for readers of this page.</p>" * 3
    p.write_text(
        "<html><body><form id='page'><nav>Home menu</nav>" + body + "</form>"
        "<form id='search'><label>Search this site</label></form>"
        "<script>" + "var state = 1; " * 200 + "</script></body></html>",
        encoding="utf-8",
    )
    text = extract_html_file(p).text
    assert text.count("Main article body") == 3
    assert "Search this site" not in text and "Home menu" not in text


def test_page_split_over_several_forms_is_read(tmp_path):
    p = tmp_path / "many.html"
    part = "<form><p>Section with useful text for the readers of this page.</p></form>"
    p.write_text("<html><body>" + part * 3 + "</body></html>", encoding="utf-8")
    assert extract_html_file(p).text.count("Section with useful text") == 3
