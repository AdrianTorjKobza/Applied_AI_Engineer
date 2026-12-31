"""Document text extraction for TXT, Markdown, PDF (text layer) and DOCX."""

import io
import re
import zipfile
from pathlib import Path

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.errors import InvalidDocumentError

SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})
MIN_TEXT_CHARS = 20

_INLINE_WS = re.compile(r"[ \t\f\v]+")
_EXCESS_NEWLINES = re.compile(r"\n{3,}")


def normalize_text(text: str) -> str:
    """Normalise line endings and whitespace while preserving line structure."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [_INLINE_WS.sub(" ", line).strip() for line in text.split("\n")]
    return _EXCESS_NEWLINES.sub("\n\n", "\n".join(lines)).strip()


class DocumentParser:
    """Converts uploaded bytes to normalised plain text."""

    def parse(self, filename: str, content: bytes) -> str:
        ext = Path(filename).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise InvalidDocumentError(f"Unsupported file type '{ext or 'none'}'. Supported: {supported}.")
        if not content:
            raise InvalidDocumentError("The uploaded file is empty.")

        try:
            if ext == ".pdf":
                raw = self._parse_pdf(content)
            elif ext == ".docx":
                raw = self._parse_docx(content)
            else:
                raw = self._decode(content)
        except (PyPdfError, zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError) as exc:
            raise InvalidDocumentError(
                "Could not read the document. It may be corrupted or password-protected."
            ) from exc

        text = normalize_text(raw)
        if len(text) < MIN_TEXT_CHARS:
            raise InvalidDocumentError(
                "No extractable text found. Scanned (image-only) documents are not supported in v1."
            )
        return text

    @staticmethod
    def _decode(content: bytes) -> str:
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return content.decode("latin-1")

    @staticmethod
    def _parse_pdf(content: bytes) -> str:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise InvalidDocumentError("Password-protected PDFs are not supported.")
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    @staticmethod
    def _parse_docx(content: bytes) -> str:
        doc = Document(io.BytesIO(content))
        lines = [p.text for p in doc.paragraphs]
        # Lab results are frequently laid out as tables; keep rows on one line.
        for table in doc.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(lines)
