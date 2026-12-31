"""Đọc file văn bản thuần (TXT, MD), tự nhận dạng bảng mã."""

from __future__ import annotations

import codecs
import re
from pathlib import Path

from ..i18n import tr
from .base import ExtractedDoc, IngestError, clean_text, has_meaningful_text


def decode_bytes(data: bytes) -> str:
    """Đọc theo BOM hoặc UTF-8, rồi dùng charset-normalizer nếu cần."""
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8):].decode("utf-8", errors="replace")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        if b"\x00" in data[:8192]:
            raise IngestError(tr("File không phải văn bản thuần (có vẻ là file nhị phân)."))
        repaired = _recover_utf8(data)
        if repaired is not None:
            return repaired

    encoding = pick_encoding(data)
    if encoding is None:
        raise IngestError(tr(
            "Không nhận dạng được bảng mã của file. Hãy lưu lại file với bảng mã UTF-8."
        ))
    return data.decode(encoding, errors="replace")


CHAOS_MARGIN = 0.01
COHERENCE_MARGIN = 0.1
_LATIN_CODEC = re.compile(r"cp125[078]$|iso8859_|mac_|hp_roman8$")
_MISREAD_CP1250 = re.compile(
    r"[šžþð]|õ(?!e)|ø.*[ìè]|[ìè].*ø|û.*[öü]|[öü].*û"
    r"|(?<![\w.])[¹³º¾ª¼](?=[^\W\d_]{2})|(?<=[^\W\d_])[¹³º¾¿ª¼](?=[^\W\d_])",
    re.I | re.S,
)


def pick_encoding(data: bytes) -> str | None:
    """Đoán bảng mã; khi cp1250 và cp1252 gần hoà điểm thì ưu tiên cp1252 (Tây Âu)."""
    from charset_normalizer import from_bytes

    matches = list(from_bytes(data))
    if not matches:
        return None
    best = matches[0]
    if _LATIN_CODEC.match(best.encoding):
        for candidate in matches[1:]:
            if (candidate.encoding == "cp1252"
                    and candidate.chaos <= best.chaos + CHAOS_MARGIN
                    and candidate.coherence >= best.coherence - COHERENCE_MARGIN
                    and not _MISREAD_CP1250.search(data.decode("cp1252", errors="replace"))):
                return "cp1252"
    return best.encoding


def _recover_utf8(data: bytes) -> str | None:
    text = data.decode("utf-8", errors="replace")
    # Một ký tự thay thế đã có trong tệp không phải là lỗi giải mã.
    damaged = text.count("\ufffd") - data.count(b"\xef\xbf\xbd")
    intact_non_ascii = sum(not char.isascii() and char != "\ufffd" for char in text)
    # Chỉ cứu văn bản có nhiều ký tự UTF-8 hợp lệ và rất ít lỗi giải mã.
    if intact_non_ascii >= 3 and damaged * 3 <= intact_non_ascii:
        return text
    return None


def extract_text_file(path: Path) -> ExtractedDoc:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise IngestError(tr("Không đọc được file: {error}", error=exc)) from exc
    return extract_text_bytes(data)


def extract_text_bytes(data: bytes) -> ExtractedDoc:
    text = clean_text(decode_bytes(data))
    if not has_meaningful_text(text, min_letters=1):
        raise IngestError(tr("File văn bản rỗng."))
    return ExtractedDoc(text=text)
