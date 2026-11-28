import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic.alias_generators import to_camel
from pydantic_settings import BaseSettings

from lexcommon.logging import request_id_var
from lexcommon.web import create_app
from orchestrator_verifier.adapters import ClaudeAdapter, ExtractiveAdapter
from orchestrator_verifier.resilience import CircuitBreaker
from orchestrator_verifier.service import AnswerPipeline


class Settings(BaseSettings):
    retrieval_url: str = "http://retrieval-service:8000"
    audit_url: str = "http://review-audit:8080"
    internal_token: SecretStr
    # "extractive" needs no network. "claude" also needs ANTHROPIC_API_KEY.
    answer_mode: Literal["extractive", "claude"] = "extractive"
    claude_model: str = "claude-opus-5-5"
    llm_timeout_seconds: float = 20.0
    breaker_threshold: int = 3
    breaker_reset_seconds: float = 30.0
    # Calibrated for all-MiniLM-L6-v2; recalibrate if the embedding model changes.
    min_similarity: float = 0.45
    log_level: str = "INFO"


class Api(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AskRequest(Api):
    question: str = Field(min_length=3, max_length=1000)
    sector: Literal["law", "finance", "all"]
    as_of: str | None = Field(default=None, max_length=64)


class Version(Api):
    seq: int
    tag: str
    commit: str
    as_of: str


class Claim(Api):
    text: str
    citation: int | None
    verdict: Literal["verbatim", "supported", "unsupported"]


class Citation(Api):
    index: int
    chunk_id: int
    sector: str
    instrument: str
    provision_key: str
    title: str
    doc_path: str
    effective_date: str
    content_hash: str
    body: str


class AskResponse(Api):
    answer: str
    abstained: bool
    mode: str
    version: Version
    claims: list[Claim]
    citations: list[Citation]
    receipt: dict


def build_app(settings: Settings | None = None, pipeline: AnswerPipeline | None = None,
              transport: httpx.BaseTransport | None = None):
    settings = settings or Settings()
    if pipeline is None:
        adapter = (
            ClaudeAdapter(settings.claude_model, settings.llm_timeout_seconds)
            if settings.answer_mode == "claude"
            else ExtractiveAdapter()
        )
        pipeline = AnswerPipeline(
            adapter,
            CircuitBreaker(settings.breaker_threshold, settings.breaker_reset_seconds),
            settings.min_similarity,
        )
    client = httpx.Client(timeout=10, transport=transport)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        client.close()

    app = create_app("orchestrator-verifier", log_level=settings.log_level, lifespan=lifespan)

    def post(service: str, url: str, body: dict, headers: dict) -> dict:
        headers = {**headers, "x-request-id": request_id_var.get()}
        try:
            response = client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(503, f"{service} unavailable") from exc
        if response.status_code == 404:
            raise HTTPException(404, response.json().get("detail", "not found"))
        if response.is_error:
            raise HTTPException(503, f"{service} returned {response.status_code}")
        return response.json()

    @app.post("/v1/ask", response_model=AskResponse)
    def ask(
        request: AskRequest,
        x_user_id: Annotated[str, Header(include_in_schema=False)] = "anonymous",
        x_user_role: Annotated[str, Header(include_in_schema=False)] = "user",
    ):
        found = post(
            "retrieval",
            f"{settings.retrieval_url}/v1/search",
            {"query": request.question, "sector": request.sector, "asOf": request.as_of, "k": 5},
            {"x-user-role": x_user_role},
        )
        answer = pipeline.run(request.question, found["results"])
        order = [p["chunkId"] for p in answer.passages]
        claims = [
            Claim(
                text=c.text,
                citation=order.index(c.chunk_id) + 1 if c.chunk_id in order else None,
                verdict=c.verdict,
            )
            for c in answer.claims
        ]
        citations = [
            Citation(
                index=i,
                chunk_id=p["chunkId"],
                sector=p["sector"],
                instrument=p["instrument"],
                provision_key=p["provisionKey"],
                title=p["title"],
                doc_path=p["docPath"],
                effective_date=p["effectiveDate"],
                content_hash=p["contentHash"],
                body=p["body"],
            )
            for i, p in enumerate(answer.passages, start=1)
        ]
        receipt_id = str(uuid.uuid4())
        # No receipt, no answer: an unrecorded answer could never be audited.
        receipt = post(
            "review-audit",
            f"{settings.audit_url}/v1/receipts",
            {
                "receiptId": receipt_id,
                "userId": x_user_id,
                "question": request.question,
                "answer": answer.text,
                "mode": answer.mode,
                "sector": request.sector,
                "corpusTag": found["version"]["tag"],
                "corpusCommit": found["version"]["commit"],
                "corpusSeq": found["version"]["seq"],
                "promptHash": answer.prompt_hash,
                "chunks": [
                    {
                        "chunkId": c.chunk_id,
                        "docPath": c.doc_path,
                        "provisionKey": c.provision_key,
                        "contentHash": c.content_hash,
                    }
                    for c in citations
                ],
                "claims": [
                    {"text": c.text, "chunkId": c.chunk_id, "verdict": c.verdict}
                    for c in answer.claims
                ],
            },
            {
                "x-internal-token": settings.internal_token.get_secret_value(),
                "idempotency-key": receipt_id,
            },
        )
        return AskResponse(
            answer=answer.text,
            abstained=answer.abstained,
            mode=answer.mode,
            version=Version.model_validate(found["version"]),
            claims=claims,
            citations=citations,
            receipt=receipt,
        )

    return app
