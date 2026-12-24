"""Loading CV / job-description files into plain text."""

import hashlib
import io
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.schemas import CandidateDocument

SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf"}


class UnsupportedDocumentError(ValueError):
    """The file type is not supported or the file has no extractable text."""


def extract_text(filename: str, content: bytes) -> str:
    """Return plain text from a .md, .txt or .pdf file."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise UnsupportedDocumentError(f"{filename}: only .md, .txt and .pdf are supported")
    if suffix == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(content))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except PdfReadError as exc:
            raise UnsupportedDocumentError(f"{filename}: unreadable PDF") from exc
    else:
        text = content.decode("utf-8", errors="replace")
    if not text.strip():
        raise UnsupportedDocumentError(f"{filename}: no extractable text (scanned PDF?)")
    return text


def guess_display_name(text: str, filename: str) -> str:
    """Use the first Markdown heading / first line as the name, else the file name."""
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:80] if len(line.split()) <= 5 else Path(filename).stem
    return Path(filename).stem


def to_candidate(filename: str, content: bytes) -> CandidateDocument:
    """Build a CandidateDocument from an uploaded or local file."""
    text = extract_text(filename, content)
    candidate_id = hashlib.sha256(content).hexdigest()[:12]
    return CandidateDocument(candidate_id=candidate_id, display_name=guess_display_name(text, filename),
                             source_file=Path(filename).name, raw_text=text)


def load_sample_cvs(data_dir: Path) -> list[CandidateDocument]:
    """Load the bundled dummy CVs."""
    files = sorted(p for p in (data_dir / "cvs").iterdir() if p.suffix.lower() in SUPPORTED_EXTENSIONS)
    return [to_candidate(p.name, p.read_bytes()) for p in files]


def load_sample_job(data_dir: Path) -> str:
    """Load the bundled sample job description."""
    jobs = sorted((data_dir / "jobs").glob("*.md"))
    return jobs[0].read_text(encoding="utf-8")

