"""Small, deterministic text helpers shared by the extractive adapter and the verifier."""

import re

_STOPWORDS = frozenset(
    [
        "a", "an", "and", "any", "are", "as", "at", "be", "been", "before", "after", "by", "can",
        "could", "do", "does", "for", "from", "had", "has", "have", "how", "if", "in", "into",
        "is", "it", "its", "long", "many", "may", "might", "much", "must", "no", "not", "of",
        "on", "or", "shall", "should", "so", "such", "than", "that", "the", "their", "there",
        "these", "this", "those", "to", "under", "was", "were", "what", "when", "where", "which",
        "who", "why", "will", "with", "within", "would",
    ]
)
_SENTENCE_END = re.compile(r"(?<=[.;?!])\s+(?=[A-Z(0-9])|\n[ \t]*\n|\n(?=[ \t]*[(\-*0-9])")


def normalise(text: str) -> str:
    return " ".join(text.split()).lower()


def stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def terms(text: str) -> set[str]:
    return {
        stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS
    }


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def sentences(body: str) -> list[str]:
    """Split into sentences; every result is a substring of ``body`` modulo whitespace."""
    return [" ".join(s.split()) for s in _SENTENCE_END.split(body) if s and s.strip()]
