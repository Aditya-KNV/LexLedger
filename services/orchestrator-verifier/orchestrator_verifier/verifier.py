"""Checks every claim against the passage it cites before anything reaches the user.

This is a lexical check (verbatim quote, or high word overlap with no new numbers). It
catches invented citations and altered figures; it does not prove logical entailment.
"""

from dataclasses import dataclass
from typing import Literal

from orchestrator_verifier.adapters import Claim, Passage
from orchestrator_verifier.text import normalise, numbers, terms

MIN_OVERLAP = 0.6

Verdict = Literal["verbatim", "supported", "unsupported"]


@dataclass(frozen=True)
class Checked:
    text: str
    chunk_id: int
    verdict: Verdict


def check(claim: Claim, passages: dict[int, Passage]) -> Verdict:
    passage = passages.get(claim.chunk_id)
    text = normalise(claim.text)
    if passage is None or not text:
        return "unsupported"
    source = f"{passage.instrument} {passage.title} {passage.body}"
    if text in normalise(passage.body):
        return "verbatim"
    claimed = terms(claim.text)
    if not claimed or numbers(claim.text) - numbers(source):
        return "unsupported"
    overlap = len(claimed & terms(source)) / len(claimed)
    return "supported" if overlap >= MIN_OVERLAP else "unsupported"


def verify(claims: list[Claim], passages: list[Passage]) -> list[Checked]:
    by_id = {p.chunk_id: p for p in passages}
    return [Checked(c.text, c.chunk_id, check(c, by_id)) for c in claims]
