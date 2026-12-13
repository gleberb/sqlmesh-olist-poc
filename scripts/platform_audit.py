import os
import boto3
import duckdb
import psycopg2
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakehouse import settings  # noqa: E402

FLOCI_ENDPOINT = os.getenv("AWS_ENDPOINT_URL", "http://localhost:30456")
PG_HOST = os.getenv("SQLMESH_STATE_HOST", "localhost")
PG_PORT = int(os.getenv("SQLMESH_STATE_PORT", "30432"))

def audit_postgres_state() -> None:
    print("=== 1. PostgreSQL State Backend Audit ===")
    conn = psycopg2.connect(
        host=PG_HOST,
        port=PG_PORT,
        user=settings.require_env("SQLMESH_STATE_USER"),
        password=settings.require_env("SQLMESH_STATE_PASSWORD"),
        dbname=settings.require_env("SQLMESH_STATE_DB"),
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name, finalized_ts IS NOT NULL AS is_finalized, expiration_ts
            FROM sqlmesh._environments
            ORDER BY name;
            """
        )
        print("Environments:")
        for name, is_fin, exp_ts in cur.fetchall():
            print(f"  - {name:<12} | finalized={is_fin} | expiration_ts={exp_ts}")
        cur.execute(
            """
            SELECT COUNT(*), MIN(ttl_ms), MAX(ttl_ms)
            FROM sqlmesh._snapshots;
            """
        )
        total_snaps, min_ttl, max_ttl = cur.fetchone()
        print(f"Snapshots: total={total_snaps}, min_ttl_ms={min_ttl}, max_ttl_ms={max_ttl}")
    conn.close()

def audit_glue_and_lake_formation() -> dict[str, str]:
    print("\n=== 2. AWS Glue & Lake Formation Governance Audit ===")
    glue = boto3.client("glue", **settings.aws_kwargs(FLOCI_ENDPOINT))
    lf = boto3.client("lakeformation", **settings.aws_kwargs(FLOCI_ENDPOINT))
    tables = glue.get_tables(DatabaseName="olist_gold")["TableList"]
    locations: dict[str, str] = {}
    for t in tables:
        loc = t["StorageDescriptor"]["Location"]
        locations[t["Name"]] = loc
        print(f"  - Glue Table: olist_gold.{t['Name']:<14} -> {loc}")
    all_cols = [
        c["Name"]
        for c in glue.get_table(DatabaseName="olist_gold", Name="dim_customers")["Table"][
            "StorageDescriptor"
        ]["Columns"]
    ]
    for role_name in ["AnalyticsEngineerRole", "DataAnalystRole"]:
        role_arn = f"arn:aws:iam::000000000000:role/{role_name}"
        perms = lf.list_permissions(
            Principal={"DataLakePrincipalIdentifier": role_arn},
            ResourceType="TABLE",
        ).get("PrincipalResourcePermissions", [])
        excluded: set[str] = set()
        for p in perms:
            twc = p.get("Resource", {}).get("TableWithColumns", {})
            if twc.get("DatabaseName") == "olist_gold" and twc.get("Name") == "dim_customers":
                excluded.update(twc.get("ColumnWildcard", {}).get("ExcludedColumnNames", []))
        visible = [c for c in all_cols if c not in excluded]
        print(
            f"  - {role_name:<22}: {len(visible)}/{len(all_cols)} cols visible "
            f"(zip_code_visible={'customer_zip_code_prefix' in visible})"
        )
    return locations

def audit_delta_row_counts(locations: dict[str, str]) -> None:
    print("\n=== 3. S3 Delta Lake Serving Audit ===")
    con = duckdb.connect()
    con.execute("INSTALL delta; INSTALL httpfs; LOAD delta; LOAD httpfs;")
    con.execute(settings.duckdb_s3_secret_sql(FLOCI_ENDPOINT))
    for table_name in ["dim_customers", "dim_products", "dim_sellers", "fact_sales"]:
        uri = locations[table_name]
        count = con.execute(f"SELECT COUNT(*) FROM delta_scan('{uri}')").fetchone()[0]
        print(f"  - {table_name:<15}: {count:>8,} rows")

if __name__ == "__main__":
    audit_postgres_state()
    locs = audit_glue_and_lake_formation()
    audit_delta_row_counts(locs)
