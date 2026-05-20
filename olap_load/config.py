"""
Configuration for the OLAP stored procedure pipeline.

Runtime settings are loaded from environment variables so credentials are not
stored in source control.
"""

import os


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if value is None or not value.strip():
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value.strip()


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def get_db_config() -> dict:
    return {
        "hostname": _required_env("OLAP_DB_HOST"),
        "username": _required_env("OLAP_DB_USER"),
        "password": _required_env("OLAP_DB_PASSWORD"),
        "port": _env_int("OLAP_DB_PORT", 1521),
        "service_name": _required_env("OLAP_DB_SERVICE_NAME"),
    }


def get_schema_name(db_config: dict) -> str:
    return os.getenv("OLAP_DB_SCHEMA", db_config["username"]).strip().upper()

# ============================================================================
# OLAP LOAD PIPELINE
# ============================================================================
OLAP_LOAD_PROCEDURES = [
    {
        "name": "LOAD_DIM_DATETIME",
        "target_table": "DIM_DATETIME",
    },
    {
        "name": "LOAD_DIM_CUSTOMER",
        "target_table": "DIM_CUSTOMER",
    },
    {
        "name": "LOAD_DIM_ACCOUNT",
        "target_table": "DIM_ACCOUNT",
    },
    {
        "name": "LOAD_DIM_ITEM",
        "target_table": "DIM_ITEM",
    },
    {
        "name": "LOAD_DIM_PLANT",
        "target_table": "DIM_PLANT",
    },
    {
        "name": "LOAD_DIM_INVOICE_TYPE",
        "target_table": "DIM_INVOICE_TYPE",
    },
    {
        "name": "LOAD_FACT_INVOICE_LINE",
        "target_table": "FACT_INVOICE_LINE",
    },
]
