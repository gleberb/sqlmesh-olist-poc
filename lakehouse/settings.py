"""Connection settings read from the environment. No credentials live in the code.

Required: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY (any dummy value works for the local
floci emulator). Optional: AWS_ENDPOINT_URL, AWS_REGION. See .env.example.
"""
import os

REGION = os.getenv("AWS_REGION", "us-east-1")
DEFAULT_ENDPOINT_URL = "http://localhost:4566"


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable {name} (see .env.example).")
    return value


def endpoint_url() -> str:
    return os.getenv("AWS_ENDPOINT_URL", DEFAULT_ENDPOINT_URL)


def aws_kwargs(endpoint: str | None = None) -> dict[str, str]:
    """kwargs for boto3.client(...)."""
    return {
        "endpoint_url": endpoint or endpoint_url(),
        "region_name": REGION,
        "aws_access_key_id": require_env("AWS_ACCESS_KEY_ID"),
        "aws_secret_access_key": require_env("AWS_SECRET_ACCESS_KEY"),
    }


def delta_storage_options() -> dict[str, str]:
    return {
        "AWS_ACCESS_KEY_ID": require_env("AWS_ACCESS_KEY_ID"),
        "AWS_SECRET_ACCESS_KEY": require_env("AWS_SECRET_ACCESS_KEY"),
        "AWS_REGION": REGION,
        "AWS_ENDPOINT_URL": endpoint_url(),
        "AWS_ALLOW_HTTP": "true",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
    }


def duckdb_s3_secret_sql(endpoint: str | None = None) -> str:
    """CREATE SECRET statement for DuckDB; do not print the returned string."""
    host = (endpoint or endpoint_url()).replace("http://", "").replace("https://", "")
    return f"""
        CREATE OR REPLACE SECRET floci_s3 (
          TYPE s3,
          PROVIDER config,
          KEY_ID '{require_env("AWS_ACCESS_KEY_ID")}',
          SECRET '{require_env("AWS_SECRET_ACCESS_KEY")}',
          REGION '{REGION}',
          ENDPOINT '{host}',
          USE_SSL false,
          URL_STYLE 'path'
        );
    """
