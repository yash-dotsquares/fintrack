"""Incremental load: MySQL -> Parquet (Bronze) with dlt, using updated_at.

Run from the fintrack folder:
    uv run python -m pipeline.mysql_to_parquet                 # incremental
    uv run python -m pipeline.mysql_to_parquet --full-refresh  # start over

Each run loads only rows whose updated_at is at or after the saved watermark
(dlt keeps one watermark per table in the pipeline state). Rows are appended,
so Bronze keeps every version of a changed row; Week 3's Silver layer keeps
only the latest version.

--full-refresh drops the loaded tables and their saved watermarks, then loads
everything again. Use it once after switching from the old full-load version,
or whenever the Parquet files and the state get out of step. (Deleting only
~/.dlt/pipelines/<name> is not enough: dlt restores the state from the
_dlt_pipeline_state folder in data/bronze.)

Test results (2026-12-29, on the real data):
    1st run (--full-refresh)          customers 2,000  products 500
                                      orders 50,000  order_items 111,396
                                      refunds 2,050
    2nd run, nothing changed          0 in every table
    simulate_changes (50 + 20)        orders 70, order_items 37,
                                      0 in the other tables
    Bronze afterwards                 orders: 50,070 rows, 50,020 distinct ids

Think it through:
    1. Duplicates: after simulate_changes (50 updated + 20 new orders), Bronze
       has 50,070 order rows but only 50,020 distinct order ids. Which rows
       appear twice, and how will Silver keep only the latest version of each?
       Answer: Silver should keep one latest version per order_id. The rows
       that appear twice are the 50 updated orders (old PENDING row from the
       full load + new SHIPPED row); the 20 new orders appear once. Pattern:
       ROW_NUMBER() OVER (PARTITION BY id
                          ORDER BY updated_at DESC, _dlt_load_id DESC) = 1
       _dlt_load_id breaks ties when a row changed twice in the same second.

    2. Boundary: 2,000 orders share the same updated_at second, yet a rerun
       loads 0 rows. What would `>` lose, what would `>=` alone repeat, and
       what does dlt store to get 0?
       Answer: dlt normally uses an inclusive boundary (>=) and remembers
       which records it already processed at the last cursor value.
       `>` alone would skip forever a row that gets the watermark's second
       just after a load read that second. `>=` alone would reload all 2,000
       rows at that second on every run. dlt stores the primary keys of the
       rows loaded at the watermark value and skips them next time.

    3. Deletes: what does the next run load after a DELETE in MySQL? What does
       that mean for Bronze and Silver?
       Answer: The next run loads nothing: a deleted row has no updated_at
       left to select. Bronze: the old order remains in the Parquet files.
       Silver: the old order also remains unless you explicitly reconcile
       deletions, so revenue is overstated. Fixes: soft deletes (a deleted_at
       column, set by an UPDATE that moves updated_at), CDC from the binlog
       (Week 6), or a periodic comparison of ids between MySQL and Silver.

    4. merge vs append: does dlt really merge plain Parquet files, or append?
       Answer: dlt does not perform a true row-level merge. It falls back to
       append (tested: it logs "Falling back to `append`" and the same id
       ends up twice). A real merge needs table_format="delta" or "iceberg",
       or a database destination such as DuckDB or Postgres.
"""

import argparse
from pathlib import Path
from urllib.parse import quote_plus

import dlt
from dlt.destinations import filesystem
from dlt.sources.sql_database import sql_database

from app.config import settings

TABLES = [
    "customers",
    "orders",
    "products",
    "order_items",
    "refunds",
]

PIPELINE_NAME = "fintrack_mysql_to_parquet"
CURSOR_COLUMN = "updated_at"

# Anchored to the project folder, so data lands in fintrack/data/bronze no
# matter which folder the command is run from.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze"


def build_mysql_connection_string() -> str:
    password = quote_plus(settings.mysql_password)

    return (
        f"mysql+mysqlconnector://"
        f"{settings.mysql_user}:{password}"
        f"@{settings.mysql_host}:{settings.mysql_port}"
        f"/{settings.mysql_database}"
    )


def build_source():
    source = sql_database(
        credentials=build_mysql_connection_string(),
        table_names=TABLES,
    )

    # Every table gets its own watermark on updated_at. dlt filters with
    # updated_at >= last value and skips rows it already loaded at that exact
    # timestamp, then saves the new MAX(updated_at) after a successful load.
    for table in TABLES:
        source.resources[table].apply_hints(
            incremental=dlt.sources.incremental(CURSOR_COLUMN)
        )

    return source


def run_pipeline(full_refresh: bool = False) -> None:
    pipeline = dlt.pipeline(
        pipeline_name=PIPELINE_NAME,
        destination=filesystem(bucket_url=str(BRONZE_DIR)),
        dataset_name="fintrack",
    )

    load_info = pipeline.run(
        build_source(),
        write_disposition="append",
        loader_file_format="parquet",
        # drop_sources: delete these tables' data and saved watermarks first
        refresh="drop_sources" if full_refresh else None,
    )

    print(load_info)
    print_row_counts(pipeline)
    print_watermarks(pipeline)


def print_row_counts(pipeline: dlt.Pipeline) -> None:
    """Rows written per table in this run (dlt's own _dlt_* tables skipped)."""
    row_counts = pipeline.last_trace.last_normalize_info.row_counts

    print("\nRows loaded this run:")
    for table in TABLES:
        print(f"  {table:<12} {row_counts.get(table, 0):>8,}")


def print_watermarks(pipeline: dlt.Pipeline) -> None:
    """The saved updated_at watermark per table: where the next run starts."""
    print("\nSaved watermarks (next run starts here):")
    for source_state in pipeline.state.get("sources", {}).values():
        resources = source_state.get("resources", {})
        for table in TABLES:
            cursor = (
                resources.get(table, {}).get("incremental", {}).get(CURSOR_COLUMN, {})
            )
            print(f"  {table:<12} {cursor.get('last_value', '-')}")


def main() -> None:
    parser = argparse.ArgumentParser(description="MySQL -> Parquet, incremental.")
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="drop loaded tables and watermarks, then load everything again",
    )
    args = parser.parse_args()
    run_pipeline(full_refresh=args.full_refresh)


if __name__ == "__main__":
    main()
