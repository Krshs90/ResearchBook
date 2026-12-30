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
from pathlib import Path

from ..i18n import tr
from .base import ExtractedDoc, IngestError, clean_text, has_meaningful_text

_HEADING_LEVEL = re.compile(r"(\d)")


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
    hyperlink_tag = qn("w:hyperlink")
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
        elif child.tag == hyperlink_tag:
            yield from _iter_runs(child, parent)
        elif child.tag == ruby_tag:
            for sub in child:
                if sub.tag == ruby_base_tag:
                    yield from _iter_runs(sub, parent)


def _inline_markdown(paragraph, plain: bool) -> str:
    """Nội dung đoạn văn kèm định dạng chữ. plain=True: bỏ định dạng (vd. tiêu đề)."""
    style = paragraph.style
    para_font = style.font if style is not None else None
    pieces: list[tuple[str, tuple[bool, bool, bool, bool]]] = []
    for run in _iter_runs(paragraph._p, paragraph):
        text = run.text
        if not text:
            continue
        marks = (False, False, False, False) if plain else _run_marks(run, para_font)
        # Gộp các run liền nhau có cùng định dạng (Word hay cắt chữ thành nhiều run).
        if pieces and pieces[-1][1] == marks:
            pieces[-1] = (pieces[-1][0] + text, marks)
        else:
            pieces.append((text, marks))
    out = "".join(_wrap(t, *m) for t, m in pieces)
    return " ".join(out.split())


def _paragraph_to_text(paragraph) -> str:
    style = paragraph.style
    name = (style.name or "") if style is not None else ""
    sid = (style.style_id or "") if style is not None else ""
    level = _heading_level(name, sid)
    text = _inline_markdown(paragraph, plain=bool(level))
    if not text:
        return ""
    if level:
        return f"{'#' * level} {text}"
    if name.lower().startswith("list") or paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None:
        return f"- {text}"
    return text


def _table_to_text(table) -> str:
    lines = []
    for row in table.rows:
        cells: list[str] = []
        prev_tc = None
        for cell in row.cells:
            # Ô gộp (merged) được python-docx trả về nhiều lần - chỉ lấy một.
            if cell._tc is prev_tc:
                continue
            prev_tc = cell._tc
            text = " ".join("".join(run.text for run in _iter_runs(p._p, p)) for p in cell.paragraphs)
            cells.append(" ".join(text.split()))
        if any(cells):
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def extract_docx(path: Path) -> ExtractedDoc:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = Document(str(path))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise IngestError(tr(
            "Không đọc được file Word. File có thể bị hỏng hoặc không phải định dạng .docx."
        )) from exc

    blocks: list[str] = []
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            block = _paragraph_to_text(item)
        elif isinstance(item, Table):
            block = _table_to_text(item)
        else:
            continue
        if block:
            blocks.append(block)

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
