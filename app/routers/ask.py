import logging
from collections.abc import Iterable
from typing import Annotated

import groq
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.deps import LLMClient
from app.llm import classify_metric, start_answer_stream
from app.schemas import AskRequest, MetricRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ask", tags=["ask"])


def validate_question(
    question: Annotated[str, Query(min_length=1, max_length=500)],
) -> str:
    question = question.strip()

    if not question:
        raise HTTPException(
            status_code=422,
            detail="Question cannot be empty.",
        )

    return question


def answer_stream(
    question: Annotated[str, Depends(validate_question)],
    client: LLMClient,
) -> groq.Stream:
    # Runs before the response starts, so a 429 or 5xx from Groq (after the
    # retries) still reaches the exception handlers in main.py as a 503 / 502.
    # Inside the generator below it would arrive after the 200 was sent.
    return start_answer_stream(question, client)


@router.post("", response_model=MetricRequest)
def ask(request: AskRequest, client: LLMClient) -> MetricRequest:
    return classify_metric(request.question, client)


@router.get("/stream", response_class=EventSourceResponse)
def ask_stream(
    stream: Annotated[groq.Stream, Depends(answer_stream)],
) -> Iterable[ServerSentEvent]:
    # `with` closes the Groq connection even if the client disconnects midway.
    with stream:
        try:
            for chunk in stream:
                content = chunk.choices[0].delta.content
                if content:
                    yield ServerSentEvent(raw_data=content)
        except groq.APIError:
            # The 200 is already sent, so the error can only be reported as an
            # event. APIError is the parent of every Groq error.
            logger.exception("llm stream failed midway")
            yield ServerSentEvent(
                event="error",
                raw_data="The language model stopped responding. Please try again.",
            )
            return

    # Browsers' EventSource drops events with no data line, so send an empty one.
    yield ServerSentEvent(event="done", raw_data="")
