"""
Dynamic Data Load Configuration
================================
All sequence and trigger names match the EXACT DDL objects in chandru_nov25 schema.

Sequences (from your SQL):
  TEST_CUSTOMER_SEQ       -> TEST_CUSTOMER        (CUSTOMER_ID)
  TEST_ACCOUNT_SEQ        -> TEST_CUSTOMER_ACCOUNT (ACCOUNT_ID)
  TEST_REFFERENCE_SEQU    -> TEST_CUSTOMER_REFERENCE (CUST_REF_ID)
  TEST_ITEM_CODE_SEQU     -> TEST_CUSTOMER_ITEM_CODE (CUST_ITEM_ID)
  INVOICE_LINE_SEQU       -> TEST_INVOICE_LINE    (INVOICE_LINE_ID)
  SEQ_INVOICE_TYPE        -> TEST_INVOICE_TYPE    (INVOICE_TYPE_ID)
  SEQ_LOCATION            -> TEST_LOCATION        (LOCATION_ID)
  SEQ_CUST_ITEM_DESC      -> TEST_CUSTOMER_ITEM_DESC (CUST_ITEM_DESC_ID)
  SEQ_ITEM                -> TEST_ITEM            (ITEM_ID)
  SEQ_CUST_ITEM_CODE      -> TEST_CUSTOMER_ITEM_CODE (also mapped, same as above)

Triggers (from your SQL):
  TEST_CUSTOMER_TRG       -> TEST_CUSTOMER
  CUSTOMER_ACCOUNT_TRG    -> TEST_CUSTOMER_ACCOUNT
  CUSTOMER_REFERENCE_TRGG -> TEST_CUSTOMER_REFERENCE
  CUSTOMER_ITEM_CODE_TRGG -> TEST_CUSTOMER_ITEM_CODE
  INVOICE_LINE_TRGG       -> TEST_INVOICE_LINE
  (new triggers created for master tables below)
"""

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"


def _load_local_env(env_path=ENV_FILE):
    """Load KEY=VALUE pairs from the local .env file without overriding OS env."""
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _env(name, default=None):
    value = os.getenv(name)
    return default if value is None or value == "" else value


def _env_int(name, default):
    value = _env(name)
    return default if value is None else int(value)


def _env_bool(name, default=False):
    value = _env(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_sheet_name(name, default):
    value = _env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return value


_load_local_env()

# ============================================================================
# DATABASE CONNECTION SETTINGS
# ============================================================================
DB_CONFIG = {
    'hostname': _env('ORACLE_HOSTNAME'),
    'username': _env('ORACLE_USERNAME'),
    'password': _env('ORACLE_PASSWORD'),
    'port': _env_int('ORACLE_PORT', 1521),
    'service_name': _env('ORACLE_SERVICE_NAME'),
}

# ============================================================================
# SCHEMA AND OWNER
# ============================================================================
SCHEMA_NAME = _env('ORACLE_SCHEMA_NAME', DB_CONFIG.get('username') or '')
DB_OWNER    = SCHEMA_NAME

# ============================================================================
# DATA SOURCE SETTINGS  -- update path to your Excel file
# ============================================================================
SOURCE_FILE = {
    'path': _env('SOURCE_FILE_PATH', r"C:\Users\Tom\Downloads\Plant Sales  Data Jan to March 2015 - Copy.xlsx"),
    'sheet_name': _env_sheet_name('SOURCE_SHEET_NAME', 0),
}

# ============================================================================
# EMAIL ALERT SETTINGS
# ============================================================================
EMAIL_ALERTS = {
    'enabled': _env_bool('EMAIL_ALERTS_ENABLED', False),
    'smtp_host': _env('SMTP_HOST', 'smtp.gmail.com'),
    'smtp_port': _env_int('SMTP_PORT', 587),
    'smtp_use_tls': _env_bool('SMTP_USE_TLS', True),
    'sender_email': _env('SMTP_SENDER_EMAIL'),
    'sender_password': _env('SMTP_SENDER_PASSWORD'),
    'recipient_email': _env('ALERT_RECIPIENT_EMAIL', 'chandruvpl1@gmail.com'),
}

# ============================================================================
# SEQUENCES  (names MUST match what is in the DB exactly)
# ============================================================================
SEQUENCES = {
    # --- existing sequences from your DDL ---
    'TEST_CUSTOMER_SEQ': {
        'start_with': 1000,
        'increment_by': 1,
    },
    'TEST_ACCOUNT_SEQ': {
        'start_with': 5000,
        'increment_by': 1,
    },
    'TEST_REFFERENCE_SEQU': {           # NOTE: matches your DDL spelling
        'start_with': 2000,
        'increment_by': 1,
    },
    'TEST_ITEM_CODE_SEQU': {            # NOTE: matches your DDL spelling
        'start_with': 3000,
        'increment_by': 1,
    },
    'INVOICE_LINE_SEQU': {              # NOTE: matches your DDL spelling
        'start_with': 10000,
        'increment_by': 1,
    },
    # --- master-table sequences from your DDL ---
    'SEQ_INVOICE_TYPE': {
        'start_with': 1,
        'increment_by': 1,
    },
    'SEQ_LOCATION': {
        'start_with': 1,
        'increment_by': 1,
    },
    'SEQ_CUST_ITEM_DESC': {
        'start_with': 100,
        'increment_by': 1,
    },
    'SEQ_ITEM': {
        'start_with': 500,
        'increment_by': 1,
    },
    'SEQ_ITEM_DESC': {
        'start_with': 1,
        'increment_by': 1,
    },
    # 'SEQ_CUST_ITEM_MAP': {
    #     'start_with': 1,
    #     'increment_by': 1,
    # },
}

# ============================================================================
# TRIGGERS  (names MUST match what is in the DB exactly)
# ============================================================================
TRIGGERS = {
    # ---- existing triggers from your DDL ----
    'TEST_CUSTOMER': {
        'table_name':    'TEST_CUSTOMER',
        'sequence_name': 'TEST_CUSTOMER_SEQ',
        'primary_key':   'CUSTOMER_ID',
        'trigger_name':  'TEST_CUSTOMER_TRG',
    },
    'TEST_CUSTOMER_ACCOUNT': {
        'table_name':    'TEST_CUSTOMER_ACCOUNT',
        'sequence_name': 'TEST_ACCOUNT_SEQ',
        'primary_key':   'ACCOUNT_ID',
        'trigger_name':  'CUSTOMER_ACCOUNT_TRG',
    },
    'TEST_CUSTOMER_REFERENCE': {
        'table_name':    'TEST_CUSTOMER_REFERENCE',
        'sequence_name': 'TEST_REFFERENCE_SEQU',   # matches your DDL
        'primary_key':   'CUST_REF_ID',
        'trigger_name':  'CUSTOMER_REFERENCE_TRGG', # matches your DDL
    },
    'TEST_CUSTOMER_ITEM_CODE': {
        'table_name':    'TEST_CUSTOMER_ITEM_CODE',
        'sequence_name': 'TEST_ITEM_CODE_SEQU',    # FIXED: was TEST_REFFERENCE_SEQU (wrong seq)
        'primary_key':   'CUST_ITEM_ID',
        'trigger_name':  'CUSTOMER_ITEM_CODE_TRGG', # matches your DDL
    },
    'TEST_INVOICE_LINE': {
        'table_name':    'TEST_INVOICE_LINE',
        'sequence_name': 'INVOICE_LINE_SEQU',       # matches your DDL
        'primary_key':   'INVOICE_LINE_ID',
        'trigger_name':  'INVOICE_LINE_TRGG',       # matches your DDL
    },
    # ---- master-table triggers (new - created by connection.py) ----
    'TEST_INVOICE_TYPE': {
        'table_name':    'TEST_INVOICE_TYPE',
        'sequence_name': 'SEQ_INVOICE_TYPE',
        'primary_key':   'INVOICE_TYPE_ID',
        'trigger_name':  'TRG_INVOICE_TYPE',
    },
    'TEST_LOCATION': {
        'table_name':    'TEST_LOCATION',
        'sequence_name': 'SEQ_LOCATION',
        'primary_key':   'LOCATION_ID',
        'trigger_name':  'TRG_LOCATION',
    },
    'TEST_CUSTOMER_ITEM_DESC': {
        'table_name':    'TEST_CUSTOMER_ITEM_DESC',
        'sequence_name': 'SEQ_CUST_ITEM_DESC',
        'primary_key':   'CUST_ITEM_DESC_ID',
        'trigger_name':  'TRG_CUST_ITEM_DESC',
    },
    'TEST_ITEM': {
        'table_name':    'TEST_ITEM',
        'sequence_name': 'SEQ_ITEM',
        'primary_key':   'ITEM_ID',
        'trigger_name':  'TRG_ITEM',
    },
    'TEST_ITEM_DESC': {
        'table_name':    'TEST_ITEM_DESC',
        'sequence_name': 'SEQ_ITEM_DESC',
        'primary_key':   'ITEM_DESC_ID',
        'trigger_name':  'TRG_ITEM_DESC',
    },
    # 'TEST_CUSTOMER_ITEM_MAP': {
    #     'table_name':    'TEST_CUSTOMER_ITEM_MAP',
    #     'sequence_name': 'SEQ_CUST_ITEM_MAP',
    #     'primary_key':   'CUST_ITEM_MAP_ID',
    #     'trigger_name':  'TRG_CUST_ITEM_MAP',
    # },
}

# ============================================================================
# DATA POPULATION SEQUENCE  (order matters - respects FK dependencies)
# ============================================================================
POPULATION_SEQUENCE = [
    # Step 1: Master tables (no foreign keys)
    'TEST_ITEM',
    'TEST_INVOICE_TYPE',
    'TEST_LOCATION',
    'TEST_CUSTOMER_ITEM_DESC',

    # Step 2: Customer hierarchy
    'TEST_CUSTOMER',
    'TEST_CUSTOMER_ACCOUNT',        # FK -> TEST_CUSTOMER
    'TEST_CUSTOMER_REFERENCE',      # FK -> TEST_CUSTOMER

    # Step 3: Item descriptions
    # 'TEST_ITEM_DESC',               # FK -> TEST_ITEM

    # Step 4: Customer-item mappings
    'TEST_CUSTOMER_ITEM_CODE',      # FK -> TEST_CUSTOMER, TEST_ITEM
    'TEST_CUSTOMER_ITEM_MAP',       # FK -> TEST_CUSTOMER_ITEM_CODE, TEST_CUSTOMER_ITEM_DESC

    # Step 5: Transactions
    'TEST_INVOICE',                 # FK -> TEST_CUSTOMER_ACCOUNT, TEST_CUSTOMER_REFERENCE,
                                    #       TEST_INVOICE_TYPE, TEST_LOCATION
    'TEST_INVOICE_LINE',            # FK -> TEST_INVOICE, TEST_ITEM
]

# ============================================================================
# LOGGING
# ============================================================================
LOG_LEVEL        = 'INFO'
PRINT_PREVIEW    = True
MAX_PREVIEW_ROWS = 5

# ============================================================================
# DATA TRANSFORMATION SETTINGS
# ============================================================================
TRANSFORMATIONS = {
    'normalize_column_names': True,
    'clean_whitespace':       True,
    'handle_nulls':           True,
}

# ============================================================================
# SAFETY SETTINGS
# ============================================================================
SAFETY = {
    'create_sequences_if_missing': True,
    'create_triggers_if_missing':  True,
    'drop_existing_sequences':     False,
    'drop_existing_triggers':      False,
}
