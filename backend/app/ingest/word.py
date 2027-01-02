"""Trích văn bản từ DOCX bằng python-docx.

Giữ thứ tự đoạn văn và bảng; tiêu đề (Heading 1-6, Title) chuyển thành markdown "#" để bộ
chia đoạn nhận biết mục; mục danh sách thành "- ". Định dạng chữ trong đoạn được giữ dạng
Markdown để trình đọc nguồn hiển thị đúng: **in đậm**, *in nghiêng*, <u>gạch chân</u>,
~~gạch ngang~~ (tiêu đề không cần in đậm thêm vì đã là tiêu đề).
"""

from __future__ import annotations

import re
import zipfile
from copy import deepcopy
from functools import cache
from pathlib import Path

from ..i18n import tr
from .base import ExtractedDoc, IngestError, clean_text, has_meaningful_text

_HEADING_LEVEL = re.compile(r"(\d)")

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WRAPPERS = {_W + tag for tag in ("ins", "moveTo", "sdt", "sdtContent", "hyperlink", "fldSimple", "smartTag",
                                  "customXml")}
_NOTE_PARTS = {"footnotes": "footnote", "endnotes": "endnote"}
_ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
          (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))


def _iter_children(container, *tags: str):
    wanted = {_W + tag for tag in tags}
    for child in container:
        if child.tag in wanted:
            yield child
        elif child.tag in _WRAPPERS and not _is_skipped_control(child):
            yield from _iter_children(child, *tags)


def _is_skipped_control(element) -> bool:
    if element.tag != _W + "sdt":
        return False
    placeholder = element.find(f"{_W}sdtPr/{_W}showingPlcHdr")
    gallery = element.find(f"{_W}sdtPr/{_W}docPartObj/{_W}docPartGallery")
    shows_placeholder = placeholder is not None and placeholder.get(_W + "val") not in ("0", "false", "off")
    is_table_of_contents = gallery is not None and gallery.get(_W + "val") == "Table of Contents"
    return shows_placeholder or is_table_of_contents


def _roman(number: int) -> str:
    numeral = ""
    for value, letters in _ROMAN:
        numeral += letters * (number // value)
        number %= value
    return numeral


class _Notes:
    def __init__(self, document):
        from docx.oxml import parse_xml
        from lxml import etree

        self.document = document
        self.pending: list[str] = []
        self.count = {"footnote": 0, "endnote": 0}
        self.bodies: dict[tuple[str, str | None], object] = {}
        for rel in document.part.rels.values():
            kind = _NOTE_PARTS.get(rel.reltype.rsplit("/", 1)[-1])
            if kind is None or rel.is_external:
                continue
            try:
                root = parse_xml(rel.target_part.blob)
            except etree.XMLSyntaxError:
                continue
            for note in root.iter(_W + kind):
                self.bodies[kind, note.get(_W + "id")] = note

    def collect(self, run) -> None:
        for kind in self.count:
            for reference in run.iter(f"{_W}{kind}Reference"):
                body = self.bodies.get((kind, reference.get(_W + "id")))
                if body is None:
                    continue
                self.count[kind] += 1
                number = self.count[kind]
                label = str(number) if kind == "footnote" else _roman(number)
                text = " ".join(" ".join(_read_blocks(body, self.document)).split())
                if text:
                    self.pending.append(f"[{label}] {text}")

    def take_pending(self) -> list[str]:
        notes, self.pending = self.pending, []
        return notes


def _heading_level(style_name: str, style_id: str) -> int | None:
    for name in (style_name, style_id):
        low = name.lower()
        if low == "title":
            return 1
        if low.startswith("heading"):
            m = _HEADING_LEVEL.search(low)
            return min(int(m.group(1)), 6) if m else 1
    return None


def _flag(run, attr: str, para_font) -> bool:
    """Thuộc tính chữ của một run, kể cả kế thừa từ kiểu ký tự hoặc kiểu đoạn văn."""
    value = getattr(run, attr, None)
    if value is None and run.style is not None:
        value = getattr(run.style.font, attr, None)
    if value is None and para_font is not None:
        value = getattr(para_font, attr, None)
    return bool(value)


def _underlined(run) -> bool:
    u = run.underline  # True / False / None / WD_UNDERLINE.<kiểu> (NONE = 0)
    return u is True or (u not in (None, False) and getattr(u, "value", 1) != 0)


def _run_marks(run, para_font) -> tuple[bool, bool, bool, bool]:
    font = run.font
    return (
        _flag(run, "bold", para_font),
        _flag(run, "italic", para_font),
        _underlined(run),
        bool(font.strike or font.double_strike),
    )


def _wrap(text: str, bold: bool, italic: bool, underline: bool, strike: bool) -> str:
    """Bọc một đoạn chữ cùng định dạng; khoảng trắng ở hai đầu để ngoài dấu (Markdown yêu cầu)."""
    core = text.strip()
    if not core:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    if underline:
        core = f"<u>{core}</u>"
    if strike:
        core = f"~~{core}~~"
    if bold and italic:
        core = f"***{core}***"
    elif bold:
        core = f"**{core}**"
    elif italic:
        core = f"*{core}*"
    return f"{lead}{core}{trail}"


def _iter_runs(container, parent):
    """Duyệt các w:r theo thứ tự, lấy phần chữ gốc của w:rubyBase và bỏ qua w:rt (furigana)."""
    from docx.oxml.ns import qn
    from docx.text.run import Run

    r_tag = qn("w:r")
    rpr_tag = qn("w:rPr")
    ruby_tag = qn("w:ruby")
    ruby_base_tag = qn("w:rubyBase")
    for child in container:
        if child.tag == r_tag and child.find(ruby_tag) is None:
            yield Run(child, parent)
        elif child.tag == r_tag:
            for i, sub in enumerate(child):
                if sub.tag == ruby_tag:
                    yield from _iter_runs([sub], parent)
                elif sub.tag != rpr_tag:
                    part = deepcopy(child)
                    for j, other in reversed(list(enumerate(part))):
                        if j != i and other.tag != rpr_tag:
                            part.remove(other)
                    yield Run(part, parent)
        elif child.tag in _WRAPPERS and not _is_skipped_control(child):
            yield from _iter_runs(child, parent)
        elif child.tag == ruby_tag:
            for sub in child:
                if sub.tag == ruby_base_tag:
                    yield from _iter_runs(sub, parent)


def _inline_markdown(paragraph, plain: bool, notes: _Notes | None = None) -> str:
    """Nội dung đoạn văn kèm định dạng chữ. plain=True: bỏ định dạng (vd. tiêu đề)."""
    style = None if plain else paragraph.style
    para_font = style.font if style is not None else None
    pieces: list[tuple[str, tuple[bool, bool, bool, bool]]] = []
    for run in _iter_runs(paragraph._p, paragraph):
        if notes is not None:
            notes.collect(run._r)
        text = run.text
        if not text:
            continue
        va = run._r.find(f"{_W}rPr/{_W}vertAlign")
        if va is not None:
            val = va.get(_W + "val")
            if val == "superscript" and all(c in "0123456789+-=()n" for c in text):
                text = text.translate(str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ"))
            elif val == "subscript" and all(c in "0123456789+-=()" for c in text):
                text = text.translate(str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎"))
        marks = (False, False, False, False) if plain else _run_marks(run, para_font)
        # Gộp các run liền nhau có cùng định dạng (Word hay cắt chữ thành nhiều run).
        if pieces and pieces[-1][1] == marks:
            pieces[-1] = (pieces[-1][0] + text, marks)
        else:
            pieces.append((text, marks))
    out = "".join(_wrap(t, *m) for t, m in pieces)
    return " ".join(out.split())


def _paragraph_to_text(paragraph, notes: _Notes | None = None) -> str:
    first_run = next(_iter_runs(paragraph._p, paragraph), None)
    if first_run is None:
        return ""
    style = paragraph.style
    name = (style.name or "") if style is not None else ""
    sid = (style.style_id or "") if style is not None else ""
    level = _heading_level(name, sid)
    text = _inline_markdown(paragraph, plain=bool(level), notes=notes)
    if not text:
        return ""
    if level:
        return f"{'#' * level} {text}"
    if name.lower().startswith("list") or paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None:
        return f"- {text}"
    return text


def _table_rows(tbl, document, notes: _Notes | None) -> list[list[str]]:
    rows: list[list[str]] = []
    text_above: dict[int, str] = {}
    for row in _iter_children(tbl, "tr"):
        deleted = row.find(f"{_W}trPr/{_W}del")
        if deleted is not None:
            continue
        cells: list[str] = []
        text_by_column: dict[int, str] = {}
        grid_before = row.find(f"{_W}trPr/{_W}gridBefore")
        column = int(grid_before.get(_W + "val") or 0) if grid_before is not None else 0
        for cell in _iter_children(row, "tc"):
            if cell.vMerge == "continue" and column in text_above:
                text = text_above[column]
            else:
                text = _cell_text(cell, document, notes)
            cells.append(text)
            text_by_column[column] = text
            column += cell.grid_span
        text_above = text_by_column
        rows.append(cells)
    return rows


def _cell_text(tc, document, notes: _Notes | None) -> str:
    from docx.text.paragraph import Paragraph

    parts: list[str] = []
    for child in _iter_children(tc, "p", "tbl"):
        if child.tag == _W + "p":
            parts.append(_inline_markdown(Paragraph(child, document), plain=True, notes=notes))
        else:
            inner_rows = [", ".join(text for text in row if text) for row in _table_rows(child, document, notes)]
            parts.append("; ".join(row for row in inner_rows if row))
    return " ".join(part for part in parts if part)


def _table_to_text(tbl, document, notes: _Notes | None = None) -> str:
    lines = []
    for cells in _table_rows(tbl, document, notes):
        if any(cells):
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _read_blocks(container, document, notes: _Notes | None = None) -> list[str]:
    from docx.text.paragraph import Paragraph

    blocks: list[str] = []
    for child in _iter_children(container, "p", "tbl"):
        if child.tag == _W + "p":
            block = _paragraph_to_text(Paragraph(child, document), notes)
        else:
            block = _table_to_text(child, document, notes)
        if block:
            blocks.append(block)
        if notes is not None:
            blocks += notes.take_pending()
    return blocks


def extract_docx(path: Path) -> ExtractedDoc:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        document = Document(str(path))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise IngestError(tr(
            "Không đọc được file Word. File có thể bị hỏng hoặc không phải định dạng .docx."
        )) from exc

    # python-docx duyệt lại mọi kiểu của file mỗi lần hỏi kiểu của một đoạn / run: nhớ lại, file dài đọc nhanh hơn nhiều.
    document.part.get_style = cache(document.part.get_style)
    blocks = _read_blocks(document.element.body, document, _Notes(document))
    text = clean_text("\n\n".join(blocks))
    if not has_meaningful_text(text):
        raise IngestError(tr("File Word không có nội dung chữ."))

    title = None
    try:
        core_title = document.core_properties.title
        if core_title and core_title.strip():
            title = clean_text(core_title)[:200]
    except Exception:
        pass
    return ExtractedDoc(text=text, title=title)
