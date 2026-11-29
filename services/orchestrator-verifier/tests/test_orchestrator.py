import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator_verifier.adapters import (
    AdapterError,
    Claim,
    ClaudeAdapter,
    Draft,
    ExtractiveAdapter,
    Passage,
)
from orchestrator_verifier.main import Settings, build_app
from orchestrator_verifier.resilience import CircuitBreaker, CircuitOpen
from orchestrator_verifier.service import NO_ANSWER, AnswerPipeline, relevant
from orchestrator_verifier.verifier import check

BODY = (
    "A controller must retain access logs for 180 days. "
    "Logs are deleted afterwards unless an investigation is open."
)
PASSAGE = Passage(7, "Digital Records Act", "s5", "Retention of logs", BODY)
RESULT = {
    "chunkId": 7,
    "sector": "law",
    "instrument": "Digital Records Act",
    "provisionKey": "s5",
    "title": "Retention of logs",
    "docPath": "law/records.md",
    "effectiveDate": "2024-01-01",
    "contentHash": "a" * 64,
    "body": BODY,
    "similarity": 0.6,
}
QUESTION = "How long must a controller retain access logs?"


def test_extractive_answer_quotes_the_source():
    draft = ExtractiveAdapter().generate(QUESTION, [PASSAGE])
    assert draft.claims[0].text == "A controller must retain access logs for 180 days."
    assert all(check(c, {7: PASSAGE}) == "verbatim" for c in draft.claims)


@pytest.mark.parametrize(
    ("claim", "verdict"),
    [
        (Claim("Controllers must retain access logs for 180 days.", 7), "supported"),
        (Claim("A controller must retain access logs for 90 days.", 7), "unsupported"),
        (Claim("Penalties include imprisonment of directors.", 7), "unsupported"),
        (Claim("A controller must retain access logs for 180 days.", 99), "unsupported"),
        (Claim("  ", 7), "unsupported"),
    ],
)
def test_verifier_rejects_invented_content(claim, verdict):
    assert check(claim, {7: PASSAGE}) == verdict


class Failing:
    name = "claude"
    calls = 0

    def generate(self, question, passages):
        self.calls += 1
        raise TimeoutError("model timed out")


def test_model_failure_falls_back_and_opens_the_circuit():
    adapter = Failing()
    pipeline = AnswerPipeline(adapter, CircuitBreaker(threshold=2, reset_after=60))
    answers = [pipeline.run(QUESTION, [RESULT]) for _ in range(4)]
    assert {a.mode for a in answers} == {"extractive-fallback"}
    assert all("180 days. [1]" in a.text for a in answers)
    assert adapter.calls == 2  # open circuit stops calling the model


def test_unsupported_model_claims_are_dropped():
    class Inventing:
        name = "claude"

        def generate(self, question, passages):
            return Draft([Claim("Logs must be kept for 999 days.", 7)], "prompt")

    answer = AnswerPipeline(Inventing(), CircuitBreaker()).run(QUESTION, [RESULT])
    assert answer.abstained and answer.text == NO_ANSWER
    assert answer.claims[0].verdict == "unsupported"


def test_abstains_when_nothing_is_relevant():
    pipeline = AnswerPipeline(ExtractiveAdapter(), CircuitBreaker())
    answer = pipeline.run("Which planets have rings?", [{**RESULT, "similarity": 0.05}])
    assert answer.abstained


def test_only_passages_close_to_the_best_one_are_used():
    results = [{"similarity": s} for s in (0.86, 0.75, 0.59, 0.30)]
    assert [r["similarity"] for r in relevant(results, 0.45, 3)] == [0.86, 0.75]
    assert relevant([{"similarity": 0.39}], 0.45, 3) == []


def test_circuit_half_opens_after_the_reset_period():
    now = [0.0]
    breaker = CircuitBreaker(threshold=1, reset_after=10, clock=lambda: now[0])

    def boom():
        raise ValueError

    with pytest.raises(ValueError):
        breaker.call(boom)
    with pytest.raises(CircuitOpen):
        breaker.call(lambda: 1)
    now[0] = 11
    assert breaker.call(lambda: 1) == 1
    assert not breaker.is_open


def fake_claude(stop_reason, text):
    response = SimpleNamespace(
        stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)]
    )
    create = lambda **kwargs: response  # noqa: E731
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


def test_claude_adapter_parses_claims():
    text = json.dumps({"claims": [{"text": "Kept for 180 days.", "passage_id": 7}]})
    adapter = ClaudeAdapter("claude-opus-5-5", 1, client=fake_claude("end_turn", text))
    assert adapter.generate(QUESTION, [PASSAGE]).claims == [Claim("Kept for 180 days.", 7)]


@pytest.mark.parametrize(
    ("stop_reason", "text"), [("refusal", ""), ("max_tokens", "{"), ("end_turn", "not json")]
)
def test_claude_adapter_raises_on_unusable_responses(stop_reason, text):
    adapter = ClaudeAdapter("claude-opus-5-5", 1, client=fake_claude(stop_reason, text))
    with pytest.raises(AdapterError):
        adapter.generate(QUESTION, [PASSAGE])


def upstream(audit_status=201):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.path == "/v1/search":
            version = {"seq": 1, "tag": "v1", "commit": "a" * 40, "asOf": "2024-06-01"}
            return httpx.Response(200, json={"version": version, "results": [RESULT]})
        return httpx.Response(audit_status, json={"receiptId": "r"})

    return httpx.MockTransport(handler), seen


def test_ask_returns_citations_and_records_a_receipt():
    transport, seen = upstream()
    client = TestClient(build_app(Settings(internal_token="t"), transport=transport))
    response = client.post(
        "/v1/ask",
        json={"question": QUESTION, "sector": "law"},
        headers={"x-user-id": "alice", "x-user-role": "user"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["citations"][0]["provisionKey"] == "s5"
    assert body["receipt"] == {"receiptId": "r"}
    sent = json.loads(seen[-1].content)
    assert sent["userId"] == "alice" and sent["chunks"][0]["contentHash"] == "a" * 64
    assert seen[-1].headers["x-internal-token"] == "t"


def test_no_answer_is_released_without_a_receipt():
    transport, _ = upstream(audit_status=500)
    client = TestClient(build_app(Settings(internal_token="t"), transport=transport))
    response = client.post("/v1/ask", json={"question": QUESTION, "sector": "law"})
    assert response.status_code == 503
