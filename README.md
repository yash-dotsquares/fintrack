# FinTrack

FinTrack is an e-commerce analytics API. A MySQL database holds orders,
customers, products and refunds (50,000 generated orders over two years), and
a FastAPI service answers reporting questions over it: monthly revenue, top
customers, and rolling revenue per category.

**Stack:** Python 3.12, FastAPI, async SQLAlchemy (aiomysql), MySQL 8.4,
Docker Compose, uv, pytest, Ruff.

## Quick start

You need Docker with Docker Compose.

```bash
git clone https://github.com/yash-dotsquares/fintrack.git
cd fintrack
cp .env.example .env        # then set the passwords in .env
docker compose up --build
```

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

## Tests

The tests use a fake database connection, so MySQL doesn't need to be running.

```bash
uv sync                # installs dependencies, including pytest and Ruff
uv run pytest -v
```

They cover the response shape of every endpoint, the values passed to SQL
(for example, that `month=2025-12` ends at `2026-01-01`), and `422` responses
for invalid input.

Lint and format checks:

```bash
uv run ruff check .
uv run ruff format --check .
```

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
│   ├── deps.py          # get_connection() dependency (swapped out in tests)
│   ├── queries.py       # all SQL used by the API
│   ├── schemas.py       # Pydantic response models
│   └── routers/         # one file per endpoint group
├── db/
│   ├── schema.sql       # tables, loaded by MySQL on first start
│   └── seed.py          # generates the sample data
├── sql/analytics.sql    # analytical queries Q1–Q6 (CTEs, window functions)
├── docs/star_schema.md  # star schema design for the analytics layer
├── tests/               # pytest suite with a fake database
├── Dockerfile
└── docker-compose.yml
```
