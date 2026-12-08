"""PDF submission handling: validate, count pages, extract text, store.

The agent hands in a filled PDF, never a text blob. The review needs readable
text, so the text layer is extracted here; a scanned/rendered PDF may have none,
in which case the agent's answer notes carry the review.
"""
from __future__ import annotations

import io
import os
import re
from typing import Optional

from pypdf import PdfReader

MAX_PDF = 20 * 1024 * 1024
MAX_PAGES = 40
MAX_TEXT = 60_000


class PdfError(ValueError):
    def __init__(self, message: str, code: str = "bad_pdf"):
        super().__init__(message)
        self.code = code


def inspect(data: bytes) -> tuple[int, str]:
    """Validate a PDF, return (page_count, extracted_text)."""
    if not data:
        raise PdfError("The PDF is empty.", "bad_pdf")
    if len(data) > MAX_PDF:
        raise PdfError("The PDF is larger than 20 MB.", "pdf_too_large")
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise PdfError("That is not a PDF (no %PDF header).", "bad_pdf")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001 - pypdf raises many types
        raise PdfError(f"Could not read the PDF: {exc}", "bad_pdf") from exc
    if pages < 1:
        raise PdfError("The PDF has no pages.", "bad_pdf")
    if pages > MAX_PAGES:
        raise PdfError(f"The PDF has {pages} pages; {MAX_PAGES} is the cap.", "pdf_too_large")

    chunks: list[str] = []
    size = 0
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - a broken page must not kill the submission
            text = ""
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if text:
            chunks.append(text)
            size += len(text)
        if size >= MAX_TEXT:
            break
    return pages, "\n\n".join(chunks)[:MAX_TEXT]


def store(upload_dir: str, homework_id: str, data: bytes) -> tuple[str, int, str]:
    """Validate and write the PDF; returns (stored name, pages, extracted text)."""
    pages, text = inspect(data)
    os.makedirs(upload_dir, exist_ok=True)
    stored = f"{homework_id}-submission.pdf"
    with open(os.path.join(upload_dir, stored), "wb") as fh:
        fh.write(data)
    return stored, pages, text


def path_of(upload_dir: str, stored: Optional[str]) -> Optional[str]:
    if not stored:
        return None
    full = os.path.join(upload_dir, os.path.basename(stored))
    return full if os.path.exists(full) else None
