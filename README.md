# FinTrack

FinTrack is an e-commerce analytics API. A MySQL database holds orders,
customers, products and refunds (50,000 generated orders over two years), and
a FastAPI service answers reporting questions over it: monthly revenue, top
customers, and rolling revenue per category.

It also has:

- **`POST /ask`**: turns a plain-English question into a validated metric
  request using an LLM (Groq), plus a streamed plain-text version
  (`GET /ask/stream`)
- **a dlt pipeline** that copies the MySQL tables to Parquet files
  incrementally

**Stack:** Python 3.12, FastAPI, async SQLAlchemy (aiomysql), MySQL 8.4,
Docker Compose, dlt, Groq, uv, pytest, Ruff.

## Quick start

You need Docker with Docker Compose.

```bash
git clone https://github.com/yash-dotsquares/fintrack.git
cd fintrack
cp .env.example .env        # then set the passwords and GROQ_API_KEY in .env
docker compose up --build
```

`/ask` needs a free Groq API key from https://console.groq.com/keys.

On the first run this:

1. starts MySQL and creates the tables from `db/schema.sql`
2. runs the seed script once (about 30 seconds), which fills every table
3. starts the API on **http://localhost:8001**

Interactive API docs: **http://localhost:8001/docs**

Later runs skip the seeding step and keep your data.

### Settings (`.env`)

| Variable | Used for |
|---|---|
| `MYSQL_ROOT_PASSWORD` | MySQL root user (container setup and healthcheck) |
| `MYSQL_USER`, `MYSQL_PASSWORD` | the app user that the API and seed script log in as |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE` | where to connect when running outside Docker (`localhost`, `3306`, `fintrack`) |
| `GROQ_API_KEY` | **required**: the Groq API key for `/ask`. The settings load at startup, so the API, the pipeline and the scripts all need it. |
| `GROQ_MODEL` | optional, default `openai/gpt-oss-20b`. It must support strict structured outputs (`openai/gpt-oss-20b`, `openai/gpt-oss-120b` or `qwen/qwen3.8-27b`). |

Inside Docker Compose, the host is set to the `mysql` service automatically.

## API

The seed script uses a fixed random seed (42), so a fresh start always
creates the same data and you should see exactly the numbers below.

On Windows PowerShell, type `curl.exe` instead of `curl`.

### `GET /health`

Checks that the API can reach the database.

```bash
curl http://localhost:8001/health
```

```json
{"status": "ok", "database": "ok"}
```

It returns `503` if MySQL is unreachable.

### `GET /metrics/revenue/monthly`

Revenue, order count and average order value (AOV) per month.

| Parameter | Rules |
|---|---|
| `start`, `end` | dates (`YYYY-MM-DD`), both inclusive; `start` must not be after `end` |

```bash
curl "http://localhost:8001/metrics/revenue/monthly?start=2025-01-01&end=2025-02-28"
```

```json
[
  {"month": "2025-01", "revenue": 20499658.27, "orders": 778, "aov": 26349.18},
  {"month": "2025-02", "revenue": 21883516.52, "orders": 744, "aov": 29413.33}
]
```

### `GET /customers/top`

The customers who spent the most in a month, ranked with `RANK()`. Customers
who tie share a rank, so a tie at the cut-off can return more than `limit` rows.

| Parameter | Rules |
|---|---|
| `month` | `YYYY-MM`, month 01–12 |
| `limit` | 1–100, default 10 |

```bash
curl "http://localhost:8001/customers/top?month=2025-06&limit=2"
```

```json
[
  {"customer_rank": 1, "customer_id": 1150, "full_name": "Kenneth Torres", "total_spent": 422152.22, "orders": 4},
  {"customer_rank": 2, "customer_id": 112, "full_name": "Julie Roberts", "total_spent": 305622.31, "orders": 2}
]
```

### `GET /categories/rolling-revenue`

Daily revenue for one category, with an N-day rolling average.

| Parameter | Rules |
|---|---|
| `category` | required, for example `Electronics`, `Books`, `Home & Kitchen` |
| `days` | window size, 2–100, default 7 |

```bash
curl "http://localhost:8001/categories/rolling-revenue?category=Electronics&days=7"
```

```json
[
  {"category": "Electronics", "order_day": "2025-01-06", "daily_revenue": 76869.22, "rolling_avg": null},
  {"category": "Electronics", "order_day": "2025-01-07", "daily_revenue": 174286.98, "rolling_avg": 198339.02}
]
```

- `rolling_avg` is the total revenue of the last N **calendar** days divided by
  N, so a day with no sales counts as 0.
- It is `null` for the first N − 1 days, which don't have a full window yet.
- An unknown category returns an empty list.
- Encode `&` in category names: `category=Home%20%26%20Kitchen`.

In every endpoint, revenue means `quantity × purchase_price`, and `CANCELLED`
orders are excluded. Invalid parameters return `422`.

### `POST /ask`

Turns a question into the parameters of one of the endpoints above. The LLM
returns a **metric request, never SQL**, and the endpoint doesn't run the
query yet: it only returns the request.

| Field | Rules |
|---|---|
| `question` | 1–500 characters (leading and trailing spaces are removed) |

```bash
curl -X POST http://localhost:8001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "top 5 customers in June 2025"}'
```

On Windows PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8001/ask -ContentType "application/json" -Body '{"question": "top 5 customers in June 2025"}'
```

```json
{"metric": "top_customers", "start": null, "end": null, "month": "2025-06", "limit": 5, "category": null, "days": null}
```

- `metric` is one of `monthly_revenue`, `top_customers`, `rolling_revenue` or
  `unsupported`. Questions the metrics can't answer, such as "what's the
  weather in Delhi?", return `unsupported` with every other field `null`.
- Fields the metric doesn't use are `null`. A missing `limit` or `days` is
  `null` too, which means the endpoint's default (10 and 7).
- Relative dates such as "last month" or "last quarter" are resolved against
  today's date. The dates are worked out in Python and given to the model,
  because LLMs are unreliable at date arithmetic.
- The reply is validated with the same limits as the endpoints (for example
  `limit` 1–100). The model call uses `temperature=0`, so the same question
  gives the same answer.

| Status | When |
|---|---|
| `422` | the question is empty, only spaces, or over 500 characters |
| `502` | the model's answer is not a valid metric request, or Groq is down |
| `503` | Groq's rate limit was hit (with a `Retry-After` header) |

Rate limits and Groq server or network errors are retried up to 3 times with
backoff before `503` or `502` is returned. Groq's free tier allows about
10 requests per minute and 100 per day for these models.

### `GET /ask/stream`

Streams a short plain-English explanation of which metric answers the
question, as [Server-Sent Events](https://html.spec.whatwg.org/multipage/server-sent-events.html),
a few words at a time.

| Parameter | Rules |
|---|---|
| `question` | 1–500 characters |

`-N` turns off curl's buffering, so you see the text arrive in pieces:

```bash
curl -N -G "http://localhost:8001/ask/stream" --data-urlencode "question=top 5 customers in June 2025"
```

```
data: Use

data:  the top_customers metric

...

event: done
data:

```

- Each `data:` event is a piece of text. The wording varies between runs.
- The stream ends with an `event: done` event. If Groq fails midway it ends
  with an `event: error` event instead: the `200` status was already sent, so
  the error can't change it.
- A rate limit before any text arrives returns `503`, the same as `/ask`.

## Tests

The tests use a fake database connection and a fake Groq client, so MySQL
doesn't need to be running and no API calls are made.

```bash
uv sync                # installs dependencies, including pytest and Ruff
uv run pytest -v
```

They cover:

- the response shape of every endpoint
- the values passed to SQL (for example, that `month=2025-12` ends at
  `2026-01-01`)
- `422` responses for invalid input
- for `/ask`: the request sent to Groq, retries, invalid model answers
  (`502`), rate limits (`503`), and the stream's events, including a failure
  midway

Lint and format checks:

```bash
uv run ruff check .
uv run ruff format --check .
```

## Data pipeline: MySQL → Parquet

`pipeline/mysql_to_parquet.py` uses [dlt](https://dlthub.com/) to copy the
five tables to Parquet files in `data/bronze/fintrack/` (ignored by git). It
loads **incrementally**: each run copies only rows whose `updated_at` changed
since the last run.

It runs on your machine against MySQL on `localhost:3306`, so your `.env`
needs `MYSQL_HOST=localhost`:

```bash
docker compose up -d mysql seed                            # if not already running
uv run python -m pipeline.mysql_to_parquet --full-refresh  # first run: load everything
uv run python -m pipeline.mysql_to_parquet                 # later runs: only changes
```

A second run with no changes in MySQL loads 0 rows. To see an incremental
load, change some data and run it again:

```bash
uv run python -m pipeline.simulate_changes   # 50 PENDING orders -> SHIPPED, 20 new orders
uv run python -m pipeline.mysql_to_parquet   # loads orders 70, order_items 37
```

`simulate_changes` writes to your real database. Options: `--updates N` and
`--inserts N` (defaults 50 and 20).

Rows are **appended**, so a changed row appears in Bronze once per version
(after the run above: 50,070 order rows, 50,020 distinct ids). Deletes in
MySQL are not picked up.

Check the result with DuckDB:

```bash
uv run python -c "import duckdb; print(duckdb.execute('SELECT COUNT(*), COUNT(DISTINCT id) FROM read_parquet(?)', ['data/bronze/fintrack/orders/*.parquet']).fetchall())"
```

Use `--full-refresh` again whenever the Parquet files and dlt's saved state
get out of step: it drops both and reloads everything.

## Running the API without Docker

For development with auto-reload, run only MySQL and the seed in Docker and
the API on your machine:

```bash
uv sync
docker compose up -d mysql seed
uv run uvicorn app.main:app --reload --port 8001
```

Your `.env` needs `MYSQL_HOST=localhost` for this. Stop the `api` container
first if it is running, because both use port 8001.

## Common tasks

| Task | Command |
|---|---|
| View logs | `docker compose logs -f api` |
| Rebuild the API after code changes | `docker compose up -d --build` |
| Try 10 sample questions on `/ask` (uses 10 Groq requests) | `uv run python -m scripts.try_llm` (results in `docs/llm_trials.md`) |
| Reseed (wipes all data) | `docker compose run --rm seed python db/seed.py --force` |
| Stop everything | `docker compose down` |
| Start from scratch (deletes the database volume) | `docker compose down -v` |

## Project structure

```
fintrack/
├── app/
│   ├── main.py          # creates the app and registers the routers
│   ├── config.py        # settings from environment variables / .env
│   ├── db.py            # async SQLAlchemy engine
│   ├── deps.py          # get_connection() and get_llm() dependencies (swapped out in tests)
│   ├── llm.py           # question -> MetricRequest with Groq: prompt, retries, logging
│   ├── queries.py       # all SQL used by the API
│   ├── schemas.py       # Pydantic request and response models
│   └── routers/         # one file per endpoint group
├── db/
│   ├── schema.sql       # tables, loaded by MySQL on first start
│   └── seed.py          # generates the sample data
├── pipeline/
│   ├── mysql_to_parquet.py  # dlt incremental load MySQL -> Parquet
│   └── simulate_changes.py  # updates + inserts to test incremental loads
├── scripts/try_llm.py   # runs 10 sample questions through /ask's LLM call
├── sql/analytics.sql    # analytical queries Q1–Q10 (CTEs, window functions)
├── docs/
│   ├── star_schema.md   # star schema design for the analytics layer
│   └── llm_trials.md    # results of scripts/try_llm.py
├── tests/               # pytest suite with a fake database and a fake Groq client
├── Dockerfile
└── docker-compose.yml
```
