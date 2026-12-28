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


def build_mysql_connection_string() -> str:
    password = quote_plus(settings.mysql_password)

    return (
        f"mysql+mysqlconnector://"
        f"{settings.mysql_user}:{password}"
        f"@{settings.mysql_host}:{settings.mysql_port}"
        f"/{settings.mysql_database}"
    )


def run_pipeline() -> None:
    connection_string = build_mysql_connection_string()

    source = sql_database(
        credentials=connection_string,
        schema=settings.mysql_database,
        table_names=TABLES,
    )

    pipeline = dlt.pipeline(
        pipeline_name="fintrack_mysql_to_parquet",
        destination=filesystem(bucket_url="data/bronze"),
        dataset_name="fintrack",
    )

    load_info = pipeline.run(
        source,
        write_disposition="replace",
        loader_file_format="parquet",
    )

    print(load_info)
    print_row_counts(pipeline)


def print_row_counts(pipeline: dlt.Pipeline) -> None:
    """Rows written per table in this run (dlt's own _dlt_* tables skipped)."""
    row_counts = pipeline.last_trace.last_normalize_info.row_counts

    print("\nRows loaded this run:")
    for table in TABLES:
        print(f"  {table:<12} {row_counts.get(table, 0):>8,}")


if __name__ == "__main__":
    run_pipeline()
