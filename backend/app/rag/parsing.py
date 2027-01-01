"""Document parsing: bytes -> list of pages of clean text.

PDFs use PyMuPDF. TXT/MD are treated as one logical "page" (page=None downstream).
Parsing failures raise ParsingError so one bad file never crashes the service.
"""
import logging
import re
from dataclasses import dataclass

from app.errors import ParsingError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParsedDocument:
    pages: list[str]   # normalized text per page (a txt/md file is a single entry)
    is_paged: bool     # True only for PDFs; controls whether page numbers are shown


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)       # trailing spaces
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # re-join words hyphenated across lines
    text = re.sub(r"\n{3,}", "\n\n", text)        # collapse blank-line runs
    return text.strip()


def _parse_pdf(data: bytes, max_pages: int | None = None) -> ParsedDocument:
    import pymupdf  # PyMuPDF; imported lazily so non-PDF paths don't need it

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # fitz raises several error types for corrupt input
        raise ParsingError(f"Could not open PDF (corrupt or not a PDF): {exc}") from exc
    try:
        if doc.needs_pass:
            raise ParsingError("PDF is password-protected.")
        if max_pages is not None and doc.page_count > max_pages:
            raise ParsingError(f"PDF has {doc.page_count} pages; the limit is {max_pages}.")
        pages = [normalize_text(page.get_text("text")) for page in doc]
    except ParsingError:
        raise
    except Exception as exc:
        raise ParsingError(f"Failed while reading PDF pages: {exc}") from exc
    finally:
        doc.close()
    if not any(pages):
        raise ParsingError(
            "No extractable text found. This looks like a scanned PDF; OCR is not supported yet."
        )
    return ParsedDocument(pages=pages, is_paged=True)


def _parse_text(data: bytes) -> ParsedDocument:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ParsingError("Could not decode file as UTF-8 or Windows-1252 text.")
    text = normalize_text(text)
    if not text:
        raise ParsingError("File contains no text.")
    return ParsedDocument(pages=[text], is_paged=False)


def parse_document(filename: str, data: bytes, max_pages: int | None = None) -> ParsedDocument:
    name = filename.lower()
    if name.endswith(".pdf"):
        return _parse_pdf(data, max_pages)
    if name.endswith((".txt", ".md")):
        return _parse_text(data)
    raise ParsingError(f"Unsupported file type: {filename}")
