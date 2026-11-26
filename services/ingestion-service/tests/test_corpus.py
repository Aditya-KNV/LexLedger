import random
from datetime import date

import pytest

from ingestion_service.corpus import CorpusError, parse_document
from ingestion_service.worker import MAX_DELAY_SECONDS, backoff_seconds

DOC = """# Sample Act

## Section 1: Scope
Effective: 2024-01-01

This Act applies to records.

## Section 2A: Old duty
Effective: 2023-05-01
Status: repealed

Records were kept on paper.
"""


def test_sections_become_chunks_with_metadata():
    first, second = parse_document("law/sample.md", DOC)
    assert (first.provision_key, first.title, first.sector) == ("s1", "Scope", "law")
    assert first.effective_date == date(2024, 1, 1)
    assert first.status == "active"
    assert (second.provision_key, second.status) == ("s2a", "repealed")


def test_crlf_and_lf_files_hash_identically():
    unix = parse_document("law/sample.md", DOC)
    windows = parse_document("law/sample.md", DOC.replace("\n", "\r\n"))
    assert [c.row_hash for c in unix] == [c.row_hash for c in windows]


def test_metadata_change_alters_row_hash_but_not_content_hash():
    changed = DOC.replace("Effective: 2024-01-01", "Effective: 2025-01-01")
    before, after = parse_document("law/a.md", DOC)[0], parse_document("law/a.md", changed)[0]
    assert before.content_hash == after.content_hash
    assert before.row_hash != after.row_hash


def test_long_sections_split_into_verbatim_slices():
    paragraphs = [f"Paragraph {i} " + "word " * 40 for i in range(12)]
    text = "# A\n\n## Section 1: Long\nEffective: 2024-01-01\n\n" + "\n\n".join(paragraphs)
    chunks = parse_document("finance/a.md", text, max_chars=600)
    assert len(chunks) > 1
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.body in text for c in chunks)
    assert all(any(p.strip() in c.body for c in chunks) for p in paragraphs)


@pytest.mark.parametrize(
    "path", ["../law/a.md", "/law/a.md", "tax/a.md", "law/a.txt", "a.md"]
)
def test_rejects_paths_outside_the_sectors(path):
    with pytest.raises(CorpusError):
        parse_document(path, DOC)


@pytest.mark.parametrize(
    "text",
    [
        "no title",
        "# A\n\ntext only",
        "# A\n\n## Section 1: x\n\nbody without date",
        "# A\n\n## Section 1: x\nEffective: soon\n\nbody",
        "# A\n\n## Section 1: x\nEffective: 2024-01-01\nStatus: paused\n\nbody",
        "# A\n\n## Section 1: x\nEffective: 2024-01-01\n",
        "# A\n\n## Chapter one\n",
        DOC + "\n## Section 1: Again\nEffective: 2024-01-01\n\nbody\n",
    ],
)
def test_malformed_documents_are_poison(text):
    with pytest.raises(CorpusError):
        parse_document("law/a.md", text)


def test_backoff_grows_and_is_capped():
    rand = random.Random(1)
    delays = [backoff_seconds(n, rand) for n in range(1, 12)]
    assert 0.5 <= delays[0] <= 1.0
    assert delays[3] > delays[0]
    assert all(d <= MAX_DELAY_SECONDS for d in delays)
