"""Exercise the SDK's actual request and response handling without network calls."""

import json
from decimal import Decimal

import httpx2
import pytest
from openai import OpenAI

from matching_core.extraction import ExtractionError
from matching_core.openai_extraction import DEFAULT_MODEL, OpenAIExtractor, Usage

FIELDS = {"vendor": "Acme Inc.", "amount": "10.25", "date": "2026-11-10", "po_number": "001"}
COUNT = {"object": "response.input_tokens", "input_tokens": 100}


def response(fields=FIELDS, *, status="completed", refusal=False):
    part = {"type": "output_text", "text": json.dumps(fields), "annotations": []}
    if refusal:
        part = {"type": "refusal", "refusal": "Unavailable"}
    return {
        "object": "response",
        "id": "resp_test",
        "model": DEFAULT_MODEL,
        "status": status,
        "output": [{"type": "message", "role": "assistant", "content": [part]}],
        "usage": {
            "input_tokens": 100, "output_tokens": 40, "total_tokens": 140,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }


@pytest.fixture
def transport():
    requests, replies = [], []

    def handle(request):
        requests.append((request.url.path, json.loads(request.content)))
        result = replies.pop(0)
        if result == "failure":
            return httpx2.Response(503, json={"error": {"message": "unavailable"}})
        return httpx2.Response(200, json=result)

    with OpenAI(
        api_key="offline-test",
        base_url="https://example.invalid/v1",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handle)),
    ) as client:
        yield client, requests, replies


def test_count_and_generation_use_same_schema_and_input(transport):
    client, requests, replies = transport
    replies.extend([COUNT, response()])
    run = OpenAIExtractor(client, 140)
    invoice = run.extract("a.pdf", "Acme Inc. 10.25 2026-11-10 PO 001")
    assert invoice.po_number == "001"
    assert invoice.amount == Decimal("10.25")
    assert run.remaining == 0
    assert [path for path, _ in requests] == ["/v1/responses/input_tokens", "/v1/responses"]
    preflight, actual = [body for _, body in requests]
    assert actual == {**preflight, "max_output_tokens": 40, "store": False}
    assert preflight["text"]["format"]["strict"] is True
    with pytest.raises(ExtractionError, match="BUDGET_EXHAUSTED"):
        run.extract("b.pdf", "second")
    assert len(requests) == 2


@pytest.mark.parametrize("budget, calls", [(0, 0), (115, 1)])
def test_no_generation_when_budget_is_too_small(transport, budget, calls):
    client, requests, replies = transport
    replies.append(COUNT)
    run = OpenAIExtractor(client, budget)
    for name in ("a.pdf", "b.pdf"):
        with pytest.raises(ExtractionError, match="BUDGET_EXHAUSTED"):
            run.extract(name, "sample")
    assert len(requests) == calls
    assert not run.usage


@pytest.mark.parametrize("reply, reason", [
    (response({**FIELDS, "date": None}), "EXTRACTION_INCOMPLETE"),
    (response(status="incomplete"), "OPENAI_INCOMPLETE"),
    (response(refusal=True), "OPENAI_REFUSED"),
])
def test_unusable_responses_are_still_charged(transport, reply, reason):
    client, requests, replies = transport
    replies.extend([COUNT, reply])
    run = OpenAIExtractor(client, 1000)
    with pytest.raises(ExtractionError, match=reason):
        run.extract("a.pdf", "sample")
    assert run.remaining == 860
    assert run.usage[0].total == 140
    assert requests[1][1]["max_output_tokens"] == 512


@pytest.mark.parametrize("sequence, reason", [
    (["failure"], "TOKEN_COUNT_FAILED"),
    ([COUNT, "failure"], "OPENAI_REQUEST_FAILED"),
    ([COUNT, {**response(), "usage": None}], "USAGE_UNKNOWN"),
])
def test_uncertain_usage_or_api_errors_stop_without_retries(transport, sequence, reason):
    client, requests, replies = transport
    replies.extend(sequence)
    run = OpenAIExtractor(client, 1000)
    with pytest.raises(ExtractionError, match=reason):
        run.extract("a.pdf", "sample")
    with pytest.raises(ExtractionError, match="RUN_STOPPED"):
        run.extract("b.pdf", "another")
    assert len(requests) == len(sequence)


def test_price_accounts_for_caching_and_does_not_guess_other_rates():
    usage = Usage("a.pdf", 1000, 100, 200, 100)
    assert usage.estimated_usd(DEFAULT_MODEL) == Decimal("0.0001345")
    assert usage.estimated_usd("other-model") is None
