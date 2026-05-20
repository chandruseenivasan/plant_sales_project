"""
Dynamic Data Load Configuration
================================
Runtime configuration for the plant sales loader.

Deployment runners should provide secrets and environment-specific values
through environment variables instead of committing them to Git.
"""

import os


BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_local_env():
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return

    with open(path, "r", encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


_load_local_env()


def _env(name, default=None):
    return os.getenv(name, default)


def _env_int(name, default):
    value = os.getenv(name)
    return int(value) if value else default


def _env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


# ============================================================================
# DATABASE CONNECTION SETTINGS
# ============================================================================
DB_CONFIG = {
    'hostname':     _env('ORACLE_HOSTNAME', ''),
    'username':     _env('ORACLE_USERNAME', ''),
    'password':     _env('ORACLE_PASSWORD', ''),
    'port':         _env_int('ORACLE_PORT', 1521),
    'service_name': _env('ORACLE_SERVICE_NAME', 'ORCL'),
}

# ============================================================================
# SCHEMA AND OWNER
# ============================================================================
SCHEMA_NAME = _env('ORACLE_SCHEMA_NAME', 'CHANDRU_NOV25')
DB_OWNER    = _env('ORACLE_DB_OWNER', SCHEMA_NAME)

# ============================================================================
# DATA SOURCE SETTINGS
# ============================================================================
SOURCE_FILE = {
    'path':       _env('SOURCE_FILE_PATH', r"C:\Users\Tom\Downloads\Plant Sales  Data Jan to March 2015.xlsx"),
    'sheet_name': _env_int('SOURCE_SHEET_NAME', 0),
}

# ============================================================================
# SEQUENCES
# ============================================================================
SEQUENCES = {
    'TEST_CUSTOMER_SEQ':    {'start_with': 1000,  'increment_by': 1},
    'TEST_ACCOUNT_SEQ':     {'start_with': 5000,  'increment_by': 1},
    'TEST_REFFERENCE_SEQU': {'start_with': 2000,  'increment_by': 1},
    'TEST_ITEM_CODE_SEQU':  {'start_with': 3000,  'increment_by': 1},
    'INVOICE_LINE_SEQU':    {'start_with': 10000, 'increment_by': 1},
    'SEQ_INVOICE_TYPE':     {'start_with': 1,     'increment_by': 1},
    'SEQ_LOCATION':         {'start_with': 1,     'increment_by': 1},
    'SEQ_CUST_ITEM_DESC':   {'start_with': 100,   'increment_by': 1},
    'SEQ_ITEM':             {'start_with': 500,   'increment_by': 1},
}

# ============================================================================
# TRIGGERS
# ============================================================================
TRIGGERS = {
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
        'sequence_name': 'TEST_REFFERENCE_SEQU',
        'primary_key':   'CUST_REF_ID',
        'trigger_name':  'CUSTOMER_REFERENCE_TRGG',
    },
    'TEST_CUSTOMER_ITEM_CODE': {
        'table_name':    'TEST_CUSTOMER_ITEM_CODE',
        'sequence_name': 'TEST_ITEM_CODE_SEQU',
        'primary_key':   'CUST_ITEM_ID',
        'trigger_name':  'CUSTOMER_ITEM_CODE_TRGG',
    },
    'TEST_INVOICE_LINE': {
        'table_name':    'TEST_INVOICE_LINE',
        'sequence_name': 'INVOICE_LINE_SEQU',
        'primary_key':   'INVOICE_LINE_ID',
        'trigger_name':  'INVOICE_LINE_TRGG',
    },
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
}

# ============================================================================
# DATA POPULATION SEQUENCE
# ============================================================================
POPULATION_SEQUENCE = [
    'TEST_ITEM',
    'TEST_INVOICE_TYPE',
    'TEST_LOCATION',
    'TEST_CUSTOMER_ITEM_DESC',
    'TEST_CUSTOMER',
    'TEST_CUSTOMER_ACCOUNT',
    'TEST_CUSTOMER_REFERENCE',
    'TEST_CUSTOMER_ITEM_CODE',
    'TEST_CUSTOMER_ITEM_MAP',
    'TEST_INVOICE',
    'TEST_INVOICE_LINE',
]

# ============================================================================
# LOGGING
# ============================================================================
LOG_LEVEL        = _env('LOG_LEVEL', 'INFO')
PRINT_PREVIEW    = True
MAX_PREVIEW_ROWS = 5

# ============================================================================
# EMAIL ALERT SETTINGS
# ============================================================================
EMAIL_ALERTS = {
    'enabled':    _env_bool('EMAIL_ALERTS_ENABLED', False),
    'smtp_host':  _env('SMTP_HOST', ''),
    'smtp_port':  _env_int('SMTP_PORT', 587),
    'use_tls':    _env_bool('SMTP_USE_TLS', True),
    'sender':     _env('SMTP_SENDER_EMAIL', ''),
    'password':   _env('SMTP_SENDER_PASSWORD', ''),
    'recipient':  _env('ALERT_RECIPIENT_EMAIL', 'chandruvpl1@gmail.com'),
}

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
    'drop_existing_sequences':     True,
    'drop_existing_triggers':      True,
}
