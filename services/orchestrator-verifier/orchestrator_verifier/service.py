"""The answer pipeline: relevance filter, generate (with fallback), verify, assemble."""

import hashlib
import logging
from dataclasses import dataclass

from prometheus_client import Counter, Gauge

from orchestrator_verifier.adapters import Adapter, ExtractiveAdapter, Passage
from orchestrator_verifier.resilience import CircuitBreaker
from orchestrator_verifier.verifier import Checked, verify

log = logging.getLogger("orchestrator")

ANSWERS = Counter("lexledger_answers_total", "Answers produced", ["mode"])
CLAIMS = Counter("lexledger_claims_total", "Claims checked", ["verdict"])
BREAKER_OPEN = Gauge("lexledger_llm_breaker_open", "1 while the model circuit is open")

NO_ANSWER = "No provision in this corpus version answers the question."
RELATIVE_SIMILARITY = 0.8


@dataclass(frozen=True)
class Answer:
    text: str
    mode: str
    claims: list[Checked]  # every checked claim, including dropped ones
    passages: list[dict]  # only the cited ones, in citation order
    prompt_hash: str

    @property
    def abstained(self) -> bool:
        return not self.passages


def relevant(results: list[dict], min_similarity: float, limit: int) -> list[dict]:
    """Passages close enough to the question, in ranking order.

    A passage must clear an absolute floor, so unrelated questions get no answer, and be
    nearly as close as the best one, so loosely related text is not appended to it.
    """
    best = max((r.get("similarity") or 0 for r in results), default=0)
    threshold = max(min_similarity, best * RELATIVE_SIMILARITY)
    return [r for r in results if (r.get("similarity") or 0) >= threshold][:limit]


class AnswerPipeline:
    def __init__(
        self,
        adapter: Adapter,
        breaker: CircuitBreaker,
        min_similarity: float = 0.45,
        max_passages: int = 3,
    ) -> None:
        self.adapter = adapter
        self.fallback = ExtractiveAdapter()
        self.breaker = breaker
        self.min_similarity = min_similarity
        self.max_passages = max_passages

    def run(self, question: str, results: list[dict]) -> Answer:
        selected = relevant(results, self.min_similarity, self.max_passages)
        passages = [
            Passage(r["chunkId"], r["instrument"], r["provisionKey"], r["title"], r["body"])
            for r in selected
        ]
        mode = self.adapter.name
        if not passages:
            draft = self.fallback.generate(question, [])
        elif isinstance(self.adapter, ExtractiveAdapter):
            draft = self.adapter.generate(question, passages)
        else:
            try:
                draft = self.breaker.call(lambda: self.adapter.generate(question, passages))
            except Exception as exc:
                log.warning("model unavailable, using extractive answer: %s", exc)
                draft = self.fallback.generate(question, passages)
                mode = "extractive-fallback"
            BREAKER_OPEN.set(int(self.breaker.is_open))

        checked = verify(draft.claims, passages)
        for claim in checked:
            CLAIMS.labels(claim.verdict).inc()
        accepted = [c for c in checked if c.verdict != "unsupported"]
        order = list(dict.fromkeys(c.chunk_id for c in accepted))
        by_id = {r["chunkId"]: r for r in selected}
        text = " ".join(f"{c.text} [{order.index(c.chunk_id) + 1}]" for c in accepted)
        ANSWERS.labels(mode).inc()
        return Answer(
            text=text or NO_ANSWER,
            mode=mode,
            claims=checked,
            passages=[by_id[i] for i in order],
            prompt_hash=hashlib.sha256(draft.prompt.encode()).hexdigest(),
        )
