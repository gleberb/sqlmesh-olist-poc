"""Publish the gold tables of a SQLMesh environment to the lakehouse (Delta + Glue).

Runs AFTER `sqlmesh plan/run`, so only data that passed the model audits is published.
Each environment gets its own Glue database / S3 prefix, so PR/dev environments never
overwrite prod:  prod -> olist_gold   |   <env> -> olist_gold__<env>

Usage: python scripts/publish_gold.py [--env prod] [--gateway NAME]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmesh import Context  # noqa: E402

from lakehouse.delta_glue import ensure_glue_database, write_delta_and_register_glue  # noqa: E402

GOLD_SCHEMA = "olist_gold"
GOLD_TABLES = ["dim_customers", "dim_products", "dim_sellers", "fact_sales"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env", default="prod")
    parser.add_argument("--gateway", default=None)
    args = parser.parse_args()

    ctx = Context(paths=str(Path(__file__).resolve().parent.parent), gateway=args.gateway)
    if ctx.state_reader.get_environment(args.env) is None:
        print(f"[publish] environment '{args.env}' does not exist; run `sqlmesh plan {args.env}` first.")
        return 1

    # Virtual layer: prod views live in `olist_gold`, other envs in `olist_gold__<env>`.
    source_schema = GOLD_SCHEMA if args.env == "prod" else f"{GOLD_SCHEMA}__{args.env}"
    target_database = source_schema
    if args.env != "prod":
        ensure_glue_database(target_database)

    failed = False
    for table in GOLD_TABLES:
        df = ctx.fetchdf(f"SELECT * FROM {source_schema}.{table}")
        if df.empty:
            print(f"[publish] {source_schema}.{table}: 0 rows, skipped (previous lake version kept)")
            failed = True
            continue
        uri = write_delta_and_register_glue(df, database=target_database, table_name=table)
        print(f"[publish] {source_schema}.{table}: {len(df)} rows -> {uri}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
