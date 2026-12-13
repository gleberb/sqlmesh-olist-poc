import boto3
from botocore.exceptions import ClientError
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakehouse import settings  # noqa: E402

BUCKET_NAME = "olist-lakehouse"
DATABASES = ["olist_bronze", "olist_silver", "olist_gold", "olist_seeds"]

def setup_s3(s3_client) -> None:
    try:
        s3_client.head_bucket(Bucket=BUCKET_NAME)
        print(f"[S3] Bucket '{BUCKET_NAME}' already exists.")
    except ClientError:
        s3_client.create_bucket(Bucket=BUCKET_NAME)
        print(f"[S3] Created bucket '{BUCKET_NAME}'.")

def setup_glue_databases(glue_client) -> None:
    for db in DATABASES:
        try:
            glue_client.get_database(Name=db)
            print(f"[Glue] Database '{db}' already exists.")
        except ClientError:
            glue_client.create_database(
                DatabaseInput={
                    "Name": db,
                    "Description": f"Olist Lakehouse {db} catalog database",
                    "LocationUri": f"s3://{BUCKET_NAME}/{db}/",
                }
            )
            print(f"[Glue] Created database '{db}'.")

def setup_lake_formation(lf_client) -> None:
    account_id = "000000000000"
    admin_arn = f"arn:aws:iam::{account_id}:role/LakeFormationAdmin"
    analyst_role = f"arn:aws:iam::{account_id}:role/DataAnalystRole"
    engineer_role = f"arn:aws:iam::{account_id}:role/AnalyticsEngineerRole"
    lf_client.put_data_lake_settings(
        DataLakeSettings={
            "DataLakeAdmins": [{"DataLakePrincipalIdentifier": admin_arn}]
        }
    )
    # Full column access for AnalyticsEngineerRole
    lf_client.grant_permissions(
        Principal={"DataLakePrincipalIdentifier": engineer_role},
        Resource={
            "TableWithColumns": {
                "DatabaseName": "olist_gold",
                "Name": "dim_customers",
                "ColumnWildcard": {},
            }
        },
        Permissions=["SELECT"],
    )
    # Column-restricted access for DataAnalystRole (excludes customer_zip_code_prefix)
    lf_client.grant_permissions(
        Principal={"DataLakePrincipalIdentifier": analyst_role},
        Resource={
            "TableWithColumns": {
                "DatabaseName": "olist_gold",
                "Name": "dim_customers",
                "ColumnWildcard": {
                    "ExcludedColumnNames": ["customer_zip_code_prefix"]
                },
            }
        },
        Permissions=["SELECT"],
    )
    print("[Lake Formation] Granted column-level policies on 'olist_gold.dim_customers'.")

if __name__ == "__main__":
    s3 = boto3.client("s3", **settings.aws_kwargs())
    glue = boto3.client("glue", **settings.aws_kwargs())
    lf = boto3.client("lakeformation", **settings.aws_kwargs())
    setup_s3(s3)
    setup_glue_databases(glue)
    setup_lake_formation(lf)
