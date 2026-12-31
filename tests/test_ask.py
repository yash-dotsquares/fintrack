"""Tests for POST /ask with a fake Groq client (see FakeGroq in tests/fakes.py).

The fake replaces only the network call. Everything after it is the real code:
the request sent to Groq, retries, validation into MetricRequest, and the
exception handlers that turn errors into 502 or 503.
"""

from datetime import date

import groq
import pytest

from app.config import settings
from tests.fakes import FAKE_REQUEST, groq_error, metric_reply

TOP_5_JUNE = metric_reply(metric="top_customers", month="2025-06", limit=5)
INVALID_ANSWER = "The language model returned an invalid answer. Try rephrasing."

# ---------- success ----------


def test_valid_question_returns_metric_request(ask_client, fake_llm):
    fake_llm.replies = [TOP_5_JUNE]

    response = ask_client.post(
        "/ask", json={"question": "top 5 customers in June 2025"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "metric": "top_customers",
        "start": None,
        "end": None,
        "month": "2025-06",
        "limit": 5,
        "category": None,
        "days": None,
    }
    assert len(fake_llm.calls) == 1


def test_request_sent_to_groq(ask_client, fake_llm):
    ask_client.post("/ask", json={"question": "  top 5 customers in June 2025  "})

    sent = fake_llm.calls[0]
    system, user = sent["messages"]
    assert sent["model"] == settings.groq_model
    assert sent["temperature"] == 0
    assert sent["response_format"]["json_schema"]["strict"] is True
    assert user == {"role": "user", "content": "top 5 customers in June 2025"}
    assert system["role"] == "system"
    assert f"Today is {date.today().isoformat()}" in system["content"]


def test_question_of_exactly_500_characters_is_accepted(ask_client, fake_llm):
    response = ask_client.post("/ask", json={"question": "x" * 500})

    assert response.status_code == 200
    assert len(fake_llm.calls) == 1


# ---------- bad input: 422 before any LLM call ----------


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   "},  # stripped to "" by str_strip_whitespace
        {"question": "x" * 501},
        {"question": 123},
        {"text": "wrong field name"},
        None,  # no body at all
    ],
)
def test_bad_input_returns_422_without_calling_llm(ask_client, fake_llm, body):
    response = ask_client.post("/ask", json=body)

    assert response.status_code == 422
    assert fake_llm.calls == []  # never spend an LLM call on bad input


# ---------- bad LLM reply: 502, not retried ----------


@pytest.mark.parametrize(
    "reply",
    [
        "not json at all",
        None,  # empty reply
        metric_reply(metric="top_customers", month="2025-06", limit=500),
        metric_reply(metric="top_customers", month="2025-13"),
        metric_reply(metric="rolling_revenue", category="Toys", days=1),
        metric_reply(metric="revenue_forecast"),
        '{"metric": "top_customers"}',  # fields missing
    ],
)
def test_invalid_llm_reply_returns_502(ask_client, fake_llm, reply):
    fake_llm.replies = [reply]

    response = ask_client.post("/ask", json={"question": "anything"})

    assert response.status_code == 502
    assert response.json() == {"detail": INVALID_ANSWER}
    assert len(fake_llm.calls) == 1  # asking again would give the same answer


def test_groq_output_parse_failure_returns_502(ask_client, fake_llm):
    body = {"error": {"type": "invalid_request_error", "code": "output_parse_failed"}}
    fake_llm.replies = [groq_error(groq.BadRequestError, 400, body=body)]

    response = ask_client.post("/ask", json={"question": "anything"})

    assert response.status_code == 502
    assert response.json() == {"detail": INVALID_ANSWER}
    assert len(fake_llm.calls) == 1


# ---------- Groq unavailable: retried, then 503 or 502 ----------


def test_rate_limited_on_every_attempt_returns_503(ask_client, fake_llm):
    fake_llm.replies = [groq_error(groq.RateLimitError, 429)]

    response = ask_client.post("/ask", json={"question": "anything"})

    assert response.status_code == 503
    assert "Retry-After" in response.headers
    assert len(fake_llm.calls) == 3  # stop_after_attempt(3)


def test_rate_limited_once_then_succeeds(ask_client, fake_llm):
    fake_llm.replies = [groq_error(groq.RateLimitError, 429), TOP_5_JUNE]

    response = ask_client.post("/ask", json={"question": "anything"})

    assert response.status_code == 200
    assert response.json()["metric"] == "top_customers"
    assert len(fake_llm.calls) == 2


@pytest.mark.parametrize(
    "error",
    [
        groq_error(groq.InternalServerError, 500),
        groq.APIConnectionError(request=FAKE_REQUEST),
    ],
    ids=["server_error", "connection_error"],
)
def test_groq_down_on_every_attempt_returns_502(ask_client, fake_llm, error):
    fake_llm.replies = [error]

    response = ask_client.post("/ask", json={"question": "anything"})

    assert response.status_code == 502
    assert response.json() == {"detail": "The language model is currently unavailable."}
    assert len(fake_llm.calls) == 3


# ---------- our own bug: not hidden, not retried ----------


def test_other_bad_request_is_raised_not_hidden(ask_client, fake_llm):
    # Any other 400 means our request is wrong. It should surface as a 500 with
    # the real error in the logs, not be disguised as "the model failed".
    body = {"error": {"type": "invalid_request_error", "code": "invalid_schema"}}
    fake_llm.replies = [groq_error(groq.BadRequestError, 400, body=body)]

    with pytest.raises(groq.BadRequestError):
        ask_client.post("/ask", json={"question": "anything"})

    assert len(fake_llm.calls) == 1


# ---------- GET /ask/stream (SSE) ----------

STREAM_URL = "/ask/stream"


def sse_events(text):
    """Split an SSE body into (event, data) pairs; event is None for plain data."""
    events = []
    for block in text.strip().split("\n\n"):
        event, data = None, []
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data:"):
                data.append(line.removeprefix("data:").removeprefix(" "))
        events.append((event, "\n".join(data)))
    return events


def test_stream_sends_text_chunks_then_done(ask_client, fake_llm):
    fake_llm.stream_chunks = ["Use ", None, "top_customers", "", " for June."]

    response = ask_client.get(STREAM_URL, params={"question": "top 5 in June 2025"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert sse_events(response.text) == [
        (None, "Use "),  # empty and None chunks are skipped
        (None, "top_customers"),
        (None, " for June."),
        ("done", ""),
    ]
    assert fake_llm.streams[0].closed


def test_stream_sends_plain_text_and_a_plain_text_prompt(ask_client, fake_llm):
    fake_llm.stream_chunks = ['He said "hi"\nnext line']

    response = ask_client.get(STREAM_URL, params={"question": "  anything  "})

    # raw_data: no JSON quotes, and a newline becomes a second data: line
    assert 'data: He said "hi"\ndata: next line\n\n' in response.text
    sent = fake_llm.calls[0]
    assert sent["stream"] is True
    assert sent["messages"][1]["content"] == "anything"
    assert "response_format" not in sent  # plain text, not the JSON schema
    assert "top_customers" in sent["messages"][0]["content"]  # knows the metrics


@pytest.mark.parametrize(
    "params",
    [{}, {"question": ""}, {"question": "   "}, {"question": "x" * 501}],
)
def test_stream_bad_question_returns_422_without_calling_llm(
    ask_client, fake_llm, params
):
    response = ask_client.get(STREAM_URL, params=params)

    assert response.status_code == 422
    assert fake_llm.calls == []


def test_stream_rate_limited_before_any_text_returns_503(ask_client, fake_llm):
    fake_llm.replies = [groq_error(groq.RateLimitError, 429)]

    response = ask_client.get(STREAM_URL, params={"question": "anything"})

    assert response.status_code == 503  # not 200: the stream never started
    assert len(fake_llm.calls) == 3


def test_stream_rate_limited_once_then_streams(ask_client, fake_llm):
    fake_llm.replies = [groq_error(groq.RateLimitError, 429), metric_reply()]

    response = ask_client.get(STREAM_URL, params={"question": "anything"})

    assert response.status_code == 200
    assert sse_events(response.text)[-1] == ("done", "")
    assert len(fake_llm.calls) == 2


@pytest.mark.parametrize(
    "error",
    [
        groq.APIConnectionError(request=FAKE_REQUEST),
        groq.APIError("stream error event", FAKE_REQUEST, body=None),
    ],
    ids=["connection_error", "other_api_error"],
)
def test_stream_failing_midway_sends_error_event(ask_client, fake_llm, error):
    fake_llm.stream_chunks = ["Use ", error, "never sent"]

    response = ask_client.get(STREAM_URL, params={"question": "anything"})

    assert response.status_code == 200  # already sent before the failure
    events = sse_events(response.text)
    assert events[0] == (None, "Use ")
    assert events[-1][0] == "error"
    assert "done" not in [event for event, _ in events]
    assert len(fake_llm.calls) == 1  # never retried midway: no repeated text
    assert fake_llm.streams[0].closed
