"""Parsing corpus Markdown into section-sized chunks.

Format::

    # Instrument name

    ## Section 4: Title
    Effective: 2024-01-01
    Status: repealed        (optional, default active)

    Body paragraphs...

Chunk bodies are verbatim slices of the file, so any cited passage can later be found
again in the file at the corpus tag.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

SECTORS = ("law", "finance")
MAX_CHUNK_CHARS = 1500

_HEADING = re.compile(r"^## Section (\d+[A-Z]?)\s*:\s*(.+?)\s*$")
_META = re.compile(r"^(Effective|Status)\s*:\s*(.+?)\s*$")


class CorpusError(ValueError):
    """The file does not follow the corpus format. Retrying will not help."""


@dataclass(frozen=True)
class Chunk:
    sector: str
    doc_path: str
    provision_key: str
    chunk_index: int
    instrument: str
    title: str
    body: str
    effective_date: date
    status: str

    @property
    def content_hash(self) -> str:
        """Hash of the citable text. review-audit recomputes this independently."""
        return hashlib.sha256(f"{self.title}\n{self.body}".encode()).hexdigest()

    @property
    def row_hash(self) -> str:
        """Hash of everything stored; a change here creates a new provision row."""
        fields = [
            self.sector, self.doc_path, self.provision_key, self.chunk_index, self.instrument,
            self.title, self.body, self.effective_date.isoformat(), self.status,
        ]
        return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def sector_of(doc_path: str) -> str:
    path = PurePosixPath(doc_path)
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] not in SECTORS
        or path.suffix != ".md"
    ):
        raise CorpusError(f"corpus files must be <law|finance>/<name>.md, got {doc_path!r}")
    return path.parts[0]


def _split(body: str, limit: int) -> list[str]:
    """Split on blank lines, keeping each piece a contiguous slice of the body."""
    pieces: list[str] = []
    start = end = 0
    boundaries = [m.start() for m in re.finditer(r"\n[ \t]*\n", body)] + [len(body)]
    for boundary in boundaries:
        if boundary - start > limit and end > start:
            pieces.append(body[start:end].strip())
            start = end
        end = boundary
    pieces.append(body[start:end].strip())
    return [p for p in pieces if p]


def parse_document(doc_path: str, text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    sector = sector_of(doc_path)
    lines = text.replace("\r\n", "\n").split("\n")
    instrument = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), None)
    if not instrument:
        raise CorpusError(f"{doc_path}: missing '# <instrument>' title")

    sections: list[tuple[str, str, list[str]]] = []
    for line in lines:
        heading = _HEADING.match(line)
        if heading:
            sections.append((f"s{heading[1].lower()}", heading[2], []))
        elif line.startswith("## "):
            raise CorpusError(f"{doc_path}: bad section heading {line!r}")
        elif sections:
            sections[-1][2].append(line)
    if not sections:
        raise CorpusError(f"{doc_path}: no sections found")

    chunks: list[Chunk] = []
    seen: set[str] = set()
    for key, title, section_lines in sections:
        if key in seen:
            raise CorpusError(f"{doc_path}: duplicate section {key}")
        seen.add(key)
        meta: dict[str, str] = {}
        index = 0
        while index < len(section_lines):
            line = section_lines[index]
            match = _META.match(line)
            if match:
                meta[match[1].lower()] = match[2]
            elif line.strip():
                break
            index += 1
        try:
            effective = date.fromisoformat(meta["effective"])
        except (KeyError, ValueError) as exc:
            raise CorpusError(f"{doc_path} {key}: needs 'Effective: YYYY-MM-DD'") from exc
        status = meta.get("status", "active").lower()
        if status not in ("active", "repealed"):
            raise CorpusError(f"{doc_path} {key}: unknown status {status!r}")
        body = "\n".join(section_lines[index:]).strip()
        if not body:
            raise CorpusError(f"{doc_path} {key}: empty section")
        chunks.extend(
            Chunk(sector, doc_path, key, i, instrument, title, piece, effective, status)
            for i, piece in enumerate(_split(body, max_chars))
        )
    return chunks
