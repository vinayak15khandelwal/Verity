import pymupdf
import pytest

from app.errors import ParsingError
from app.rag.parsing import normalize_text, parse_document


def make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 750), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_pages_are_extracted_in_order():
    parsed = parse_document("a.pdf", make_pdf(["First page about refunds.", "Second page about shipping."]))
    assert parsed.is_paged and len(parsed.pages) == 2
    assert "refunds" in parsed.pages[0] and "shipping" in parsed.pages[1]


def test_corrupt_pdf_raises_parsing_error_not_crash():
    with pytest.raises(ParsingError):
        parse_document("bad.pdf", b"%PDF-1.4 this is definitely not a real pdf")


def test_pdf_without_text_is_reported_as_scanned():
    with pytest.raises(ParsingError, match="scanned"):
        parse_document("blank.pdf", make_pdf(["", ""]))


def test_encrypted_pdf_is_rejected():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "secret")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    with pytest.raises(ParsingError, match="password"):
        parse_document("locked.pdf", data)


def test_text_decoding_utf8_bom_and_cp1252_fallback():
    assert parse_document("a.txt", "\ufeffhello é".encode("utf-8")).pages == ["hello é"]
    assert parse_document("a.txt", "price: 5€".encode("cp1252")).pages == ["price: 5€"]


def test_empty_text_and_unsupported_type():
    with pytest.raises(ParsingError):
        parse_document("a.md", b"   \n ")
    with pytest.raises(ParsingError):
        parse_document("a.docx", b"x")


def test_normalize_text():
    assert normalize_text("exam-\nple  \n\n\n\nnext\r\nline") == "example\n\nnext\nline"
