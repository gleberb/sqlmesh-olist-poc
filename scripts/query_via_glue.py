import boto3
import duckdb
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakehouse import settings  # noqa: E402

def get_allowed_columns(lf_client, glue_client, database: str, table: str, role_arn: str) -> list[str]:
    table_meta = glue_client.get_table(DatabaseName=database, Name=table)["Table"]
    all_cols = [c["Name"] for c in table_meta["StorageDescriptor"]["Columns"]]
    perms = lf_client.list_permissions(
        Principal={"DataLakePrincipalIdentifier": role_arn},
        ResourceType="TABLE",
    ).get("PrincipalResourcePermissions", [])
    excluded: set[str] = set()
    for p in perms:
        twc = p.get("Resource", {}).get("TableWithColumns", {})
        if twc.get("DatabaseName") == database and twc.get("Name") == table:
            excluded.update(twc.get("ColumnWildcard", {}).get("ExcludedColumnNames", []))
    return [c for c in all_cols if c not in excluded]

def main() -> None:
    glue = boto3.client("glue", **settings.aws_kwargs())
    lf = boto3.client("lakeformation", **settings.aws_kwargs())
    # 1. Discover Gold tables from AWS Glue Data Catalog
    tables = glue.get_tables(DatabaseName="olist_gold")["TableList"]
    print("=== AWS Glue Catalog: olist_gold ===")
    locations = {}
    for t in tables:
        loc = t["StorageDescriptor"]["Location"]
        locations[t["Name"]] = loc
        print(f"  - {t['Name']:<16} -> {loc} (format={t['Parameters'].get('table_type')})")
    # 2. Verify Lake Formation Column-Level Access Control
    analyst_arn = "arn:aws:iam::000000000000:role/DataAnalystRole"
    engineer_arn = "arn:aws:iam::000000000000:role/AnalyticsEngineerRole"
    analyst_cols = get_allowed_columns(lf, glue, "olist_gold", "dim_customers", analyst_arn)
    engineer_cols = get_allowed_columns(lf, glue, "olist_gold", "dim_customers", engineer_arn)
    print("\n=== Lake Formation Column Governance (dim_customers) ===")
    print(f"  AnalyticsEngineerRole sees customer_zip_code_prefix: {'customer_zip_code_prefix' in engineer_cols}")
    print(f"  DataAnalystRole sees customer_zip_code_prefix:       {'customer_zip_code_prefix' in analyst_cols}")
    # 3. Query S3 Delta Lake tables directly from an independent DuckDB serving database
    con = duckdb.connect("./olist_serving.duckdb")
    con.execute("INSTALL delta; INSTALL httpfs; LOAD delta; LOAD httpfs;")
    con.execute(settings.duckdb_s3_secret_sql())
    print("\n=== Serving Query via S3 Delta Scan (Top 5 Regions) ===")
    result = con.execute(
        f"""
        SELECT
          c.customer_region,
          COUNT(DISTINCT f.order_id) AS total_orders,
          ROUND(SUM(f.total_item_amount), 2) AS total_revenue
        FROM delta_scan('{locations["fact_sales"]}') AS f
        JOIN delta_scan('{locations["dim_customers"]}') AS c
          ON f.customer_sk = c.customer_sk
        GROUP BY c.customer_region
        ORDER BY total_revenue DESC
        """
    ).fetchdf()
    print(result.to_string(index=False))

if __name__ == "__main__":
    main()
