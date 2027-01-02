"""Tests for CJK text and oversized heading chunking limits (#119)."""
from __future__ import annotations

from app.services.chunker import chunk_text, estimate_tokens


def test_long_cjk_paragraph_respects_max_tokens():
    text = "人工智能技术正在快速发展" * 120
    chunks = chunk_text(text, max_tokens=200, target_tokens=150, overlap_tokens=20)
    assert len(chunks) > 1
    assert all(estimate_tokens(c.content) <= 200 for c in chunks)
    # Every chunk remains an exact slice of the original text.
    assert all(c.content == text[c.char_start:c.char_end] for c in chunks)


def test_oversized_heading_is_split_and_preserves_metadata():
    heading_text = " ".join(["sectionword"] * 180)
    text = f"# {heading_text}\n\nShort body text."
    chunks = chunk_text(text, max_tokens=100, target_tokens=80, overlap_tokens=10)
    assert len(chunks) >= 2
    assert all(estimate_tokens(c.content) <= 100 for c in chunks)
    assert all(c.content == text[c.char_start:c.char_end] for c in chunks)
    assert chunks[0].heading == heading_text
