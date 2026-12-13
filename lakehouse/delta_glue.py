import boto3
import pandas as pd
import pyarrow as pa
from botocore.exceptions import ClientError
from deltalake import write_deltalake

from lakehouse import settings

BUCKET_NAME = "olist-lakehouse"
ARROW_TO_GLUE_TYPES = {
    "int8": "tinyint",
    "int16": "smallint",
    "int32": "int",
    "int64": "bigint",
    "float": "float",
    "double": "double",
    "bool": "boolean",
    "string": "string",
    "large_string": "string",
    "date32[day]": "date",
}

def _map_arrow_type(arrow_type: pa.DataType) -> str:
    type_str = str(arrow_type)
    if type_str.startswith("timestamp"):
        return "timestamp"
    if type_str.startswith("decimal"):
        return type_str
    return ARROW_TO_GLUE_TYPES.get(type_str, "string")

def _glue_client():
    return boto3.client("glue", **settings.aws_kwargs())


def ensure_glue_database(database: str) -> None:
    glue = _glue_client()
    try:
        glue.get_database(Name=database)
    except ClientError:
        glue.create_database(
            DatabaseInput={
                "Name": database,
                "LocationUri": f"s3://{BUCKET_NAME}/{database}/",
            }
        )


def write_delta_and_register_glue(
    df: pd.DataFrame,
    database: str,
    table_name: str,
    mode: str = "overwrite",
) -> str:
    s3_uri = f"s3://{BUCKET_NAME}/{database}/{table_name}"
    arrow_table = pa.Table.from_pandas(df, preserve_index=False)
    write_deltalake(
        s3_uri,
        arrow_table,
        mode=mode,
        schema_mode="overwrite",
        storage_options=settings.delta_storage_options(),
    )
    glue_columns = [
        {"Name": field.name, "Type": _map_arrow_type(field.type)}
        for field in arrow_table.schema
    ]
    glue = _glue_client()
    table_input = {
        "Name": table_name,
        "TableType": "EXTERNAL_TABLE",
        "Parameters": {
            "table_type": "DELTA",
            "classification": "delta",
        },
        "StorageDescriptor": {
            "Columns": glue_columns,
            "Location": s3_uri,
            "InputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
            "OutputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat",
            "SerdeInfo": {
                "SerializationLibrary": "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe",
                "Parameters": {"serialization.format": "1"},
            },
        },
    }
    try:
        glue.get_table(DatabaseName=database, Name=table_name)
        glue.update_table(DatabaseName=database, TableInput=table_input)
    except ClientError:
        glue.create_table(DatabaseName=database, TableInput=table_input)
    return s3_uri
