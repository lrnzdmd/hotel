from __future__ import annotations

import io
import re
from dataclasses import dataclass

from docx import Document as DocxDocument
from pypdf import PdfReader


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class TextChunk:
    page_number: int
    chunk_index: int
    content: str
    token_count: int


def _normalize_whitespace(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_pages(data: bytes, *, content_type: str, filename: str) -> list[ExtractedPage]:
    """Extract normalized text page-by-page from PDF, DOCX, or Markdown bytes."""
    lower_name = filename.lower()
    if content_type == "application/pdf" or lower_name.endswith(".pdf"):
        return _extract_pdf_pages(data)
    if "wordprocessingml" in content_type or lower_name.endswith(".docx"):
        return _extract_docx_pages(data)
    return _extract_markdown_pages(data)


def _extract_pdf_pages(data: bytes) -> list[ExtractedPage]:
    reader = PdfReader(io.BytesIO(data))
    pages: list[ExtractedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = _normalize_whitespace(page.extract_text() or "")
        pages.append(ExtractedPage(page_number=idx, text=text))
    return pages


def _extract_docx_pages(data: bytes) -> list[ExtractedPage]:
    doc = DocxDocument(io.BytesIO(data))
    blocks: list[str] = []
    for paragraph in doc.paragraphs:
        if paragraph.text.strip():
            blocks.append(paragraph.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))
    full_text = _normalize_whitespace("\n\n".join(blocks))
    return [ExtractedPage(page_number=1, text=full_text)]


def _extract_markdown_pages(data: bytes) -> list[ExtractedPage]:
    raw_text = data.decode("utf-8")
    sections = re.split(r"(?m)^\s*---\s*$", raw_text)
    pages: list[ExtractedPage] = []
    for idx, section in enumerate(sections, start=1):
        normalized = _normalize_whitespace(section)
        if normalized:
            pages.append(ExtractedPage(page_number=idx, text=normalized))
    if not pages:
        return [ExtractedPage(page_number=1, text=_normalize_whitespace(raw_text))]
    return pages


def estimate_token_count(text: str) -> int:
    # Lightweight multilingual approximation (~1.3 tokens per whitespace-delimited word).
    words = text.split()
    return max(1, int(len(words) * 1.3)) if words else 0


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    max_chars: int = 1200,
    overlap_chars: int = 180,
) -> list[TextChunk]:
    """Split extracted pages into overlapping chunks while preserving exact page numbers."""
    chunks: list[TextChunk] = []
    chunk_idx = 0

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        start = 0
        text_len = len(text)
        while start < text_len:
            end = min(start + max_chars, text_len)
            if end < text_len:
                # Prefer breaking at a paragraph or sentence boundary.
                para_break = text.rfind("\n\n", start + max_chars // 2, end)
                if para_break != -1:
                    end = para_break
                else:
                    sent_break = max(
                        text.rfind(". ", start + max_chars // 2, end),
                        text.rfind("\n", start + max_chars // 2, end),
                    )
                    if sent_break != -1:
                        end = sent_break + 1

            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    TextChunk(
                        page_number=page.page_number,
                        chunk_index=chunk_idx,
                        content=piece,
                        token_count=estimate_token_count(piece),
                    )
                )
                chunk_idx += 1

            if end >= text_len:
                break
            next_start = max(start + 1, end - overlap_chars)
            start = next_start

    return chunks
