"""Turn a plain-English analytics question into a validated MetricRequest.

Run a quick check with:
    uv run python -m app.llm
"""

import logging
import time
from datetime import date, timedelta

import groq
from groq import Groq
from pydantic import ValidationError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import settings
from app.schemas import MetricRequest

logger = logging.getLogger(__name__)

DATA_START = date(2025, 1, 1)
DATA_END = date(2026, 12, 20)

# Must match products.category exactly (see CATEGORIES in db/seed.py).
CATEGORIES = (
    "Accessories",
    "Beauty",
    "Books",
    "Electronics",
    "Fashion",
    "Furniture",
    "Grocery",
    "Home & Kitchen",
    "Sports",
    "Toys",
)

# Built once at import. It only changes if MetricRequest changes.
METRIC_SCHEMA = MetricRequest.model_json_schema()

SYSTEM_PROMPT = """\
You turn questions about FinTrack sales data into one metric request.
Today is {today}. The data covers {data_start} to {data_end}; there is no data \
after {data_end}.

Metrics:
- monthly_revenue: revenue, order count and average order value per month, \
from start to end (both YYYY-MM-DD, both inclusive). Use it for questions about \
revenue, sales, orders or average order value over a period.
- top_customers: customers ranked by total spend in one month (YYYY-MM). \
limit is how many to return (1-100).
- rolling_revenue: daily revenue and an N-day rolling average for one product \
category. days is the window size (2-100).
- unsupported: anything the metrics above cannot answer, such as other data, \
forecasts, opinions or general knowledge.

Rules:
- Fill only the fields the chosen metric uses. Set every other field to null.
- If the question gives no limit or days, set them to null; the API then uses \
its defaults (limit 10, days 7).
- For relative dates, copy the exact dates from "Calendar periods" below. \
"Last" always means the previous complete period, never the current one.
- monthly_revenue needs both start and end. If no period is given, use the last \
12 months of data. Use this for general questions such as "how are we doing?".
- top_customers needs a month. If none is given, use {latest_month}.
- category must be exactly one of: {categories}. If the question names a \
category not in this list, return unsupported.
- Never stretch a metric to fit a question. If none fits, return unsupported \
with every other field null.

Calendar periods (worked out from today; use these exact values):
{calendar_periods}
"""


class LLMResponseError(Exception):
    """The LLM replied, but the reply is not a valid MetricRequest."""


def quarter_start(day: date) -> date:
    return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)


def calendar_periods(today: date) -> str:
    """Work out "this/last month, quarter, year" in Python.

    LLMs are unreliable at date arithmetic: without this, "last quarter" on
    2026-12-30 came back as Oct 1 to Dec 20 (the current quarter). The lines
    use the field names (month=, start=, end=) and name the period, because
    with plain "A to B" lines the model still copied the wrong year.
    """
    this_month = today.replace(day=1)
    last_month = (this_month - timedelta(days=1)).replace(day=1)

    this_quarter = quarter_start(today)
    last_quarter_end = this_quarter - timedelta(days=1)
    last_quarter = quarter_start(last_quarter_end)
    next_quarter = quarter_start(this_quarter + timedelta(days=92))
    this_quarter_end = next_quarter - timedelta(days=1)

    def quarter_name(start: date) -> str:
        return f"Q{(start.month - 1) // 3 + 1} {start.year}"

    year = today.year
    return "\n".join(
        [
            f"- this month: month={this_month:%Y-%m}",
            f"- last month: month={last_month:%Y-%m}",
            f"- this quarter ({quarter_name(this_quarter)}): "
            f"start={this_quarter}, end={this_quarter_end}",
            f"- last quarter ({quarter_name(last_quarter)}): "
            f"start={last_quarter}, end={last_quarter_end}",
            f"- this year ({year}): start={year}-01-01, end={year}-12-31",
            f"- last year ({year - 1}): start={year - 1}-01-01, end={year - 1}-12-31",
        ]
    )


def build_system_prompt(today: date) -> str:
    # Built per call, so a server that runs past midnight uses the new date.
    return SYSTEM_PROMPT.format(
        today=today.isoformat(),
        data_start=DATA_START.isoformat(),
        data_end=DATA_END.isoformat(),
        latest_month=DATA_END.strftime("%Y-%m"),
        categories=", ".join(CATEGORIES),
        calendar_periods=calendar_periods(today),
    )


def is_output_parse_failure(error: groq.BadRequestError) -> bool:
    """True when Groq rejected the model's own output, not our request.

    Groq returns 400 with code "output_parse_failed" when the model writes text
    that does not fit the strict schema (seen once: it wrote its reasoning).
    """
    body = error.body if isinstance(error.body, dict) else {}
    details = body.get("error", body)
    return isinstance(details, dict) and details.get("code") == "output_parse_failed"


STREAM_PROMPT_HEAD = """\
Below are the instructions FinTrack uses to turn a question into a metric \
request. Use them to decide the metric and its parameters, but do not output \
the request itself.

---
"""

STREAM_PROMPT_TAIL = """\
---

Your task: in 2-3 short plain-English sentences, say which metric (use its \
exact name) answers the user's question and with which parameters, or why it \
is unsupported. No JSON, no SQL and no made-up numbers: the data has not been \
queried yet.
"""


def build_stream_prompt(today: date) -> str:
    # Wraps the /ask prompt so both endpoints follow the same metrics and rules.
    return STREAM_PROMPT_HEAD + build_system_prompt(today) + STREAM_PROMPT_TAIL


def log_usage(response, latency_ms: float) -> None:
    usage = response.usage
    details = usage.completion_tokens_details
    reasoning_tokens = details.reasoning_tokens if details else None
    logger.info(
        "llm call model=%s prompt_tokens=%s completion_tokens=%s "
        "reasoning_tokens=%s latency_ms=%.0f",
        response.model,
        usage.prompt_tokens,
        usage.completion_tokens,
        reasoning_tokens,
        latency_ms,
    )


# One retry policy for every Groq call: 429, 5xx and network errors, at most 3
# attempts. Never 400s: a bad request fails the same way every time.
llm_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(
        (
            groq.RateLimitError,  # 429
            groq.InternalServerError,  # 5xx
            groq.APIConnectionError,  # network errors and timeouts
        )
    ),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)


@llm_retry
def classify_metric(question: str, client: Groq) -> MetricRequest:
    started = time.perf_counter()
    try:
        response = create_completion(client, question)
    except groq.BadRequestError as e:
        if not is_output_parse_failure(e):
            raise  # our request is wrong: a real bug, not the model's fault
        logger.warning("llm output did not fit the schema: %s", e.body)
        raise LLMResponseError("LLM output did not fit the schema") from e
    log_usage(response, (time.perf_counter() - started) * 1000)

    content = response.choices[0].message.content
    try:
        # Also covers content=None: Pydantic rejects it as invalid JSON input.
        return MetricRequest.model_validate_json(content)
    except ValidationError as e:
        logger.warning("llm reply failed validation: %r", content)
        raise LLMResponseError("LLM reply is not a valid MetricRequest") from e


def create_completion(client: Groq, question: str):
    return client.chat.completions.create(
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": build_system_prompt(date.today())},
            {"role": "user", "content": question},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "metric_request",
                "strict": True,
                "schema": METRIC_SCHEMA,
            },
        },
        reasoning_effort="low",
        # Same question, same answer. The default (1.0) gave different fields
        # for the same question across runs.
        temperature=0,
    )


@llm_retry
def start_answer_stream(question: str, client: Groq):
    """Start a streamed plain-text answer. Returns the Groq stream to iterate.

    Retries cover starting the stream only: Groq reports 429 and 5xx here,
    before any text arrives. Retrying mid-stream would repeat words the user
    has already seen.
    """
    return client.chat.completions.create(
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": build_stream_prompt(date.today())},
            {"role": "user", "content": question},
        ],
        stream=True,
        reasoning_effort="low",
        include_reasoning=False,  # gpt-oss reasoning is not part of the answer
        max_completion_tokens=200,
        temperature=0,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    from app.deps import get_llm  # the same client the API uses

    print(classify_metric("top 5 customers in June 2025", get_llm()))
