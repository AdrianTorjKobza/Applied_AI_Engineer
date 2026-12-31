import io

import pytest
from docx import Document
from pypdf import PdfWriter

from app.core.errors import InvalidDocumentError
from app.services.parsing import DocumentParser, normalize_text

parser = DocumentParser()


def test_txt_is_decoded_and_normalised() -> None:
    text = parser.parse("r.txt", b"FINDINGS:\r\n  Large   pneumothorax.\r\n\r\n\r\n\r\nEnd of report.")
    assert text == "FINDINGS:\nLarge pneumothorax.\n\nEnd of report."


def test_latin1_fallback() -> None:
    assert "Böhm" in parser.parse("r.txt", "Referring physician: Dr Böhm, clinic".encode("latin-1"))


def test_docx_paragraphs_and_tables() -> None:
    doc = Document()
    doc.add_paragraph("LABORATORY RESULTS: basic metabolic panel")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Potassium"
    table.rows[0].cells[1].text = "6.8 mmol/L"
    buf = io.BytesIO()
    doc.save(buf)
    text = parser.parse("labs.docx", buf.getvalue())
    assert "Potassium | 6.8 mmol/L" in text


def test_image_only_pdf_is_rejected() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(InvalidDocumentError, match="No extractable text"):
        parser.parse("scan.pdf", buf.getvalue())


@pytest.mark.parametrize(
    ("filename", "content", "match"),
    [
        ("image.png", b"x" * 50, "Unsupported file type"),
        ("empty.txt", b"", "empty"),
        ("broken.docx", b"not a zip file at all", "Could not read"),
        ("broken.pdf", b"%PDF-garbage", "Could not read"),
    ],
)
def test_invalid_documents(filename: str, content: bytes, match: str) -> None:
    with pytest.raises(InvalidDocumentError, match=match):
        parser.parse(filename, content)


def test_normalize_strips_nulls() -> None:
    assert normalize_text("a\x00b") == "ab"
