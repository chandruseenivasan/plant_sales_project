import logging
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import numpy as np
import pandas as pd
from sqlalchemy import text
from config import SCHEMA_NAME

logger = logging.getLogger(__name__)

SCHEMA = SCHEMA_NAME
DB_SCHEMA = SCHEMA.upper()

# Path where error record CSV files will be written
ERROR_RECORDS_DIR = "error_records"
SOURCE_ERROR_FILE = os.path.join(ERROR_RECORDS_DIR, "source_error_records.xlsx")

SOURCE_REQUIRED_COLUMNS = [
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

SOURCE_NUMERIC_COLUMNS = [
    "month",
    "year",
    "doc_no",
    "sales_quantity",
    "rate",
    "tool_cost",
    "packing",
    "sales_value",
    "total_amount",
    "excise_per",
    "excise_tax",
    "sales_tax",
    "sales_tax_amount",
    "surcharge_sales_tax_amount",
    "addvat_amount",
    "ecess_per",
    "ecess_amount",
    "secess_per",
    "secess_amount",
    "addl_duty",
    "acessible_amount",
    "lrno",
]

PIPELINE_NUMERIC_COLUMNS = [
    col.lower() for col in SOURCE_NUMERIC_COLUMNS
] + [
    "account_id",
    "customer_id",
    "item_id",
    "invoice_type_id",
    "location_id",
    "cust_ref_id",
    "cust_item_id",
    "cust_item_desc_id",
    "invoice_line_id",
    "lorry_no",
    "accessible_amount",
    "sales_tax_per",
    "surcharge_sales_tax_per",
    "addvat_per",
    "addl_duty_per",
]

ORACLE_TWO_DECIMAL_SCALE = Decimal("0.01")


def _string_like_columns(df: pd.DataFrame) -> list[str]:
    return [
        col for col in df.columns
        if pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col])
    ]


def _format_time_value(value) -> str:
    if pd.isna(value):
        return ""
    if hasattr(value, "hour") and hasattr(value, "minute"):
        second = getattr(value, "second", 0)
        return f"{int(value.hour):02d}:{int(value.minute):02d}:{int(second):02d}"

    text = str(value).strip()
    if not text:
        return ""
    if " " in text:
        text = text.split()[-1]
    if "." in text:
        text = text.split(".", 1)[0]

    normalized = text.upper().replace(" ", "")
    for fmt in ("%I:%M:%S%p", "%I:%M%p", "%H:%M:%S", "%H:%M"):
        try:
            parsed = datetime.strptime(normalized, fmt)
            return parsed.strftime("%H:%M:%S")
        except ValueError:
            pass

    parts = text.split(":")
    if len(parts) >= 2:
        hour = int(float(parts[0]))
        minute = int(float(parts[1]))
        second = int(float(parts[2])) if len(parts) >= 3 and parts[2] else 0
        return f"{hour:02d}:{minute:02d}:{second:02d}"
    return text


# ============================================================================
# ERROR FILE WRITER
# ============================================================================
def _write_errors(bad_df: pd.DataFrame, table: str):
    """Write bad rows to error_records/<TABLE>_errors.csv with error_reason column."""
    if bad_df.empty:
        return
    os.makedirs(ERROR_RECORDS_DIR, exist_ok=True)
    path = os.path.join(ERROR_RECORDS_DIR, f"{table}_errors.csv")
    write_header = not os.path.exists(path)
    bad_df.to_csv(path, mode="a", index=False, header=write_header)
    logger.warning(f"[ERROR FILE] {len(bad_df)} bad rows written -> {path}")


# ============================================================================
# TABLE SCHEMA - defines NOT NULL and expected dtype per table
# ============================================================================
def _is_blank(value) -> bool:
    if pd.isna(value):
        return True
    return isinstance(value, str) and value.strip() == ""


def _is_numeric_like(value) -> bool:
    if _is_blank(value):
        return True
    return pd.notna(pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0])


def _is_valid_time_like(value) -> bool:
    if _is_blank(value):
        return False
    if isinstance(value, pd.Timestamp):
        return True
    if hasattr(value, "hour") and hasattr(value, "minute"):
        return True
    parsed = pd.to_datetime(pd.Series([str(value).strip()]), errors="coerce").iloc[0]
    return pd.notna(parsed)


def _is_numeric_customer_name(value) -> bool:
    if _is_blank(value):
        return False
    return pd.notna(pd.to_numeric(pd.Series([str(value).strip()]), errors="coerce").iloc[0])


def _write_source_errors(error_df: pd.DataFrame):
    if error_df.empty:
        return
    os.makedirs(ERROR_RECORDS_DIR, exist_ok=True)
    if os.path.exists(SOURCE_ERROR_FILE):
        existing = pd.read_excel(SOURCE_ERROR_FILE)
        error_df = pd.concat([existing, error_df], ignore_index=True)
    error_df.to_excel(SOURCE_ERROR_FILE, index=False)
    logger.warning(
        f"[SOURCE ERROR FILE] current-run bad rows appended -> {SOURCE_ERROR_FILE}"
    )


def validate_source_rows(raw_df: pd.DataFrame) -> pd.DataFrame:
    """
    Validate original source rows before cleaning/database inserts.
    Bad rows are appended to error_records/source_error_records.xlsx.
    """
    if raw_df.empty:
        return raw_df

    run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    normalized = raw_df.copy()
    normalized.columns = [str(c).lower().strip() for c in normalized.columns]

    valid_mask = pd.Series(True, index=normalized.index)
    reasons = pd.Series("", index=normalized.index, dtype=object)

    def add_reason(mask, reason):
        nonlocal valid_mask
        if not mask.any():
            return
        reasons.loc[mask] = reasons.loc[mask].apply(
            lambda current: f"{current} | {reason}" if current else reason
        )
        valid_mask.loc[mask] = False

    missing_cols = [col for col in SOURCE_REQUIRED_COLUMNS if col not in normalized.columns]
    if missing_cols:
        add_reason(
            pd.Series(True, index=normalized.index),
            f"Missing required source columns: {', '.join(missing_cols)}",
        )
    else:
        for col in SOURCE_REQUIRED_COLUMNS:
            add_reason(normalized[col].apply(_is_blank), f"Missing required value: {col}")

    for col in SOURCE_NUMERIC_COLUMNS:
        if col in normalized.columns:
            add_reason(
                ~normalized[col].apply(_is_numeric_like),
                f"Wrong data type: {col} must be numeric",
            )

    if "invoice_date" in normalized.columns:
        parsed_dates = pd.to_datetime(normalized["invoice_date"], errors="coerce")
        add_reason(
            normalized["invoice_date"].apply(lambda value: not _is_blank(value)) & parsed_dates.isna(),
            "Wrong data type: invoice_date must be valid date/datetime",
        )

    if "invoice_time" in normalized.columns:
        add_reason(
            ~normalized["invoice_time"].apply(_is_valid_time_like),
            "Wrong data type: invoice_time must be valid time",
        )

    if "cust_name" in normalized.columns:
        add_reason(
            normalized["cust_name"].apply(_is_numeric_customer_name),
            "Wrong data type: cust_name must be text, not numeric",
        )

    add_reason(normalized.duplicated(keep=False), "Duplicate full source row")

    bad_mask = ~valid_mask
    if bad_mask.any():
        error_df = raw_df.loc[bad_mask].copy()
        error_df["error_reason"] = reasons.loc[bad_mask].values
        error_df["error_table"] = "SOURCE"
        error_df["pipeline_run_time"] = run_time
        _write_source_errors(error_df)

        logger.warning(f"[SOURCE VALIDATION] Current run source errors: {int(bad_mask.sum())}")
        breakdown = reasons.loc[bad_mask].str.split(r"\s+\|\s+").explode().value_counts()
        for reason, count in breakdown.items():
            logger.warning(f"[SOURCE VALIDATION]   {reason}: {count}")
    else:
        logger.info("[SOURCE VALIDATION] Current run source errors: 0")

    good_df = raw_df.loc[valid_mask].copy()
    logger.info(
        f"[SOURCE VALIDATION] {len(good_df)} valid source rows will continue | "
        f"{int(bad_mask.sum())} source rows skipped"
    )
    return good_df


TABLE_SCHEMA = {
    "TEST_INVOICE": {
        "not_null":    ["doc_no", "invoice_datetime", "account_id", "invoice_type_id", "location_id", "total_amount"],
        "dtype_check": {
            "doc_no":           (int, float),
            "invoice_datetime": "datetime",
            "total_amount":     (int, float),
            "account_id":       (int, float),
            "invoice_type_id":  (int, float),
            "location_id":      (int, float),
        },
    },
    "TEST_INVOICE_LINE": {
        "not_null":    ["doc_no", "item_id", "sales_quantity", "rate", "sales_value"],
        "dtype_check": {
            "doc_no":         (int, float),
            "item_id":        (int, float),
            "sales_quantity": (int, float),
            "rate":           (int, float),
            "sales_value":    (int, float),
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
        "dtype_check": {"customer_id": (int, float), "account_code": str},
    },
    "TEST_CUSTOMER_REFERENCE": {
        "not_null":    ["customer_id", "cust_ref"],
        "dtype_check": {"customer_id": (int, float)},
    },
    "TEST_LOCATION": {
        "not_null":    ["unit_code"],
        "dtype_check": {"unit_code": str},
    },
    "TEST_CUSTOMER_ITEM_CODE": {
        "not_null":    ["customer_id", "item_id", "cust_item_code"],
        "dtype_check": {"customer_id": (int, float), "item_id": (int, float), "cust_item_code": str},
    },
    "TEST_CUSTOMER_ITEM_MAP": {
        "not_null":    ["cust_item_id", "cust_item_desc_id"],
        "dtype_check": {"cust_item_id": (int, float), "cust_item_desc_id": (int, float)},
    },
}


# ============================================================================
# GLOBAL CLEANING
# ============================================================================
def clean_all_string_columns(df: pd.DataFrame) -> pd.DataFrame:
    df_clean = df.copy()
    numeric_cols = {col for col in PIPELINE_NUMERIC_COLUMNS if col in df_clean.columns}
    string_columns = [
        col for col in _string_like_columns(df_clean)
        if col not in numeric_cols
    ]
    for col in string_columns:
        mask = df_clean[col].notna()
        df_clean.loc[mask, col] = (
            df_clean.loc[mask, col]
            .astype(str)
            .str.replace(r"[.\s]+$", "", regex=True)
            .str.replace(r"\s+", " ", regex=True)
            .str.upper()
        )
    for col in ["cust_ref", "LRNO", "lrno"]:
        if col in df_clean.columns:
            df_clean[col] = df_clean[col].replace("", np.nan)

    if "invoice_date" in df_clean.columns:
        df_clean["invoice_date"] = pd.to_datetime(df_clean["invoice_date"], errors="coerce")

    if {"invoice_date", "invoice_time"}.issubset(df_clean.columns):
        date_part = df_clean["invoice_date"].dt.strftime("%Y-%m-%d")
        time_part = df_clean["invoice_time"].apply(_format_time_value)
        df_clean["invoice_datetime"] = pd.to_datetime(
            date_part + " " + time_part,
            format="%Y-%m-%d %H:%M:%S",
            errors="coerce",
        )
    elif "invoice_date" in df_clean.columns:
        df_clean["invoice_datetime"] = df_clean["invoice_date"]

    for col in numeric_cols:
        df_clean[col] = pd.to_numeric(df_clean[col], errors="coerce")

    return df_clean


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
    def load_source_data(file_path: str, sheet_name=0) -> pd.DataFrame:
        logger.info(f"Loading Excel: {file_path} | sheet: {sheet_name}")
        df = pd.read_excel(file_path, sheet_name=sheet_name)
        original_count = len(df)
        df = validate_source_rows(df)
        if df.empty:
            logger.warning(
                f"Loaded {original_count} source rows, but all rows failed source validation"
            )
            return df
        df.columns = [c.lower().strip() for c in df.columns]
        df = clean_all_string_columns(df)

        if "lrno" in df.columns:
            df["lrno"] = df["lrno"].replace(0, np.nan)
            df["lrno"] = df["lrno"].astype(object).where(df["lrno"].notna(), None)

        logger.info(f"Loaded {len(df)} valid rows from {original_count} source rows | Cleaned shape: {df.shape}")
        logger.info(f"Total nulls : {int(df.isna().sum().sum())}")
        logger.info(f"Duplicates  : {int(df.duplicated().sum())}")
        return df


# ============================================================================
# COMMON HELPERS
# ============================================================================
def _read_master(query: str, engine) -> pd.DataFrame:
    q = query.replace("FROM ", f"FROM {DB_SCHEMA}.")
    df = pd.read_sql(q, engine)
    df.columns = [c.lower() for c in df.columns]
    # Only clean string columns - do NOT re-clean numeric/date cols from DB
    str_cols = _string_like_columns(df)
    for col in str_cols:
        mask = df[col].notna()
        df.loc[mask, col] = (
            df.loc[mask, col]
            .astype(str)
            .str.replace(r"[.\s]+$", "", regex=True)
            .str.replace(r"\s+", " ", regex=True)
            .str.upper()
        )
    return df


def _get_table_columns(table: str, engine) -> set[str]:
    """Return real Oracle columns for a table, uppercase."""
    sql = text(
        "SELECT COLUMN_NAME FROM ALL_TAB_COLUMNS "
        "WHERE OWNER = :owner AND TABLE_NAME = :table_name"
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                sql,
                {"owner": DB_SCHEMA, "table_name": table.upper()},
            ).fetchall()
        return {row[0].upper() for row in rows}
    except Exception as exc:
        logger.warning(f"[WARN] Could not read columns for {table}: {exc}")
        return set()


def get_table_columns(engine, table_name: str, owner: str = "CHANDRU_NOV25") -> set[str]:
    """Return real Oracle columns for a table from ALL_TAB_COLUMNS, uppercase."""
    sql = text(
        "SELECT COLUMN_NAME FROM ALL_TAB_COLUMNS "
        "WHERE OWNER = :owner AND TABLE_NAME = :table_name "
        "ORDER BY COLUMN_ID"
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                sql,
                {"owner": owner.upper(), "table_name": table_name.upper()},
            ).fetchall()
        return {row[0].upper() for row in rows}
    except Exception as exc:
        logger.warning(f"[WARN] Could not read columns for {table_name}: {exc}")
        return set()


def safe_update_cols(
    engine,
    table_name: str,
    candidate_cols: list[str],
    owner: str = "CHANDRU_NOV25",
) -> list[str]:
    """Keep only update columns that physically exist in the Oracle table."""
    table_cols = get_table_columns(engine, table_name, owner)
    if not table_cols:
        logger.warning(f"[COLUMN SKIP] {table_name}: no Oracle columns found; update columns disabled")
        return []

    update_cols = [col for col in candidate_cols if col.upper() in table_cols]
    skipped_cols = [col for col in candidate_cols if col.upper() not in table_cols]
    if skipped_cols:
        logger.info(
            f"[COLUMN SKIP] {table_name}: optional update columns not found in Oracle table: {skipped_cols}"
        )
    return update_cols


def _filter_to_table_columns(df: pd.DataFrame, table: str, engine) -> pd.DataFrame:
    table_cols = _get_table_columns(table, engine)
    if not table_cols:
        return df

    keep_cols = [col for col in df.columns if col.upper() in table_cols]
    dropped_cols = [col for col in df.columns if col.upper() not in table_cols]
    if dropped_cols:
        logger.warning(
            f"[COLUMN SKIP] {table}: columns not found in Oracle table skipped: {dropped_cols}"
        )
    return df[keep_cols].copy()


def _has_column(table_cols: set[str], col: str) -> bool:
    return col.upper() in table_cols


def _validate_and_filter(df: pd.DataFrame, table: str) -> pd.DataFrame:
    """
    Validates every row before insert.
    Bad rows -> logged + written to error_records/<TABLE>_errors.csv
    Good rows -> returned for insert.
    """
    schema = TABLE_SCHEMA.get(table)
    if schema is None:
        return df

    df = df.copy()
    valid_mask    = pd.Series(True, index=df.index)
    error_reasons = pd.Series("", index=df.index)
    id_col        = df.columns[0]

    # 1. NULL checks
    for col in schema.get("not_null", []):
        if col not in df.columns:
            continue
        null_mask = df[col].isna() & valid_mask
        if null_mask.any():
            reason = f"NULL value in NOT NULL column '{col}'"
            error_reasons[null_mask] = error_reasons[null_mask].apply(
                lambda r: f"{r} | {reason}" if r else reason
            )
            for _, row in df[null_mask].iterrows():
                logger.error(
                    f"[DATA ERROR] {table} | {id_col}={row[id_col]} | "
                    f"column '{col}' is NULL - NOT NULL constraint will fail - row skipped"
                )
            valid_mask &= ~null_mask

    # 2. Dtype checks
    for col, expected in schema.get("dtype_check", {}).items():
        if col not in df.columns:
            continue
        if expected == "datetime":
            bad_mask = df[col].apply(
                lambda v: not isinstance(v, pd.Timestamp) and not hasattr(v, "year")
                if pd.notna(v) else False
            ) & valid_mask
        elif expected == str:
            bad_mask = df[col].apply(
                lambda v: not isinstance(v, str) if pd.notna(v) else False
            ) & valid_mask
        else:
            converted = pd.to_numeric(df[col], errors="coerce")
            has_value = df[col].notna()
            bad_mask = has_value & converted.isna() & valid_mask
            df[col] = converted

        if bad_mask.any():
            for _, row in df[bad_mask].iterrows():
                actual_type = type(row[col]).__name__
                exp_str = (
                    "/".join(t.__name__ for t in expected) if isinstance(expected, tuple)
                    else expected if isinstance(expected, str)
                    else expected.__name__
                )
                reason = (
                    f"Type mismatch on '{col}': expected {exp_str}, "
                    f"got {actual_type} (value='{row[col]}')"
                )
                error_reasons[row.name] = (
                    f"{error_reasons[row.name]} | {reason}"
                    if error_reasons[row.name] else reason
                )
                pass
            valid_mask &= ~bad_mask

    # Write bad rows to error CSV
    total_bad = (~valid_mask).sum()
    if total_bad > 0:
        bad_df = df[~valid_mask].copy()
        bad_df["error_reason"] = error_reasons[~valid_mask].values
        bad_df["error_table"]  = table
        _write_errors(bad_df, table)
        breakdown = error_reasons[~valid_mask].str.split(r"\s+\|\s+").explode().value_counts()
        logger.warning(
            f"[VALIDATION] {table}: {total_bad} bad rows skipped out of {len(df)} | "
            f"{len(df) - total_bad} rows will be inserted"
        )
        for reason, count in breakdown.items():
            logger.warning(f"[VALIDATION] {table}:   {reason}: {count}")
    else:
        logger.info(f"[VALIDATION] {table}: all {len(df)} rows passed - no issues found")

    return df[valid_mask].copy()


def _safe_to_sql(df: pd.DataFrame, table: str, engine) -> int:
    """
    Insert rows one-by-one so a unique constraint violation on one row
    does NOT abort the entire batch.  Returns count of rows actually inserted.
    """
    if df.empty:
        return 0

    inserted = 0
    skipped  = 0
    table_cols = _get_table_columns(table, engine)
    columns = list(df.columns)

    insert_cols = columns.copy()
    insert_vals = [f":{col}" for col in columns]
    if _has_column(table_cols, "CREATED_DATE") and "created_date" not in columns:
        insert_cols.append("CREATED_DATE")
        insert_vals.append("SYSTIMESTAMP")
    if _has_column(table_cols, "CREATED_BY") and "created_by" not in columns:
        insert_cols.append("CREATED_BY")
        insert_vals.append("SYS_CONTEXT('USERENV','SESSION_USER')")

    col_sql = ", ".join(insert_cols)
    val_sql = ", ".join(insert_vals)
    insert_sql = text(f"INSERT INTO {DB_SCHEMA}.{table} ({col_sql}) VALUES ({val_sql})")

    batch_params = [
        {col: _to_python(row[col]) for col in columns}
        for _, row in df.iterrows()
    ]

    try:
        with engine.begin() as conn:
            conn.execute(insert_sql, batch_params)
        inserted = len(batch_params)
    except Exception as batch_exc:
        logger.warning(
            f"[BATCH INSERT FALLBACK] {table}: batch insert failed, retrying row-by-row: {batch_exc}"
        )
        with engine.begin() as conn:
            for _, row in df.iterrows():
                params = {col: _to_python(row[col]) for col in columns}
                try:
                    conn.execute(insert_sql, params)
                    inserted += 1
                except Exception as e:
                    err_str = str(e)
                    if "ORA-00001" in err_str or "unique constraint" in err_str.lower():
                        skipped += 1
                    else:
                        raise

    if skipped > 0:
        logger.info(f"[DEDUP] {table}: {skipped} duplicate rows skipped during insert")
    return inserted


def _insert(df: pd.DataFrame, table: str, engine) -> int:
    """Validate then append-insert. Returns count of rows actually inserted."""
    if df.empty:
        logger.info(f"[SKIP] {table} - nothing to insert")
        return 0
    df = _validate_and_filter(df, table)
    if df.empty:
        logger.error(f"[SKIP] {table} - all rows failed validation, nothing inserted")
        return 0
    inserted = _safe_to_sql(df, table, engine)
    if inserted > 0:
        logger.info(f"[OK]   {table}: {inserted} rows inserted")
    return inserted


# ============================================================================
# NUMPY -> PYTHON CAST  (Oracle oracledb rejects np.int64 in bind params)
# ============================================================================
def _to_python(val):
    try:
        if pd.isna(val):
            return None
    except TypeError:
        pass
    if isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    if hasattr(val, "item"):
        return val.item()
    return val


# ============================================================================
# NORMALISE KEY - strip, upper, collapse whitespace for reliable comparison
# ============================================================================
def _norm_key(val) -> str:
    if pd.isna(val):
        return ""
    if isinstance(val, (int, float, np.integer, np.floating)) and float(val).is_integer():
        return str(int(val))
    return " ".join(str(val).strip().upper().split())


def _sql_key_expr(col: str) -> str:
    return f"UPPER(TRIM(TO_CHAR({col})))"


def _is_oracle_error(exc: Exception, code: str) -> bool:
    return code in str(exc)


def _to_oracle_2dp(value):
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    try:
        return Decimal(str(value)).quantize(ORACLE_TWO_DECIMAL_SCALE, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _same_value(left, right) -> bool:
    try:
        if pd.isna(left) and pd.isna(right):
            return True
    except TypeError:
        pass
    try:
        if pd.isna(left) or pd.isna(right):
            return False
    except TypeError:
        return False

    if isinstance(left, (pd.Timestamp, np.datetime64)) or isinstance(right, (pd.Timestamp, np.datetime64)) or hasattr(left, "year") or hasattr(right, "year"):
        left_dt = pd.to_datetime(left, errors="coerce")
        right_dt = pd.to_datetime(right, errors="coerce")
        if pd.notna(left_dt) and pd.notna(right_dt):
            return left_dt == right_dt

    left_num = pd.to_numeric(left, errors="coerce")
    right_num = pd.to_numeric(right, errors="coerce")
    if pd.notna(left_num) and pd.notna(right_num):
        left_decimal = _to_oracle_2dp(left)
        right_decimal = _to_oracle_2dp(right)
        if left_decimal is not None and right_decimal is not None:
            return left_decimal == right_decimal
        return float(left_num) == float(right_num)

    left_dt = pd.to_datetime(left, errors="coerce")
    right_dt = pd.to_datetime(right, errors="coerce")
    if pd.notna(left_dt) and pd.notna(right_dt):
        return left_dt == right_dt

    return _norm_key(left) == _norm_key(right)


def _filter_changed_rows(
    df: pd.DataFrame,
    table: str,
    engine,
    pk_cols: list[str],
    update_cols: list[str],
) -> pd.DataFrame:
    if df.empty or not update_cols:
        return df

    select_cols = list(dict.fromkeys(pk_cols + update_cols))
    sql = f"SELECT {', '.join(select_cols)} FROM {DB_SCHEMA}.{table}"
    try:
        existing = pd.read_sql(sql, engine)
    except Exception as exc:
        logger.warning(f"[WARN] {table}: could not pre-check changed rows; updating candidates directly: {exc}")
        return df

    if existing.empty:
        return df

    existing.columns = [c.lower() for c in existing.columns]
    source = df.copy().reset_index(drop=True)

    existing["_key"] = existing.apply(lambda row: tuple(_norm_key(row[col]) for col in pk_cols), axis=1)
    source["_key"] = source.apply(lambda row: tuple(_norm_key(row[col]) for col in pk_cols), axis=1)
    existing = existing.drop_duplicates(subset=["_key"], keep="last")

    merged = source.merge(
        existing[["_key"] + update_cols],
        on="_key",
        how="left",
        suffixes=("", "__db"),
    )

    changed_mask = []
    changed_reasons = []
    for _, row in merged.iterrows():
        changed = False
        changed_col = None
        for col in update_cols:
            if not _same_value(row[col], row[f"{col}__db"]):
                changed = True
                changed_col = col
                break
        changed_mask.append(changed)
        changed_reasons.append(changed_col)

    changed_df = source[pd.Series(changed_mask, index=source.index)].drop(columns=["_key"])
    unchanged = len(source) - len(changed_df)
    if unchanged > 0:
        logger.info(f"[NO CHANGE PREFILTER] {table}: {unchanged} existing rows already match source")
    if not changed_df.empty:
        logger.info(f"[CHANGE PREFILTER] {table}: {len(changed_df)} existing rows need update")
        reason_counts = pd.Series([reason for reason in changed_reasons if reason]).value_counts()
        for reason, count in reason_counts.items():
            logger.info(f"[CHANGE PREFILTER] {table}:   first changed column {reason}: {count}")
    return changed_df.reset_index(drop=True)


def _update_existing_rows(
    df: pd.DataFrame,
    table: str,
    engine,
    pk_cols: list[str],
    update_cols: list[str],
) -> int:
    """Update rows already present in Oracle using pk_cols as the business key."""
    if df.empty or not update_cols:
        return 0

    table_cols = _get_table_columns(table, engine)
    if table_cols:
        original_update_cols = update_cols
        update_cols = [
            col for col in update_cols
            if col.upper() in table_cols and col.upper() not in {"CREATED_DATE", "CREATED_BY", "UPDATED_DATE", "UPDATED_BY"}
        ]
        skipped_cols = [col for col in original_update_cols if col.upper() not in table_cols]
        if skipped_cols:
            logger.warning(
                f"[COLUMN SKIP] {table}: update columns not found in Oracle table skipped: {skipped_cols}"
            )
        if not update_cols:
            return 0

    set_parts = [f"{col} = :{col}" for col in update_cols]
    if _has_column(table_cols, "UPDATED_DATE"):
        set_parts.append("UPDATED_DATE = SYSTIMESTAMP")
    if _has_column(table_cols, "UPDATED_BY"):
        set_parts.append("UPDATED_BY = SYS_CONTEXT('USERENV','SESSION_USER')")
    set_sql = ", ".join(set_parts)
    key_where_sql = " AND ".join([f"{_sql_key_expr(col)} = :pk_{col}" for col in pk_cols])
    where_sql = key_where_sql
    update_sql = text(f"UPDATE {DB_SCHEMA}.{table} SET {set_sql} WHERE {where_sql}")

    updated = 0
    try:
        params_list = []
        for _, row in df.iterrows():
            params = {col: _to_python(row[col]) for col in update_cols}
            params.update({f"pk_{col}": _norm_key(row[col]) for col in pk_cols})
            params_list.append(params)

        with engine.begin() as conn:
            result = conn.execute(update_sql, params_list)
            updated = int(result.rowcount or 0)
    except Exception as exc:
        if _is_oracle_error(exc, "ORA-01031"):
            logger.warning(
                f"[NO UPDATE PRIVILEGE] {table}: Oracle user can insert/select but cannot update. "
                "Existing rows were left unchanged; continuing load."
            )
            return 0
        raise

    if updated > 0:
        logger.info(f"[UPDATE] {table}: {updated} existing rows updated")
    else:
        logger.info(f"[NO CHANGE] {table}: existing rows already match source - no update needed")
    return updated


# ============================================================================
# INCREMENTAL UPSERT
# Existing business keys are updated when update_cols are supplied.
# Missing business keys are inserted.
# Returns dict: {"inserted": N, "updated": N, "skipped": N}
# ============================================================================
def _upsert_rows(
    new_df: pd.DataFrame,
    table: str,
    engine,
    pk_cols: list[str],
    update_cols: list[str],
    batch_size: int = 500,
) -> dict:
    if new_df.empty:
        logger.info(f"[SKIP] {table} - source is empty")
        return {"inserted": 0, "skipped": 0}

    full_table = f"{DB_SCHEMA}.{table}"

    new_df = _filter_to_table_columns(new_df, table, engine)
    missing_pk_cols = [col for col in pk_cols if col not in new_df.columns]
    if missing_pk_cols:
        logger.error(f"[SKIP] {table} - missing Oracle key columns: {missing_pk_cols}")
        return {"inserted": 0, "updated": 0, "skipped": 0}

    new_df = new_df.drop_duplicates(subset=pk_cols, keep="last").reset_index(drop=True)

    if len(pk_cols) == 1:
        col = pk_cols[0]
        select_all_sql = f"SELECT {col} FROM {full_table}"
        try:
            existing_df = pd.read_sql(select_all_sql, engine)
            existing_df.columns = [c.lower() for c in existing_df.columns]
            existing_pks = set(existing_df[col.lower()].map(_norm_key).tolist())
        except Exception:
            existing_pks = set()

        source_keys = new_df[col].map(_norm_key)
        already_in_db = source_keys.isin(existing_pks)
        to_update = new_df[already_in_db].copy()
        to_insert = new_df[~already_in_db].copy()
        skipped   = int(already_in_db.sum()) if not update_cols else 0

    else:
        select_all_sql = f"SELECT {', '.join(pk_cols)} FROM {full_table}"
        try:
            existing_df = pd.read_sql(select_all_sql, engine)
            existing_df.columns = [c.lower() for c in existing_df.columns]
            found_keys = set(
                tuple(_norm_key(row[col]) for col in pk_cols)
                for _, row in existing_df.iterrows()
            )
            logger.info(f"  [{table}] loaded {len(found_keys)} existing composite keys")
        except Exception as exc:
            logger.warning(f"[WARN] {table}: could not bulk-read existing keys, treating all source keys as new: {exc}")
            found_keys = set()

        def _pk_tuple(row):
            return tuple(_norm_key(row[c]) for c in pk_cols)

        mask      = new_df.apply(_pk_tuple, axis=1).isin(found_keys)
        to_update = new_df[mask].copy()
        to_insert = new_df[~mask].copy()
        skipped   = int(mask.sum()) if not update_cols else 0

    if skipped > 0:
        logger.info(f"[EXISTS] {table}: {skipped} rows already in DB - skipped")

    updated = 0
    if update_cols and not to_update.empty:
        valid_updates = _validate_and_filter(to_update.reset_index(drop=True), table)
        changed_updates = _filter_changed_rows(valid_updates, table, engine, pk_cols, update_cols)
        updated = _update_existing_rows(changed_updates, table, engine, pk_cols, update_cols)

    inserted = 0
    if not to_insert.empty:
        to_insert = _validate_and_filter(to_insert.reset_index(drop=True), table)
        if not to_insert.empty:
            # Use _safe_to_sql so any residual duplicates don't crash the load
            inserted = _safe_to_sql(to_insert, table, engine)
            if inserted > 0:
                logger.info(f"[INSERT] {table}: {inserted} new rows")
        else:
            logger.error(f"[SKIP] {table} - all new candidate rows failed validation")

    if inserted == 0 and updated == 0 and skipped > 0:
        logger.info(f"[NO-OP] {table} - all {skipped} rows already exist in DB")
    elif inserted == 0 and updated == 0 and skipped == 0:
        logger.info(f"[NO-OP] {table} - nothing to process")
    else:
        logger.info(f"[DONE]  {table} - {inserted} inserted | {updated} updated | {skipped} already existed")

    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def _total(result: dict) -> int:
    return result.get("inserted", 0) + result.get("updated", 0)


# ============================================================================
# MASTER TABLES
# ============================================================================
class ItemDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        result = _upsert_rows(
            new_df=df[["item_code"]].dropna().drop_duplicates().reset_index(drop=True),
            table="TEST_ITEM", engine=engine,
            pk_cols=["item_code"], update_cols=[],
        )
        return _total(result)


class InvoiceTypeDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        result = _upsert_rows(
            new_df=df[["invoice_type"]].dropna().drop_duplicates().reset_index(drop=True),
            table="TEST_INVOICE_TYPE", engine=engine,
            pk_cols=["invoice_type"], update_cols=[],
        )
        return _total(result)


class LocationDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        d = df[["unit_code"]].dropna(subset=["unit_code"]).drop_duplicates()
        result = _upsert_rows(
            new_df=d.reset_index(drop=True),
            table="TEST_LOCATION", engine=engine,
            pk_cols=["unit_code"], update_cols=[],
        )
        return _total(result)


class CustomerItemDescDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        existing = _read_master("SELECT cust_item_desc FROM TEST_CUSTOMER_ITEM_DESC", engine)
        d = df[["cust_item_desc"]].dropna().drop_duplicates().reset_index(drop=True)

        if not existing.empty:
            existing_vals = set(
                existing["cust_item_desc"]
                .astype(str).str.strip().str.upper().tolist()
            )
            d_norm   = d["cust_item_desc"].astype(str).str.strip().str.upper()
            new_rows = d[~d_norm.isin(existing_vals)].reset_index(drop=True)
            skipped  = len(d) - len(new_rows)
            if skipped > 0:
                logger.info(f"[EXISTS] TEST_CUSTOMER_ITEM_DESC: {skipped} rows already in DB - skipped")
            d = new_rows

        inserted = _insert(d, "TEST_CUSTOMER_ITEM_DESC", engine)
        if inserted == 0 and (existing.empty is False):
            logger.info("[NO-OP] TEST_CUSTOMER_ITEM_DESC - all rows already exist in DB")
        return inserted


# ============================================================================
# CUSTOMER HIERARCHY
# ============================================================================
class CustomerDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        if "cust_name" not in df.columns:
            logger.error("[SKIP] TEST_CUSTOMER - missing required source column: cust_name")
            return 0

        # Existing account_code mappings are the strongest identity signal. If an
        # incoming account already exists, update that customer_id's name first and
        # do not insert a second customer just because the name changed.
        name_updates = CustomerNameUpdateFromAccountPopulator.populate(df, engine)

        source = df[["cust_name"]].dropna(subset=["cust_name"]).drop_duplicates().reset_index(drop=True)
        if "account_code" in df.columns:
            source_with_accounts = (
                df[["cust_name", "account_code"]]
                .dropna(subset=["cust_name", "account_code"])
                .drop_duplicates()
                .reset_index(drop=True)
            )
            acct = _read_master("SELECT account_code, customer_id FROM TEST_CUSTOMER_ACCOUNT", engine)
            if not source_with_accounts.empty and not acct.empty:
                matched_names = source_with_accounts.merge(
                    acct[["account_code"]].drop_duplicates(),
                    on="account_code",
                    how="inner",
                )["cust_name"].drop_duplicates()
                source = source[~source["cust_name"].isin(matched_names)].reset_index(drop=True)

        result = _upsert_rows(
            new_df=source,
            table="TEST_CUSTOMER", engine=engine,
            pk_cols=["cust_name"], update_cols=[],
        )
        return _total(result) + name_updates


class CustomerAccountDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        required_cols = ["cust_name", "account_code"]
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            logger.error(f"[SKIP] TEST_CUSTOMER_ACCOUNT - missing required source columns: {missing_cols}")
            return 0

        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        if cust.empty:
            logger.warning("[SKIP] TEST_CUSTOMER_ACCOUNT - TEST_CUSTOMER is empty")
            return 0

        d = df[required_cols].dropna(subset=required_cols).drop_duplicates().reset_index(drop=True)
        if d.empty:
            logger.info("[SKIP] TEST_CUSTOMER_ACCOUNT - no valid account rows")
            return 0

        acct = _read_master("SELECT account_code, customer_id FROM TEST_CUSTOMER_ACCOUNT", engine)
        if not acct.empty:
            d = d.merge(
                acct.rename(columns={"customer_id": "account_customer_id"}),
                on="account_code",
                how="left",
            )
        else:
            d["account_customer_id"] = np.nan

        d = d.merge(cust, on="cust_name", how="left")
        d["customer_id"] = d["account_customer_id"].combine_first(d["customer_id"])
        missing_customer = d["customer_id"].isna()
        if missing_customer.any():
            logger.warning(
                f"[FK SKIP] TEST_CUSTOMER_ACCOUNT: {int(missing_customer.sum())} rows skipped; "
                "account_code and cust_name not found in master tables"
            )
        d = d.loc[~missing_customer, ["customer_id", "account_code"]].drop_duplicates()
        result = _upsert_rows(
            new_df=d.reset_index(drop=True),
            table="TEST_CUSTOMER_ACCOUNT", engine=engine,
            pk_cols=["account_code"], update_cols=["customer_id"],
        )
        return _total(result)


class AccountDataPopulator(CustomerAccountDataPopulator):
    """Backward-compatible name used by main_complete.POPULATORS."""


class CustomerNameUpdateFromAccountPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        required_cols = ["cust_name", "account_code"]
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            logger.error(f"[SKIP] TEST_CUSTOMER name sync - missing required source columns: {missing_cols}")
            return 0

        source = df[required_cols].dropna(subset=required_cols).drop_duplicates().reset_index(drop=True)
        if source.empty:
            return 0

        acct = _read_master("SELECT account_code, customer_id FROM TEST_CUSTOMER_ACCOUNT", engine)
        if acct.empty:
            return 0

        updates = (
            source.merge(acct, on="account_code", how="inner")
                  [["customer_id", "cust_name"]]
                  .dropna(subset=["customer_id", "cust_name"])
                  .drop_duplicates(subset=["customer_id"], keep="last")
                  .reset_index(drop=True)
        )
        if updates.empty:
            return 0

        result = _upsert_rows(
            new_df=updates,
            table="TEST_CUSTOMER",
            engine=engine,
            pk_cols=["customer_id"],
            update_cols=["cust_name"],
        )
        return result.get("updated", 0)


class CustomerReferenceDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        d = df[["cust_name", "cust_ref"]].dropna()
        d = d.merge(cust, on="cust_name")[["customer_id", "cust_ref"]].drop_duplicates()
        result = _upsert_rows(
            new_df=d.reset_index(drop=True),
            table="TEST_CUSTOMER_REFERENCE", engine=engine,
            pk_cols=["cust_ref"], update_cols=["customer_id"],
        )
        return _total(result)


# ============================================================================
# ITEM MAPPING
# ============================================================================
class CustomerItemCodeDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        required_cols = ["cust_name", "item_code", "cust_item_code"]
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            logger.error(f"[SKIP] TEST_CUSTOMER_ITEM_CODE - missing required source columns: {missing_cols}")
            return 0

        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        if cust.empty:
            logger.warning("[SKIP] TEST_CUSTOMER_ITEM_CODE - TEST_CUSTOMER is empty")
            return 0
        if item.empty:
            logger.warning("[SKIP] TEST_CUSTOMER_ITEM_CODE - TEST_ITEM is empty")
            return 0

        candidate_update_cols = ["cust_item_desc", "rate", "tool_cost", "cust_mtrl"]
        oracle_update_cols = safe_update_cols(
            engine,
            "TEST_CUSTOMER_ITEM_CODE",
            candidate_update_cols,
            owner=DB_SCHEMA or "CHANDRU_NOV25",
        )
        update_cols = [col for col in oracle_update_cols if col in df.columns]
        missing_source_update_cols = [col for col in oracle_update_cols if col not in df.columns]
        if missing_source_update_cols:
            logger.info(
                "[COLUMN SKIP] TEST_CUSTOMER_ITEM_CODE: optional update columns not found in source: "
                f"{missing_source_update_cols}"
            )

        select_cols = list(dict.fromkeys(required_cols + ["account_code", "invoice_datetime", "doc_no"] + update_cols))
        select_cols = [col for col in select_cols if col in df.columns]

        c = df[select_cols].dropna(subset=required_cols).copy()
        if c.empty:
            logger.info("[SKIP] TEST_CUSTOMER_ITEM_CODE - no valid source rows")
            return 0

        if "invoice_datetime" not in c.columns:
            c["invoice_datetime"] = pd.NaT
        else:
            c["invoice_datetime"] = pd.to_datetime(c["invoice_datetime"], errors="coerce")

        if "doc_no" not in c.columns:
            c["doc_no"] = np.nan
        c["_doc_no_sort"] = pd.to_numeric(c["doc_no"], errors="coerce")

        c = (
            c.sort_values(
                by=["cust_name", "item_code", "cust_item_code", "invoice_datetime", "_doc_no_sort", "doc_no"],
                ascending=[True, True, True, False, False, False],
                na_position="last",
            )
            .drop_duplicates(subset=required_cols, keep="first")
            .drop(columns=["_doc_no_sort"])
            .reset_index(drop=True)
        )

        if "account_code" in c.columns:
            acct = _read_master("SELECT account_code, customer_id FROM TEST_CUSTOMER_ACCOUNT", engine)
            if not acct.empty:
                c = c.merge(
                    acct.rename(columns={"customer_id": "account_customer_id"}),
                    on="account_code",
                    how="left",
                )
            else:
                c["account_customer_id"] = np.nan
        else:
            c["account_customer_id"] = np.nan

        c = c.merge(cust, on="cust_name", how="left")
        c["customer_id"] = c["account_customer_id"].combine_first(c["customer_id"])
        missing_customer = c["customer_id"].isna()
        if missing_customer.any():
            logger.warning(
                f"[FK SKIP] TEST_CUSTOMER_ITEM_CODE: {int(missing_customer.sum())} rows skipped; "
                "account_code and cust_name not found in master tables"
            )
        c = c.loc[~missing_customer].copy()

        c = c.merge(item, on="item_code", how="left")
        missing_item = c["item_id"].isna()
        if missing_item.any():
            logger.warning(
                f"[FK SKIP] TEST_CUSTOMER_ITEM_CODE: {int(missing_item.sum())} rows skipped; "
                "item_code not found in TEST_ITEM"
            )
        c = c.loc[~missing_item].copy()
        if c.empty:
            logger.info("[SKIP] TEST_CUSTOMER_ITEM_CODE - no valid rows after master lookups")
            return 0

        output_cols = ["customer_id", "item_id", "cust_item_code"] + update_cols
        c = c[output_cols].drop_duplicates(
            subset=["customer_id", "item_id", "cust_item_code"],
            keep="last",
        )
        result = _upsert_rows(
            new_df=c.reset_index(drop=True),
            table="TEST_CUSTOMER_ITEM_CODE", engine=engine,
            pk_cols=["customer_id", "item_id", "cust_item_code"], update_cols=update_cols,
        )
        return _total(result)


class CustomerItemMapDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cic = _read_master("SELECT cust_item_id, customer_id, item_id, cust_item_code FROM TEST_CUSTOMER_ITEM_CODE", engine)
        desc = _read_master("SELECT cust_item_desc_id, cust_item_desc FROM TEST_CUSTOMER_ITEM_DESC", engine)
        cust = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        m = df[["cust_name", "item_code", "cust_item_code", "cust_item_desc"]].dropna()
        m = (
            m.merge(cust, on="cust_name")
             .merge(item, on="item_code")
             .merge(cic, on=["customer_id", "item_id", "cust_item_code"])
             .merge(desc, on="cust_item_desc")
        )
        m = m[["cust_item_id", "cust_item_desc_id"]].drop_duplicates()
        result = _upsert_rows(
            new_df=m.reset_index(drop=True),
            table="TEST_CUSTOMER_ITEM_MAP", engine=engine,
            pk_cols=["cust_item_id", "cust_item_desc_id"], update_cols=[],
        )
        return _total(result)


# ============================================================================
# INVOICE  (incremental on doc_no)
# ============================================================================
class InvoiceDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        cust     = _read_master("SELECT customer_id, cust_name FROM TEST_CUSTOMER", engine)
        acct     = _read_master("SELECT account_id, customer_id, account_code FROM TEST_CUSTOMER_ACCOUNT", engine)
        inv_type = _read_master("SELECT invoice_type_id, invoice_type FROM TEST_INVOICE_TYPE", engine)
        loc      = _read_master("SELECT location_id, unit_code FROM TEST_LOCATION", engine)
        cref     = _read_master("SELECT cust_ref_id, customer_id, cust_ref FROM TEST_CUSTOMER_REFERENCE", engine)

        inv = df.copy()
        inv = inv.merge(
            acct.rename(columns={"customer_id": "account_customer_id"}),
            on="account_code",
            how="left",
        )
        inv = inv.merge(cust, on="cust_name", how="left")
        inv["customer_id"] = inv["account_customer_id"].combine_first(inv["customer_id"])

        missing_customer = inv["customer_id"].isna()
        if missing_customer.any():
            logger.warning(
                f"[FK SKIP] TEST_INVOICE: {int(missing_customer.sum())} rows skipped; "
                "account_code and cust_name not found in master tables"
            )

        inv = (
            inv.loc[~missing_customer]
               .merge(inv_type, on="invoice_type")
               .merge(loc, on="unit_code")
               .merge(cref, on=["customer_id", "cust_ref"], how="left")
        )
        inv = inv[[
            "doc_no", "invoice_datetime", "account_id",
            "invoice_type_id", "location_id", "cust_ref_id",
            "lrno", "total_amount",
        ]].copy()
        inv.rename(columns={"lrno": "lorry_no"}, inplace=True)
        inv.drop_duplicates(subset=["doc_no"], inplace=True)

        result = _upsert_rows(
            new_df=inv.reset_index(drop=True),
            table="TEST_INVOICE", engine=engine,
            pk_cols=["doc_no"],
            update_cols=["invoice_datetime", "account_id", "invoice_type_id",
                         "location_id", "cust_ref_id", "lorry_no", "total_amount"],
        )
        return _total(result)


# ============================================================================
# INVOICE LINE
# FK check: only insert lines whose doc_no exists in TEST_INVOICE.
# Orphan lines -> written to error_records/TEST_INVOICE_LINE_errors.csv
# ============================================================================
class InvoiceLineDataPopulator:
    @staticmethod
    def populate(df: pd.DataFrame, engine) -> int:
        item = _read_master("SELECT item_id, item_code FROM TEST_ITEM", engine)
        item = _normalize(item, ["item_code"])
        df   = _normalize(df.copy(), ["item_code"])

        line = df.merge(item, on="item_code")
        line = line[[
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

        # FK check: doc_no must exist in TEST_INVOICE
        valid_invoices = _read_master("SELECT DISTINCT doc_no FROM TEST_INVOICE", engine)
        valid_doc_nos  = set(valid_invoices["doc_no"].astype(str).tolist())

        fk_ok        = line["doc_no"].astype(str).isin(valid_doc_nos)
        orphan_lines = line[~fk_ok].copy()

        if not orphan_lines.empty:
            orphan_lines["error_reason"] = (
                "FK violation: doc_no not found in TEST_INVOICE "
                "(parent invoice skipped - likely NULL invoice_datetime)"
            )
            orphan_lines["error_table"] = "TEST_INVOICE_LINE"
            _write_errors(orphan_lines, "TEST_INVOICE_LINE")
            logger.warning(
                f"[FK ERROR] TEST_INVOICE_LINE: {len(orphan_lines)} orphan lines "
                f"skipped - doc_no not in TEST_INVOICE -> written to error file"
            )

        valid_lines = line[fk_ok].copy()
        if valid_lines.empty:
            logger.error("[SKIP] TEST_INVOICE_LINE - no valid lines after FK check")
            return 0

        result = _upsert_rows(
            new_df=valid_lines.reset_index(drop=True),
            table="TEST_INVOICE_LINE",
            engine=engine,
            pk_cols=["doc_no", "item_id"],
            update_cols=[
                "sales_quantity", "rate", "cust_mtrl", "tool_cost", "packing",
                "excise_per", "sales_tax_per", "surcharge_sales_tax_per",
                "addvat_per", "ecess_per", "secess_per", "addl_duty_per",
                "sales_value", "excise_tax", "accessible_amount", "sales_tax_amount",
            ],
        )
        return _total(result)
