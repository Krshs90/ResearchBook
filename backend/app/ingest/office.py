"""Trích văn bản từ PowerPoint (.pptx) và Excel (.xlsx) - đọc thẳng file ZIP + XML.

Không dùng python-pptx / openpyxl (nặng hơn, thêm phụ thuộc). lxml đã có sẵn (đi kèm
python-docx). Chỉ lấy CHỮ: tiêu đề, nội dung khung chữ, bảng, SmartArt, ghi chú của slide; giá trị ô của
bảng tính. Ảnh, biểu đồ, công thức tính không được đọc (ảnh trong slide: dùng "đọc chữ bằng AI"
bằng cách xuất slide ra PDF).

PowerPoint: mỗi slide là một "trang" (page_map) để trích dẫn ghi "trang" = số slide.
Excel: mỗi sheet thành một mục "# Tên sheet", mỗi dòng một hàng "| a | b | c |".
"""

from __future__ import annotations

import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from ..i18n import tr
from .base import ExtractedDoc, IngestError, clean_text, has_meaningful_text

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
MAX_XML_BYTES = 50 * 1024 * 1024     # chống "zip bomb": mỗi phần XML giải nén tối đa 50 MB
MAX_ROWS_PER_SHEET = 20_000
MAX_CELLS = 2_000_000
PAGE_SEPARATOR = "\n\n"


def _open(path: Path, kind: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise IngestError(tr("Không đọc được file {kind} (file hỏng hoặc không đúng định dạng).", kind=kind)) from exc


def _xml(z: zipfile.ZipFile, name: str):
    from lxml import etree

    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise IngestError(tr("File quá lớn hoặc có cấu trúc bất thường, không đọc được."))
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    with z.open(info) as f:
        return etree.fromstring(f.read(MAX_XML_BYTES + 1), parser)


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """rId -> đường dẫn đích (tuyệt đối trong gói) của một phần."""
    p = PurePosixPath(part)
    root = _xml(z, str(p.parent / "_rels" / (p.name + ".rels")))
    out: dict[str, str] = {}
    if root is None:
        return out
    for rel in root.findall("rel:Relationship", NS):
        target = rel.get("Target") or ""
        if rel.get("TargetMode") == "External":
            continue
        full = target.lstrip("/") if target.startswith("/") else str(_norm(p.parent / target))
        out[rel.get("Id") or ""] = full
    return out


def _norm(p: PurePosixPath) -> PurePosixPath:
    parts: list[str] = []
    for x in p.parts:
        if x == "..":
            if parts:
                parts.pop()
        elif x != ".":
            parts.append(x)
    return PurePosixPath(*parts)


# ------------------------------------------------------------------ PowerPoint

_A_T = f"{{{NS['a']}}}t"
_A_BR = f"{{{NS['a']}}}br"
_A_P = f"{{{NS['a']}}}p"


def _para_text(para) -> str:
    parts = [" " if el.tag == _A_BR else (el.text or "") for el in para.iter(_A_T, _A_BR)]
    return " ".join("".join(parts).split())


def _cell_text(tc) -> str:
    return " ".join(p for p in (_para_text(para) for para in tc.iter(_A_P)) if p)


def _smartart_texts(root) -> list[str]:
    """Text of a SmartArt drawing (ppt/diagrams/data*.xml): each point, followed by its sub-points."""
    points = {pt.get("modelId"): pt for pt in root.iterfind("dgm:ptLst/dgm:pt", NS)}
    children: dict[str | None, list[tuple[int, str | None]]] = {}
    for cxn in root.iterfind("dgm:cxnLst/dgm:cxn", NS):
        if cxn.get("type", "parOf") == "parOf":
            order = cxn.get("srcOrd") or ""
            children.setdefault(cxn.get("srcId"), []).append((int(order) if order.isdecimal() else 0, cxn.get("destId")))
    lines: list[str] = []
    seen: set[str | None] = set()
    # Start at the root of the drawing; points that nothing links to follow in file order.
    for start in sorted(points, key=lambda i: points[i].get("type") != "doc"):
        stack = [start]
        while stack:
            pid = stack.pop()
            if pid in seen or pid not in points:
                continue
            seen.add(pid)
            text = " ".join(t for t in map(_para_text, points[pid].iterfind("dgm:t/a:p", NS)) if t)
            if text:
                lines.append("- " + text)
            stack.extend(c for _, c in reversed(sorted(children.get(pid, []), key=lambda x: x[0])))
    return lines


def _shape_texts(root, smartart: Callable[[str], list[str]] | None = None) -> tuple[str | None, list[str]]:
    """(tiêu đề, các đoạn chữ) của một slide, theo thứ tự xuất hiện. smartart: rId -> text of that drawing."""
    title = None
    lines: list[str] = []
    for sp in root.iter(f"{{{NS['p']}}}sp", f"{{{NS['p']}}}graphicFrame"):
        ph = sp.find(".//p:nvPr/p:ph", NS)
        is_title = ph is not None and (ph.get("type") or "") in ("title", "ctrTitle")
        if sp.tag.endswith("graphicFrame"):
            for tr in sp.iter(f"{{{NS['a']}}}tr"):
                cells = [_cell_text(tc) for tc in tr.findall("a:tc", NS)]
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
            rel_ids = sp.find(".//dgm:relIds", NS)
            if smartart and rel_ids is not None:
                lines += smartart(rel_ids.get(f"{{{NS['r']}}}dm") or "")
            continue
        for para in sp.iter(_A_P):
            text = _para_text(para)
            if not text:
                continue
            if is_title and title is None:
                title = text
            else:
                bullet = para.find("a:pPr/a:buNone", NS) is None and not is_title
                lines.append(("- " if bullet and ph is not None else "") + text)
    return title, lines


def _read_smartart(z: zipfile.ZipFile, part: str | None) -> list[str]:
    from lxml import etree

    if not part:
        return []
    try:
        root = _xml(z, part)
    except (etree.XMLSyntaxError, zipfile.BadZipFile, zlib.error):
        return []
    return _smartart_texts(root) if root is not None else []


def extract_pptx(path: Path) -> ExtractedDoc:
    with _open(path, "PowerPoint") as z:
        pres = _xml(z, "ppt/presentation.xml")
        if pres is None:
            raise IngestError(tr("File PowerPoint không hợp lệ (thiếu presentation.xml)."))
        rels = _rels(z, "ppt/presentation.xml")
        slides = [rels.get(s.get(f"{{{NS['r']}}}id") or "") for s in pres.findall("p:sldIdLst/p:sldId", NS)]
        parts: list[str] = []
        page_map: list[tuple[int, int]] = []
        offset = 0
        for i, slide in enumerate(slides, start=1):
            if not slide:
                continue
            root = _xml(z, slide)
            if root is None:
                continue
            slide_rels = _rels(z, slide)

            def smartart(rid: str, slide_rels: dict[str, str] = slide_rels) -> list[str]:
                return _read_smartart(z, slide_rels.get(rid))

            title, lines = _shape_texts(root, smartart)
            notes_part = next((t for t in slide_rels.values() if "notesSlide" in t), None)
            notes: list[str] = []
            if notes_part:
                nroot = _xml(z, notes_part)
                if nroot is not None:
                    _, nl = _shape_texts(nroot)
                    notes = [x.lstrip("- ") for x in nl if not re.fullmatch(r"\d+", x.strip("- "))]
            block = [f"# Slide {i}" + (f": {title}" if title else "")] + lines
            if notes:
                block.append("Ghi chú của người thuyết trình: " + " ".join(notes))  # i18n-ignore: nội dung nguồn
            text = clean_text("\n".join(block))
            if parts:
                offset += len(PAGE_SEPARATOR)
            page_map.append((offset, i))
            parts.append(text)
            offset += len(text)
    text = PAGE_SEPARATOR.join(parts)
    if not has_meaningful_text(text):
        raise IngestError(tr("Không tìm thấy chữ trong file PowerPoint (slide có thể chỉ chứa ảnh). "
                             "Hãy xuất ra PDF rồi tải lên để AI đọc chữ trong ảnh."))
    return ExtractedDoc(text=text, page_map=page_map, page_count=len(slides))


# ------------------------------------------------------------------ Excel


def _col_index(ref: str) -> int:
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return max(n - 1, 0)


def _xlsx_text(el) -> str:
    """Đọc chữ trong thẻ <si> hoặc <is>, bỏ phần phiên âm (<rPh> / furigana)."""
    rph = f"{{{NS['s']}}}rPh"
    t_tag = f"{{{NS['s']}}}t"
    parts: list[str] = []

    def collect(node) -> None:
        if node.tag == rph:
            return
        if node.tag == t_tag:
            if node.text:
                parts.append(node.text)
            return
        for child in node:
            collect(child)

    collect(el)
    return "".join(parts)


def extract_xlsx(path: Path) -> ExtractedDoc:
    with _open(path, "Excel") as z:
        wb = _xml(z, "xl/workbook.xml")
        if wb is None:
            raise IngestError(tr("File Excel không hợp lệ (thiếu workbook.xml)."))
        rels = _rels(z, "xl/workbook.xml")
        shared: list[str] = []
        sst = _xml(z, "xl/sharedStrings.xml")
        if sst is not None:
            for si in sst.findall("s:si", NS):
                shared.append(_xlsx_text(si))
        blocks: list[str] = []
        cells_total = 0
        truncated = False
        for sheet in wb.findall("s:sheets/s:sheet", NS):
            if sheet.get("state") in ("hidden", "veryHidden"):
                continue
            name = sheet.get("name") or "Sheet"
            part = rels.get(sheet.get(f"{{{NS['r']}}}id") or "")
            root = _xml(z, part) if part else None
            if root is None:
                continue
            rows: list[str] = []
            for row in root.iter(f"{{{NS['s']}}}row"):
                if len(rows) >= MAX_ROWS_PER_SHEET or cells_total >= MAX_CELLS:
                    truncated = True
                    break
                values: dict[int, str] = {}
                for c in row.findall("s:c", NS):
                    t = c.get("t")
                    v = c.find("s:v", NS)
                    if t == "s" and v is not None and (v.text or "").isdigit():
                        idx = int(v.text)
                        val = shared[idx] if idx < len(shared) else ""
                    elif t == "inlineStr":
                        val = _xlsx_text(c)
                    else:
                        val = v.text if v is not None and v.text else ""
                    val = " ".join(val.split())
                    if val:
                        values[_col_index(c.get("r") or "A")] = val
                        cells_total += 1
                if values:
                    width = max(values) + 1
                    rows.append("| " + " | ".join(values.get(i, "") for i in range(width)) + " |")
            if rows:
                blocks.append(f"# {name}\n" + "\n".join(rows))
    text = clean_text("\n\n".join(blocks))
    if not has_meaningful_text(text):
        raise IngestError(tr("File Excel không có dữ liệu chữ/số nào để đọc."))
    meta = {"truncated": truncated}
    return ExtractedDoc(text=text, meta=meta)


__all__ = ["extract_pptx", "extract_xlsx"]
