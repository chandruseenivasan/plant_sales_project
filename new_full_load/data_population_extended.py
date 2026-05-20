import logging
import os
import warnings
import numpy as np
import pandas as pd
from sqlalchemy import text
from datetime import datetime

from config import SCHEMA_NAME

logger = logging.getLogger(__name__)

SCHEMA             = SCHEMA_NAME
BASE_DIR           = os.path.dirname(os.path.abspath(__file__))
ERROR_RECORDS_DIR  = os.path.join(BASE_DIR, "error_records")
PIPELINE_RUN_TIME  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
SOURCE_ERROR_FILE  = os.path.join(ERROR_RECORDS_DIR, "source_error_records.xlsx")
ERROR_SUMMARY      = {}  # Global dict to track all errors by table
INVOICE_TYPE_DESCRIPTIONS = {
    "TRF": "Transfer of goods from one location to another",
    "INV": "Normal sales bill to customer",
    "JOB": "Work done for another company/customer",
    "EXP": "Goods sold to another country",
    "SMP": "Free or test sample items",
}

# ── Numeric type tuple that covers both Python native and numpy scalars ───────
_NUMERIC = (int, float, np.integer, np.floating)

SOURCE_NUMERIC_COLUMNS = [
    "month",
    "year",
    "doc_no",
    "total_amount",
    "sales_quantity",
    "rate",
    "tool_cost",
    "packing",
    "excise_per",
    "sales_tax",
    "surcharge_sales_tax_amount",
    "addvat_amount",
    "ecess_per",
    "ecess_amount",
    "secess_per",
    "secess_amount",
    "addl_duty",
    "sales_value",
    "excise_tax",
    "acessible_amount",
    "sales_tax_amount",
]

SOURCE_DATE_COLUMNS = ["invoice_date"]
SOURCE_TIME_COLUMNS = ["invoice_time"]
SOURCE_TEXT_COLUMNS = ["cust_name"]
SOURCE_REQUIRED_COLUMNS = [
    "month",
    "year",
    "invoice_date",
    "invoice_time",
    "doc_no",
    "account_code",
    "invoice_type",
    "cust_name",
    "item_code",
    "sales_quantity",
    "rate",
    "cust_item_code",
    "cust_item_desc",
    "sales_value",
    "total_amount",
    "unit_code",
]


# ============================================================================
# ERROR FILE WRITER (with tracking)
# ============================================================================
def _write_errors(bad_df: pd.DataFrame, table: str, reason: str = "") -> None:
    if bad_df.empty:
        return

    bad_df = bad_df.copy()
    if "error_reason" not in bad_df.columns:
        bad_df["error_reason"] = reason
    if "error_table" not in bad_df.columns:
        bad_df["error_table"] = table
    if "pipeline_run_time" not in bad_df.columns:
        bad_df["pipeline_run_time"] = PIPELINE_RUN_TIME

    try:
        os.makedirs(ERROR_RECORDS_DIR, exist_ok=True)
        path         = os.path.join(ERROR_RECORDS_DIR, f"{table}_errors.csv")
        write_header = not os.path.exists(path)
        bad_df.to_csv(path, mode="a", index=False, header=write_header)
        
        # Track errors globally
        if table not in ERROR_SUMMARY:
            ERROR_SUMMARY[table] = {
                "error_count": 0,
                "error_file": path,
                "reasons": {}
            }
        
        error_count = len(bad_df)
        ERROR_SUMMARY[table]["error_count"] += error_count
        
        # Track error reasons
        for reason_text in bad_df.get("error_reason", []):
            if pd.notna(reason_text):
                reason_str = _summary_reason(str(reason_text))
                if reason_str not in ERROR_SUMMARY[table]["reasons"]:
                    ERROR_SUMMARY[table]["reasons"][reason_str] = 0
                ERROR_SUMMARY[table]["reasons"][reason_str] += 1
        
        logger.warning(f"[ERROR FILE] {len(bad_df)} bad rows written → {path}")
    except Exception as e:
        logger.error(f"[ERROR FILE WRITE FAILED] {table}: {e}")


def _add_error_reason(error_reasons: pd.Series, idx, reason: str) -> None:
    existing = error_reasons.loc[idx]
    error_reasons.loc[idx] = f"{existing} | {reason}" if existing else reason


def _summary_reason(reason_text: str) -> str:
    """Group same error types together while CSV keeps the full row-level detail."""
    reasons = []
    for part in str(reason_text).split(" | "):
        if "(value='" in part:
            part = part.split(" (value='", 1)[0]
        reasons.append(part)
    return " | ".join(reasons)


def _write_source_type_errors(bad_df: pd.DataFrame) -> None:
    if bad_df.empty:
        return

    try:
        os.makedirs(ERROR_RECORDS_DIR, exist_ok=True)
        path = SOURCE_ERROR_FILE
        if os.path.exists(path):
            existing_df = pd.read_excel(path)
            bad_df = pd.concat([existing_df, bad_df], ignore_index=True, sort=False)
        bad_df.to_excel(path, index=False)

        ERROR_SUMMARY["SOURCE_DATA_TYPE"] = {
            "error_count": len(bad_df) if not os.path.exists(path) else len(bad_df),
            "error_file": path,
            "reasons": {},
        }
        current_run_df = bad_df[bad_df["pipeline_run_time"] == PIPELINE_RUN_TIME]
        ERROR_SUMMARY["SOURCE_DATA_TYPE"]["error_count"] = len(current_run_df)
        for reason_text in current_run_df.get("error_reason", []):
            if pd.notna(reason_text):
                reason_str = _summary_reason(str(reason_text))
                ERROR_SUMMARY["SOURCE_DATA_TYPE"]["reasons"][reason_str] = (
                    ERROR_SUMMARY["SOURCE_DATA_TYPE"]["reasons"].get(reason_str, 0) + 1
                )

        logger.warning(
            f"[SOURCE TYPE ERROR FILE] {len(current_run_df)} full source rows appended -> {path}"
        )
    except Exception as e:
        logger.error(f"[SOURCE TYPE ERROR FILE WRITE FAILED]: {e}")


def _validate_source_data_types(df: pd.DataFrame):
    """
    Validate raw source rows before cleaning or table transformations.
    Bad rows are written with every original source column plus:
    error_reason, error_table, pipeline_run_time.
    """
    if df.empty:
        return df.copy(), pd.DataFrame()

    df = df.reset_index(drop=True)
    valid_mask = pd.Series(True, index=df.index)
    error_reasons = pd.Series("", index=df.index)

    duplicate_mask = df.duplicated(keep="first")
    if duplicate_mask.any():
        for idx in df.index[duplicate_mask]:
            reason = "Duplicate source record: full 34-column row already exists"
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE DUPLICATE ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~duplicate_mask

    for col in SOURCE_REQUIRED_COLUMNS:
        if col not in df.columns:
            continue

        values = df[col]
        blank_mask = values.astype("string").str.strip().eq("").fillna(False)
        bad_mask = values.isna() | blank_mask
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            reason = f"Missing required value in '{col}'"
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE REQUIRED ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~bad_mask

    for col in SOURCE_NUMERIC_COLUMNS:
        if col not in df.columns:
            continue

        values = df[col]
        bad_mask = (
            values.notna()
            & values.astype("string").str.strip().ne("").fillna(False)
            & pd.to_numeric(values, errors="coerce").isna()
        )
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            value = df.loc[idx, col]
            reason = (
                f"Wrong data type in '{col}': expected numeric, "
                f"got {type(value).__name__} (value='{value}')"
            )
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE DATA TYPE ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~bad_mask

    for col in SOURCE_TEXT_COLUMNS:
        if col not in df.columns:
            continue

        values = df[col]
        has_value = values.notna() & values.astype("string").str.strip().ne("").fillna(False)
        numeric_text_mask = pd.to_numeric(values, errors="coerce").notna()
        bad_mask = has_value & numeric_text_mask
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            value = df.loc[idx, col]
            reason = (
                f"Wrong data type in '{col}': expected customer name text, "
                f"got numeric value (value='{value}')"
            )
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE DATA TYPE ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~bad_mask

    for col in SOURCE_DATE_COLUMNS:
        if col not in df.columns:
            continue

        values = df[col]
        parsed_dates = pd.to_datetime(values, format="mixed", errors="coerce")
        bad_mask = (
            values.notna()
            & values.astype("string").str.strip().ne("").fillna(False)
            & parsed_dates.isna()
        )
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            value = df.loc[idx, col]
            reason = (
                f"Wrong data type in '{col}': expected date/datetime, "
                f"got {type(value).__name__} (value='{value}')"
            )
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE DATA TYPE ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~bad_mask

    for col in SOURCE_TIME_COLUMNS:
        if col not in df.columns:
            continue

        values = df[col]
        parsed_times = pd.to_datetime(
            "2000-01-01 " + values.astype(str).str.strip(),
            errors="coerce",
        )
        bad_mask = (
            values.notna()
            & values.astype("string").str.strip().ne("").fillna(False)
            & parsed_times.isna()
        )
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            value = df.loc[idx, col]
            reason = (
                f"Wrong data type in '{col}': expected time, "
                f"got {type(value).__name__} (value='{value}')"
            )
            _add_error_reason(error_reasons, idx, reason)
            logger.error(f"[SOURCE DATA TYPE ERROR] row={idx + 2} | {reason}")
        valid_mask &= ~bad_mask

    good_df = df[valid_mask].copy()
    bad_df = df[~valid_mask].copy()

    if not bad_df.empty:
        bad_df["error_reason"] = error_reasons.loc[bad_df.index]
        bad_df["error_table"] = "SOURCE_DATA_TYPE"
        bad_df["pipeline_run_time"] = PIPELINE_RUN_TIME
        _write_source_type_errors(bad_df)
        logger.warning(
            f"[SOURCE VALIDATION] {len(bad_df)} wrong-type source rows skipped | "
            f"{len(good_df)} rows continue to pipeline"
        )
    else:
        logger.info(f"[SOURCE VALIDATION] all {len(df)} rows passed data type checks")

    return good_df, bad_df


# ============================================================================
# ERROR SUMMARY REPORT
# ============================================================================
def print_error_summary():
    """Print comprehensive error summary report"""
    if not ERROR_SUMMARY:
        logger.info("\n[ERROR SUMMARY] No errors found - all data loaded successfully!")
        return
    
    logger.info("\n" + "=" * 80)
    logger.info("ERROR SUMMARY REPORT")
    logger.info("=" * 80)
    
    total_errors = 0
    for table, info in ERROR_SUMMARY.items():
        error_count = info["error_count"]
        total_errors += error_count
        
        logger.warning(f"\n[{table}]")
        logger.warning(f"  Total errors: {error_count}")
        logger.warning(f"  Error file: {info['error_file']}")
        
        if info.get("reasons"):
            logger.warning(f"  Error breakdown:")
            for reason, count in sorted(info["reasons"].items(), key=lambda x: x[1], reverse=True):
                logger.warning(f"    - {reason}: {count}")
    
    logger.info("\n" + "-" * 80)
    logger.info(f"TOTAL ERRORS ACROSS ALL TABLES: {total_errors}")
    logger.info(f"Error records stored in: {ERROR_RECORDS_DIR}/")
    logger.info("=" * 80)


# ============================================================================
# TABLE SCHEMA
# ============================================================================
TABLE_SCHEMA = {
    "TEST_INVOICE": {
        "not_null":    ["doc_no", "invoice_datetime", "account_id",
                        "invoice_type_id", "location_id", "total_amount"],
        "dtype_check": {
            "doc_no":           _NUMERIC,
            "invoice_datetime": "datetime",
            "total_amount":     _NUMERIC,
            "account_id":       _NUMERIC,
            "invoice_type_id":  _NUMERIC,
            "location_id":      _NUMERIC,
        },
    },
    "TEST_INVOICE_LINE": {
        "not_null":    ["doc_no", "item_id", "sales_quantity", "rate", "sales_value"],
        "dtype_check": {
            "doc_no":         _NUMERIC,
            "item_id":        _NUMERIC,
            "sales_quantity": _NUMERIC,
            "rate":           _NUMERIC,
            "sales_value":    _NUMERIC,
        },
    },
    "TEST_CUSTOMER": {
        "not_null":    ["cust_name"],
        "dtype_check": {"cust_name": str},
    },
    "TEST_ITEM": {
        "not_null":    ["item_code"],
        "dtype_check": {"item_code": str},
    },
    "TEST_CUSTOMER_ACCOUNT": {
        "not_null":    ["customer_id", "account_code"],
        "dtype_check": {"customer_id": _NUMERIC, "account_code": str},
    },
    "TEST_CUSTOMER_REFERENCE": {
        "not_null":    ["customer_id", "cust_ref"],
        "dtype_check": {"customer_id": _NUMERIC},
    },
    "TEST_LOCATION": {
        "not_null":    ["unit_code"],
        "dtype_check": {"unit_code": str},
    },
    "TEST_INVOICE_TYPE": {
        "not_null":    ["invoice_type"],
        "dtype_check": {"invoice_type": str},
    },
    "TEST_CUSTOMER_ITEM_DESC": {
        "not_null":    ["cust_item_desc"],
        "dtype_check": {"cust_item_desc": str},
    },
    "TEST_CUSTOMER_ITEM_CODE": {
        "not_null":    ["customer_id", "item_id", "cust_item_code"],
        "dtype_check": {
            "customer_id":    _NUMERIC,
            "item_id":        _NUMERIC,
            "cust_item_code": str,
        },
    },
    "TEST_CUSTOMER_ITEM_MAP": {
        "not_null":    ["cust_item_id", "cust_item_desc_id"],
        "dtype_check": {
            "cust_item_id":      _NUMERIC,
            "cust_item_desc_id": _NUMERIC,
        },
    },
}


# ============================================================================
# VALIDATE + SPLIT
# ============================================================================
def _validate(df: pd.DataFrame, table: str):
    """
    Check every row against TABLE_SCHEMA.
    Returns (good_df, bad_df).
    bad_df carries extra columns: error_reason, error_table.
    """
    schema = TABLE_SCHEMA.get(table)
    if schema is None:
        return df.copy(), pd.DataFrame(
            columns=list(df.columns) + ["error_reason", "error_table"]
        )

    df            = df.reset_index(drop=True)
    valid_mask    = pd.Series(True, index=df.index)
    error_reasons = pd.Series("",   index=df.index)
    id_col        = df.columns[0] if len(df.columns) > 0 else "row"

    # ── 1. NULL checks ────────────────────────────────────────────────────────
    for col in schema.get("not_null", []):
        if col not in df.columns:
            continue

        null_mask = df[col].isna()
        if not null_mask.any():
            continue

        reason = f"NULL in NOT NULL column '{col}'"
        for idx in df.index[null_mask]:
            existing = error_reasons.loc[idx]
            error_reasons.loc[idx] = f"{existing} | {reason}" if existing else reason
            logger.error(
                f"[DATA ERROR] {table} | {id_col}={df.loc[idx, id_col]} | "
                f"column '{col}' is NULL — row will be skipped"
            )
        valid_mask &= ~null_mask

    # ── 2. Dtype checks ───────────────────────────────────────────────────────
    for col, expected in schema.get("dtype_check", {}).items():
        if col not in df.columns:
            continue

        if expected == "datetime":
            type_bad = df[col].apply(
                lambda v: not isinstance(v, pd.Timestamp) and not hasattr(v, "year")
                if pd.notna(v) else False
            )
        else:
            type_bad = df[col].apply(
                lambda v: not isinstance(v, expected) if pd.notna(v) else False
            )

        bad_mask = type_bad & valid_mask
        if not bad_mask.any():
            continue

        for idx in df.index[bad_mask]:
            val     = df.loc[idx, col]
            actual  = type(val).__name__
            exp_str = (
                "/".join(t.__name__ for t in expected)
                if isinstance(expected, tuple) else
                expected if isinstance(expected, str) else
                expected.__name__
            )
            reason   = (
                f"Type mismatch '{col}': expected {exp_str}, "
                f"got {actual} (value='{val}')"
            )
            existing = error_reasons.loc[idx]
            error_reasons.loc[idx] = f"{existing} | {reason}" if existing else reason
            logger.error(
                f"[DATA ERROR] {table} | {id_col}={df.loc[idx, id_col]} | "
                f"{reason} — row skipped"
            )
        valid_mask &= ~bad_mask

    good_df = df[valid_mask].copy()
    bad_df  = df[~valid_mask].copy()

    if not bad_df.empty:
        bad_df["error_reason"] = error_reasons.loc[bad_df.index]
        bad_df["error_table"]  = table
        logger.warning(
            f"[VALIDATION] {table}: {len(bad_df)} bad rows → error file | "
            f"{len(good_df)} good rows → insert"
        )
        _write_errors(bad_df, table)
    else:
        logger.info(f"[VALIDATION] {table}: all {len(df)} rows passed")

    return good_df, bad_df


# ============================================================================
# GLOBAL CLEANING
# ============================================================================
def _decode_excel_encoded_chars(s: str) -> str:
    """Decode Excel's _XHHHH_ encoded characters and remove control characters."""
    import re
    def replace_match(match):
        hex_code = match.group(1)
        try:
            char = chr(int(hex_code, 16))
            return char
        except ValueError:
            return match.group(0)
    decoded = re.sub(r'_x([0-9a-f]{4})_', replace_match, s, flags=re.IGNORECASE)
    # Remove control characters (0x00-0x1F and 0x7F-0x9F)
    cleaned = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', decoded)
    return cleaned


def clean_all_string_columns(df: pd.DataFrame) -> pd.DataFrame:
    df_clean = df.copy()

    _skip_upper = {"invoice_time"}

    for col in df_clean.select_dtypes(include=["object", "str"]).columns:
        mask    = df_clean[col].notna()
        cleaned = df_clean.loc[mask, col].astype(str)
        # First, decode Excel encoded characters
        cleaned = cleaned.apply(_decode_excel_encoded_chars)
        # Then apply other cleaning
        cleaned = (
            cleaned
            .str.replace(r"[.\s]+$", "", regex=True)   # strip trailing dots/spaces
            .str.replace(r"\s+",     " ", regex=True)   # collapse inner whitespace
        )
        if col not in _skip_upper:
            cleaned = cleaned.str.upper()
        df_clean.loc[mask, col] = cleaned

    for col in ["cust_ref", "LRNO", "lrno"]:
        if col in df_clean.columns:
            df_clean[col] = df_clean[col].replace("", np.nan)

    if "invoice_date" in df_clean.columns:
        df_clean["invoice_date"] = pd.to_datetime(
            df_clean["invoice_date"], format="mixed", errors="coerce"
        )

    if {"invoice_date", "invoice_time"}.issubset(df_clean.columns):
        date_part = df_clean["invoice_date"].dt.strftime("%Y-%m-%d")
        df_clean["invoice_datetime"] = pd.to_datetime(
            date_part + " " + df_clean["invoice_time"].astype(str).str.strip(),
            errors="coerce",
        )
    elif "invoice_date" in df_clean.columns:
        df_clean["invoice_datetime"] = df_clean["invoice_date"]

    return df_clean


def _coerce_source_numeric_columns(df: pd.DataFrame) -> pd.DataFrame:
    df_coerced = df.copy()
    for col in SOURCE_NUMERIC_COLUMNS:
        if col in df_coerced.columns:
            df_coerced[col] = pd.to_numeric(df_coerced[col], errors="coerce")
    return df_coerced


# ============================================================================
# NORMALIZE
# ============================================================================
def _normalize(df: pd.DataFrame, cols: list) -> pd.DataFrame:
    for col in cols:
        mask = df[col].notna()
        df.loc[mask, col] = (
            df.loc[mask, col]
            .astype(str)
            .str.replace(r"[.\s]+$", "", regex=True)
            .str.replace(r"\s+", " ", regex=True)
            .str.upper()
        )
    return df


# ============================================================================
# DATA PROCESSOR
# ============================================================================
class DataProcessor:
    @staticmethod
    def load_source_data(file_path: str) -> pd.DataFrame:
        logger.info(f"Loading Excel: {file_path}")
        df = pd.read_excel(file_path)
        df.columns = [c.lower().strip() for c in df.columns]
        df, bad_type_df = _validate_source_data_types(df)
        if not bad_type_df.empty:
            logger.warning(
                f"Source data type validation removed {len(bad_type_df)} bad rows "
                "before cleaning/population"
            )
        df = clean_all_string_columns(df)
        df = _coerce_source_numeric_columns(df)
        if "lrno" in df.columns:
            df["lrno"] = df["lrno"].replace(0, np.nan)
            df["lrno"] = df["lrno"].astype(object).where(df["lrno"].notna(), None)
        logger.info(f"Loaded {len(df)} rows | shape={df.shape}")
        logger.info(f"Total nulls : {int(df.isna().sum().sum())}")
        logger.info(f"Duplicates  : {int(df.duplicated().sum())}")
        return df


# ============================================================================
# READ MASTER
# ============================================================================
def _read_master(query: str, engine) -> pd.DataFrame:
    q  = query.replace("FROM ", f"FROM {SCHEMA}.")
    df = pd.read_sql(q, engine)
    df.columns = [c.lower() for c in df.columns]
    for col in df.select_dtypes(include=["object", "str"]).columns:
        mask = df[col].notna()
        df.loc[mask, col] = (
            df.loc[mask, col]
            .astype(str)
            .str.replace(r"[.\s]+$", "", regex=True)
            .str.replace(r"\s+", " ", regex=True)
            .str.upper()
        )
    return df


# ============================================================================
# NUMPY → PYTHON  (used when building SQL WHERE clauses)
# ============================================================================
def _to_python(val):
    return val.item() if hasattr(val, "item") else val


# ============================================================================
# TRUNCATE TABLE
# ============================================================================
def _truncate(table: str, engine) -> None:
    """
    Delete all rows from the target table before a full load.
    Uses DELETE (not TRUNCATE) so FK-constrained child tables do not block;
    swap to TRUNCATE CASCADE if your DB dialect supports it and FK checks are
    managed at the orchestration layer.
    """
    full_table = f"{SCHEMA}.{table}"
    try:
        with engine.begin() as conn:
            conn.execute(text(f"DELETE FROM {full_table}"))
        logger.info(f"[TRUNCATE] {full_table} — all existing rows deleted")
    except Exception as e:
        logger.error(f"[TRUNCATE FAILED] {full_table}: {e}")
        raise


# ============================================================================
# SAFE INSERT  (validate → insert good rows, error-file bad rows)
# ============================================================================
def _safe_insert(df: pd.DataFrame, table: str, engine) -> int:
    if df.empty:
        logger.info(f"[SKIP] {table} — nothing to insert")
        return 0

    good_df, _ = _validate(df, table)

    if good_df.empty:
        logger.error(f"[SKIP] {table} — all rows failed validation, nothing inserted")
        return 0

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            good_df.to_sql(table, engine, schema=SCHEMA, if_exists="append", index=False)
        logger.info(f"[OK]   {table}: {len(good_df)} rows inserted")
        return len(good_df)
    except Exception as e:
        logger.error(f"[DB ERROR] {table}: insert failed — {e}")
        good_df["error_reason"] = f"DB insert failed: {e}"
        good_df["error_table"]  = table
        _write_errors(good_df, table)
        return 0


# ============================================================================
# FULL LOAD  (truncate → deduplicate → validate → insert)
# ============================================================================
def _full_load(df: pd.DataFrame, table: str, engine) -> int:
    """
    Full-load a single table:
      1. Deduplicate the source dataframe.
      2. Truncate (DELETE all) the target table.
      3. Validate rows — bad rows → error CSV, good rows → DB.

    Returns the number of rows successfully inserted.
    """
    if df.empty:
        logger.info(f"[SKIP] {table} — source is empty")
        return 0

    before  = len(df)
    df      = df.drop_duplicates().reset_index(drop=True)
    dropped = before - len(df)
    if dropped:
        logger.info(f"[DEDUP] {table}: {dropped} duplicate rows removed from source")

    _truncate(table, engine)
    inserted = _safe_insert(df, table, engine)
    logger.info(f"[FULL LOAD DONE] {table} — {inserted} rows loaded")
    return inserted


# ============================================================================
# MASTER TABLES
# ============================================================================
class ItemDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        return _full_load(
            df[["item_code"]].dropna().drop_duplicates().reset_index(drop=True),
            "TEST_ITEM", engine,
        )


class InvoiceTypeDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        d = df[["invoice_type"]].dropna().drop_duplicates().reset_index(drop=True)
        d["description"] = d["invoice_type"].map(INVOICE_TYPE_DESCRIPTIONS)
        return _full_load(
            d,
            "TEST_INVOICE_TYPE", engine,
        )


class LocationDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        d = (df[["unit_code", "ip_address"]]
             .dropna(subset=["unit_code"])
             .drop_duplicates()
             .copy())
        d["location_name"] = "china"
        d = d[["unit_code", "location_name", "ip_address"]]
        d = d.drop_duplicates(subset=["unit_code"], keep="first")
        return _full_load(d.reset_index(drop=True), "TEST_LOCATION", engine)


class CustomerItemDescDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        d = df[["cust_item_desc"]].dropna().drop_duplicates().reset_index(drop=True)
        return _full_load(d, "TEST_CUSTOMER_ITEM_DESC", engine)


# ============================================================================
# CUSTOMER HIERARCHY
# ============================================================================
class CustomerDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        return _full_load(
            df[["cust_name"]].dropna().drop_duplicates().reset_index(drop=True),
            "TEST_CUSTOMER", engine,
        )


class AccountDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        """
        Populate TEST_CUSTOMER_ACCOUNT from source data.
        Extracts unique (customer_id, account_code) pairs.
        """
        if "account_code" not in df.columns:
            logger.warning(
                "[SKIP] TEST_CUSTOMER_ACCOUNT — 'account_code' column not found in source data"
            )
            return 0
        
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        
        d = (df[["cust_name", "account_code"]]
             .dropna(subset=["cust_name", "account_code"])
             .merge(cust, on="cust_name", how="inner")
             [["customer_id", "account_code"]]
             .drop_duplicates())
        
        if d.empty:
            logger.warning(
                "[NO-OP] TEST_CUSTOMER_ACCOUNT — no valid customer/account combinations "
                "found after merge"
            )
            return 0
        
        logger.info(
            f"[ACCOUNT POPULATOR] Found {len(d)} unique customer/account combinations"
        )
        return _full_load(d.reset_index(drop=True), "TEST_CUSTOMER_ACCOUNT", engine)


class CustomerReferenceDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        d = (df[["cust_name", "cust_ref"]]
             .dropna()
             .merge(cust, on="cust_name")[["customer_id", "cust_ref"]]
             .drop_duplicates())
        return _full_load(d.reset_index(drop=True), "TEST_CUSTOMER_REFERENCE", engine)


# ============================================================================
# ITEM MAPPING
# ============================================================================
class CustomerItemCodeDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        c = (df[["cust_name", "item_code", "cust_item_code"]]
             .dropna()
             .merge(cust, on="cust_name")
             .merge(item, on="item_code")
             [["customer_id", "item_id", "cust_item_code"]]
             .drop_duplicates())
        return _full_load(c.reset_index(drop=True), "TEST_CUSTOMER_ITEM_CODE", engine)


class CustomerItemMapDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cic  = _read_master(
            "SELECT cust_item_id, customer_id, item_id, cust_item_code "
            "FROM TEST_CUSTOMER_ITEM_CODE", engine)
        desc = _read_master(
            "SELECT cust_item_desc_id, cust_item_desc FROM TEST_CUSTOMER_ITEM_DESC", engine)
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        m = (df[["cust_name", "item_code", "cust_item_code", "cust_item_desc"]]
             .dropna()
             .merge(cust, on="cust_name")
             .merge(item, on="item_code")
             .merge(cic,  on=["customer_id", "item_id", "cust_item_code"])
             .merge(desc, on="cust_item_desc")
             [["cust_item_id", "cust_item_desc_id"]]
             .drop_duplicates())
        return _full_load(m.reset_index(drop=True), "TEST_CUSTOMER_ITEM_MAP", engine)


# ============================================================================
# INVOICE
# ============================================================================
class InvoiceDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cust     = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        acct     = _read_master(
            "SELECT account_id, customer_id, account_code FROM TEST_CUSTOMER_ACCOUNT", engine)
        inv_type = _read_master(
            "SELECT invoice_type_id, invoice_type FROM TEST_INVOICE_TYPE", engine)
        loc      = _read_master("SELECT location_id, unit_code FROM TEST_LOCATION", engine)
        cref     = _read_master(
            "SELECT cust_ref_id, customer_id, cust_ref FROM TEST_CUSTOMER_REFERENCE", engine)

        inv = (df
               .merge(cust,     on="cust_name")
               .merge(acct,     on=["customer_id", "account_code"])
               .merge(inv_type, on="invoice_type")
               .merge(loc,      on="unit_code")
               .merge(cref,     on=["customer_id", "cust_ref"], how="left"))

        inv = inv[[
            "doc_no", "invoice_datetime", "account_id",
            "invoice_type_id", "location_id", "cust_ref_id",
            "lrno", "total_amount",
        ]].copy()
        inv.rename(columns={"lrno": "lorry_no"}, inplace=True)
        inv.drop_duplicates(subset=["doc_no"], inplace=True)

        return _full_load(inv.reset_index(drop=True), "TEST_INVOICE", engine)


# ============================================================================
# INVOICE LINE
# ============================================================================
class InvoiceLineDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        item = _normalize(item, ["item_code"])
        df   = _normalize(df.copy(), ["item_code"])

        line = df.merge(item, on="item_code")[[
            "doc_no", "item_id", "sales_quantity", "rate",
            "cust_mtrl", "tool_cost", "packing",
            "excise_per", "sales_tax", "surcharge_sales_tax_amount",
            "addvat_amount", "ecess_per", "secess_per", "addl_duty",
            "sales_value", "excise_tax", "acessible_amount", "sales_tax_amount",
        ]].copy()

        line.rename(columns={
            "sales_tax":                  "sales_tax_per",
            "surcharge_sales_tax_amount": "surcharge_sales_tax_per",
            "addvat_amount":              "addvat_per",
            "addl_duty":                  "addl_duty_per",
            "acessible_amount":           "accessible_amount",
        }, inplace=True)

        # ── FK check: only insert lines whose parent invoice was loaded ────────
        valid_invoices = _read_master("SELECT DISTINCT doc_no FROM TEST_INVOICE", engine)
        valid_doc_nos  = set(valid_invoices["doc_no"].astype(str).tolist())

        fk_ok        = line["doc_no"].astype(str).isin(valid_doc_nos)
        orphan_lines = line[~fk_ok].copy()

        if not orphan_lines.empty:
            orphan_lines["error_reason"] = (
                "FK violation: doc_no not found in TEST_INVOICE "
                "(parent invoice skipped — likely NULL invoice_datetime)"
            )
            orphan_lines["error_table"] = "TEST_INVOICE_LINE"
            _write_errors(orphan_lines, "TEST_INVOICE_LINE")
            logger.warning(
                f"[FK ERROR] TEST_INVOICE_LINE: {len(orphan_lines)} orphan lines "
                f"skipped → written to error file"
            )

        valid_lines = line[fk_ok].copy()
        if valid_lines.empty:
            logger.error("[SKIP] TEST_INVOICE_LINE — no valid lines after FK check")
            return 0

        return _full_load(valid_lines.reset_index(drop=True), "TEST_INVOICE_LINE", engine)
