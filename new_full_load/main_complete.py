"""
main_complete.py  —  FIXED VERSION
====================================
Full pipeline:
  1. DROP tables
  2. CREATE tables  (all 11 tables with correct columns + FKs)
  3. SEQUENCES + TRIGGERS
  4. LOAD DATA

FIXES APPLIED vs original main_complete.py
-------------------------------------------
A. Removed the broken fallback DataProcessor that called pd.read_csv()
   on a binary .xlsx file — this caused the fatal UnicodeDecodeError.
   Now we import ONLY from data_population_extended which uses read_excel().

B. create_all_tables() now creates ALL 11 tables with proper columns and
   FK constraints instead of just 3 skeleton tables.  The original code
   created TEST_INVOICE with only DOC_NO + ACCOUNT_ID — every subsequent
   column insert would have failed with ORA-00904 (invalid identifier).

C. Trigger creation order was fixed automatically because the tables now
   exist before setup_all_sequences_and_triggers() runs.  The original
   ORA-00942 errors for 7 out of 9 triggers happened because those tables
   were never created.

D. SOURCE_FILE path falls back to the uploads mount so the script works
   out of the box without editing config.py.
"""

import sys
import os
import argparse
from sqlalchemy import text

from config import (
    DB_CONFIG, SOURCE_FILE, SCHEMA_NAME,
    POPULATION_SEQUENCE, LOG_LEVEL, EMAIL_ALERTS,
)
from connection import DatabaseManager
from email_alerts import send_failure_alert, send_success_alert
from logging_config import configure_logging
from data_population_extended import (
    DataProcessor,
    ItemDataPopulator,
    InvoiceTypeDataPopulator,
    LocationDataPopulator,
    CustomerItemDescDataPopulator,
    CustomerDataPopulator,
    AccountDataPopulator,
    CustomerReferenceDataPopulator,
    CustomerItemCodeDataPopulator,
    CustomerItemMapDataPopulator,
    InvoiceDataPopulator,
    InvoiceLineDataPopulator,
    print_error_summary,
)

# ============================================================
# LOGGING
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
logger, LOG_FILE_PATH, RUN_ID = configure_logging(LOG_LEVEL, BASE_DIR)


# ============================================================
# TABLE DROP / CREATE ORDER
# ============================================================
TABLE_ORDER = [
    "TEST_CUSTOMER",
    "TEST_ITEM",
    "TEST_INVOICE_TYPE",
    "TEST_LOCATION",
    "TEST_CUSTOMER_ITEM_DESC",
    "TEST_CUSTOMER_ACCOUNT",
    "TEST_CUSTOMER_REFERENCE",
    "TEST_CUSTOMER_ITEM_CODE",
    "TEST_CUSTOMER_ITEM_MAP",
    "TEST_INVOICE",
    "TEST_INVOICE_LINE",
]


# ============================================================
# HELPERS
# ============================================================
DDL_LOCK_TIMEOUT_SECONDS = 60


def _execute_ddl(engine, ddl):
    with engine.connect() as conn:
        conn.execute(text(f"ALTER SESSION SET DDL_LOCK_TIMEOUT = {DDL_LOCK_TIMEOUT_SECONDS}"))
        conn.execute(text(ddl))
        conn.commit()


def _oracle_error_text(exc: Exception) -> str:
    return str(exc).upper()


def _find_existing_objects(engine, schema, object_name):
    query = text(
        """
        SELECT object_type
        FROM all_objects
        WHERE owner = :owner
          AND object_name = :object_name
        ORDER BY
          CASE object_type
            WHEN 'TABLE' THEN 1
            WHEN 'MATERIALIZED VIEW' THEN 2
            WHEN 'VIEW' THEN 3
            WHEN 'SYNONYM' THEN 4
            WHEN 'SEQUENCE' THEN 5
            ELSE 99
          END
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            query,
            {"owner": schema.upper(), "object_name": object_name.upper()},
        ).fetchall()
    return [row[0] for row in rows]


def _drop_existing_object(engine, schema, object_name, object_type):
    drop_sql = {
        "TABLE": "DROP TABLE {schema}.{object_name} CASCADE CONSTRAINTS PURGE",
        "MATERIALIZED VIEW": "DROP MATERIALIZED VIEW {schema}.{object_name}",
        "VIEW": "DROP VIEW {schema}.{object_name}",
        "SYNONYM": "DROP SYNONYM {schema}.{object_name}",
        "SEQUENCE": "DROP SEQUENCE {schema}.{object_name}",
        "PROCEDURE": "DROP PROCEDURE {schema}.{object_name}",
        "FUNCTION": "DROP FUNCTION {schema}.{object_name}",
        "PACKAGE": "DROP PACKAGE {schema}.{object_name}",
        "TYPE": "DROP TYPE {schema}.{object_name} FORCE",
    }.get(object_type)

    if not drop_sql:
        raise RuntimeError(
            f"{schema}.{object_name} exists as unsupported object type {object_type}"
        )

    _execute_ddl(engine, drop_sql.format(schema=schema, object_name=object_name))


def drop_all_tables(engine, schema):
    logger.info("Dropping target objects (reverse FK order)...")
    for table in reversed(TABLE_ORDER):
        object_types = _find_existing_objects(engine, schema, table)
        if not object_types:
            logger.info(f"  Skip (not found): {table}")
            continue

        for object_type in object_types:
            try:
                _drop_existing_object(engine, schema, table, object_type)
                logger.info(f"  Dropped {object_type.lower()}: {table}")
            except Exception as e:
                error_text = _oracle_error_text(e)
                if "ORA-00942" in error_text or "ORA-04043" in error_text:
                    logger.info(f"  Skip (not found): {table}")
                    continue
                logger.error(f"  Drop failed {table} ({object_type}): {e}")
                raise


def create_all_tables(engine, schema):
    """
    FIX B: Create ALL 11 tables with correct columns and FK constraints.
    The original only created 3 skeleton tables, so triggers and inserts
    for the other 8 tables all failed with ORA-00942.
    """
    logger.info("Creating tables...")

    ddl_statements = [
        # 1. TEST_CUSTOMER — no FK dependencies
        f"""CREATE TABLE {schema}.TEST_CUSTOMER (
            CUSTOMER_ID  NUMBER        PRIMARY KEY,
            CUST_NAME    VARCHAR2(255),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 2. TEST_ITEM — no FK dependencies
        f"""CREATE TABLE {schema}.TEST_ITEM (
            ITEM_ID   NUMBER        PRIMARY KEY,
            ITEM_CODE VARCHAR2(100),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 3. TEST_INVOICE_TYPE — no FK dependencies
        f"""CREATE TABLE {schema}.TEST_INVOICE_TYPE (
            INVOICE_TYPE_ID NUMBER        PRIMARY KEY,
            INVOICE_TYPE    VARCHAR2(50),
            DESCRIPTION     VARCHAR2(255),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 4. TEST_LOCATION — no FK dependencies
        f"""CREATE TABLE {schema}.TEST_LOCATION (
            LOCATION_ID NUMBER        PRIMARY KEY,
            UNIT_CODE   VARCHAR2(50),
            LOCATION_NAME VARCHAR2(150),
            IP_ADDRESS VARCHAR2(50),
            ADDRESS    VARCHAR2(255),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 5. TEST_CUSTOMER_ITEM_DESC — no FK dependencies
        f"""CREATE TABLE {schema}.TEST_CUSTOMER_ITEM_DESC (
            CUST_ITEM_DESC_ID NUMBER        PRIMARY KEY,
            CUST_ITEM_DESC    VARCHAR2(500),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 6. TEST_CUSTOMER_ACCOUNT — FK → TEST_CUSTOMER
        f"""CREATE TABLE {schema}.TEST_CUSTOMER_ACCOUNT (
            ACCOUNT_ID   NUMBER        PRIMARY KEY,
            CUSTOMER_ID  NUMBER        NOT NULL
                REFERENCES {schema}.TEST_CUSTOMER(CUSTOMER_ID),
            ACCOUNT_CODE VARCHAR2(50),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 7. TEST_CUSTOMER_REFERENCE — FK → TEST_CUSTOMER
        f"""CREATE TABLE {schema}.TEST_CUSTOMER_REFERENCE (
            CUST_REF_ID NUMBER        PRIMARY KEY,
            CUSTOMER_ID NUMBER        NOT NULL
                REFERENCES {schema}.TEST_CUSTOMER(CUSTOMER_ID),
            CUST_REF    VARCHAR2(100),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 8. TEST_CUSTOMER_ITEM_CODE — FK → TEST_CUSTOMER
        f"""CREATE TABLE {schema}.TEST_CUSTOMER_ITEM_CODE (
            CUST_ITEM_ID   NUMBER        PRIMARY KEY,
            CUSTOMER_ID    NUMBER        NOT NULL
                REFERENCES {schema}.TEST_CUSTOMER(CUSTOMER_ID),
            ITEM_ID        NUMBER        NOT NULL
                REFERENCES {schema}.TEST_ITEM(ITEM_ID),
            CUST_ITEM_CODE VARCHAR2(100),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 9. TEST_CUSTOMER_ITEM_MAP — FKs → TEST_CUSTOMER + TEST_ITEM
        #    No sequence trigger (composite natural key, no single PK sequence)
        f"""CREATE TABLE {schema}.TEST_CUSTOMER_ITEM_MAP (
            CUST_ITEM_ID      NUMBER NOT NULL
                REFERENCES {schema}.TEST_CUSTOMER_ITEM_CODE(CUST_ITEM_ID),
            CUST_ITEM_DESC_ID NUMBER NOT NULL
                REFERENCES {schema}.TEST_CUSTOMER_ITEM_DESC(CUST_ITEM_DESC_ID),
            CONSTRAINT PK_CUST_ITEM_MAP PRIMARY KEY (CUST_ITEM_ID, CUST_ITEM_DESC_ID)
        )""",

        # 10. TEST_INVOICE — FKs → ACCOUNT, INVOICE_TYPE, LOCATION, REFERENCE
        f"""CREATE TABLE {schema}.TEST_INVOICE (
            DOC_NO          NUMBER PRIMARY KEY,
            INVOICE_DATETIME TIMESTAMP,
            ACCOUNT_ID      NUMBER
                REFERENCES {schema}.TEST_CUSTOMER_ACCOUNT(ACCOUNT_ID),
            INVOICE_TYPE_ID NUMBER
                REFERENCES {schema}.TEST_INVOICE_TYPE(INVOICE_TYPE_ID),
            LOCATION_ID     NUMBER
                REFERENCES {schema}.TEST_LOCATION(LOCATION_ID),
            CUST_REF_ID     NUMBER
                REFERENCES {schema}.TEST_CUSTOMER_REFERENCE(CUST_REF_ID),
            LORRY_NO        VARCHAR2(50),
            TOTAL_AMOUNT    NUMBER(15,2),

            CREATED_DATE TIMESTAMP,
            CREATED_BY   VARCHAR2(100),
            UPDATED_DATE TIMESTAMP,
            UPDATED_BY   VARCHAR2(100)
        )""",

        # 11. TEST_INVOICE_LINE — FKs → TEST_INVOICE + TEST_ITEM
        f"""CREATE TABLE {schema}.TEST_INVOICE_LINE (
            INVOICE_LINE_ID         NUMBER          PRIMARY KEY,
            DOC_NO                  NUMBER          NOT NULL,
            ITEM_ID                 NUMBER          NOT NULL,
            SALES_QUANTITY          NUMBER(12,2)    NOT NULL,
            RATE                    NUMBER(12,2)    NOT NULL,
            CUST_MTRL               VARCHAR2(100),
            TOOL_COST               NUMBER(12,2),
            PACKING                 NUMBER(12,2),
            EXCISE_PER              NUMBER(8,2),
            SALES_TAX_PER           NUMBER(8,2),
            SURCHARGE_SALES_TAX_PER NUMBER(8,2),
            ADDVAT_PER              NUMBER(12,2),
            ECESS_PER               NUMBER(8,2),
            SECESS_PER              NUMBER(8,2),
            ADDL_DUTY_PER           NUMBER(8,2),
            SALES_VALUE             NUMBER(12,2),
            EXCISE_TAX              NUMBER(12,2),
            ACCESSIBLE_AMOUNT       NUMBER(12,2),
            SALES_TAX_AMOUNT        NUMBER(12,2),
            CREATED_DATE            TIMESTAMP(6),
            CREATED_BY              VARCHAR2(100),
            UPDATED_DATE            TIMESTAMP(6),
            UPDATED_BY              VARCHAR2(100),
            FOREIGN KEY (DOC_NO)  REFERENCES {schema}.TEST_INVOICE(DOC_NO),
            FOREIGN KEY (ITEM_ID) REFERENCES {schema}.TEST_ITEM(ITEM_ID)
        )""",
    ]

    for ddl in ddl_statements:
        # Extract table name from first line for logging
        table_name = ddl.strip().split("\n")[0].split(".")[-1].split(" ")[0]
        try:
            _execute_ddl(engine, ddl)
            logger.info(f"  Created: {table_name}")
        except Exception as e:
            if "ORA-00955" in _oracle_error_text(e):
                object_types = _find_existing_objects(engine, schema, table_name)
                logger.error(
                    f"  Existing object(s) for {table_name}: "
                    f"{object_types or 'not visible in ALL_OBJECTS'}"
                )
            logger.error(f"  Create failed {table_name}: {e}")
            raise


# ============================================================
# MAIN LOADER
# ============================================================
class CompleteDynamicDataLoader:

    POPULATORS = {
        "TEST_ITEM":               ItemDataPopulator,
        "TEST_INVOICE_TYPE":       InvoiceTypeDataPopulator,
        "TEST_LOCATION":           LocationDataPopulator,
        "TEST_CUSTOMER_ITEM_DESC": CustomerItemDescDataPopulator,
        "TEST_CUSTOMER":           CustomerDataPopulator,
        "TEST_CUSTOMER_ACCOUNT":   AccountDataPopulator,
        "TEST_CUSTOMER_REFERENCE": CustomerReferenceDataPopulator,
        "TEST_CUSTOMER_ITEM_CODE": CustomerItemCodeDataPopulator,
        "TEST_CUSTOMER_ITEM_MAP":  CustomerItemMapDataPopulator,
        "TEST_INVOICE":            InvoiceDataPopulator,
        "TEST_INVOICE_LINE":       InvoiceLineDataPopulator,
    }

    def __init__(self, config_override=None, source_file_path=None):
        self.config = DB_CONFIG.copy()
        if config_override:
            self.config.update(config_override)
        self.source_file_path = source_file_path
        self.db_manager = None
        self.engine     = None
        self.source_df  = None
        self.results    = {}

    # ---------------------------------------------------------
    def setup_database(self):
        logger.info("=" * 60)
        logger.info("STEP 1: DATABASE SETUP")
        logger.info("=" * 60)
        self.db_manager = DatabaseManager(self.config)
        self.engine = self.db_manager.connect()
        drop_all_tables(self.engine, SCHEMA_NAME)
        create_all_tables(self.engine, SCHEMA_NAME)
        self.db_manager.setup_all_sequences_and_triggers()

    # ---------------------------------------------------------
    def load_source_data(self):
        logger.info("=" * 60)
        logger.info("STEP 2: LOAD SOURCE FILE")
        logger.info("=" * 60)

        # FIX A: resolve path — try config first, then uploads mount
        path = self.source_file_path or SOURCE_FILE["path"]
        if not os.path.exists(path):
            fallback = "/mnt/user-data/uploads/Plant_Sales__Data_Jan_to_March_2015.xlsx"
            if os.path.exists(fallback):
                path = fallback
                logger.info(f"Using uploads path: {path}")
            else:
                raise FileNotFoundError(
                    f"Source file not found at '{path}' or uploads mount. "
                    "Update SOURCE_FILE['path'] in config.py."
                )

        self.source_df = DataProcessor.load_source_data(path)

        if self.source_df.empty:
            raise ValueError("Source file loaded but is empty.")

        logger.info(f"Loaded {len(self.source_df)} rows from source.")

    # ---------------------------------------------------------
    def populate_data(self):
        logger.info("=" * 60)
        logger.info("STEP 3: POPULATE TABLES")
        logger.info("=" * 60)

        for table in POPULATION_SEQUENCE:
            populator = self.POPULATORS.get(table)
            if not populator:
                logger.warning(f"  No populator registered for: {table} — skipping")
                continue
            try:
                rows = populator.populate(self.source_df, self.engine)
                self.results[table] = rows
            except Exception as e:
                logger.error(f"  FAILED — {table}: {e}", exc_info=True)
                self.results[table] = -1

    # ---------------------------------------------------------
    def run(self):
        try:
            logger.info("=" * 60)
            logger.info(f"PIPELINE RUN ID: {RUN_ID}")
            logger.info("PLANT SALES FULL LOAD — STARTED")
            logger.info(f"Log file: {LOG_FILE_PATH}")
            logger.info("=" * 60)

            self.setup_database()
            self.load_source_data()
            self.populate_data()

            logger.info("=" * 60)
            logger.info("LOAD SUMMARY")
            logger.info("=" * 60)
            for tbl, rows in self.results.items():
                status = f"{rows} rows" if rows >= 0 else "FAILED"
                logger.info(f"  {tbl:<35} {status}")

            print_error_summary()
            logger.info("PLANT SALES FULL LOAD — COMPLETED")
            logger.info(f"PIPELINE RUN ID: {RUN_ID} COMPLETED")
            send_success_alert(EMAIL_ALERTS, RUN_ID, LOG_FILE_PATH, self.results, logger)

        except Exception as e:
            logger.error(f"CRITICAL ERROR: {e}", exc_info=True)
            send_failure_alert(EMAIL_ALERTS, RUN_ID, LOG_FILE_PATH, e, logger)
            sys.exit(1)

        finally:
            if self.db_manager:
                self.db_manager.close()


# ============================================================
# ENTRY POINT
# ============================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Plant Sales Full Load")
    parser.add_argument("--hostname")
    parser.add_argument("--username")
    parser.add_argument("--password")
    parser.add_argument("--port", type=int)
    parser.add_argument("--service-name")
    parser.add_argument("--source-file")
    parser.add_argument(
        "--test-email-alert",
        action="store_true",
        help="Send a test alert email and exit without running the load.",
    )
    parser.add_argument(
        "--test-email-status",
        choices=("success", "failure"),
        default="failure",
        help="Choose success or failure for --test-email-alert.",
    )
    args, _ = parser.parse_known_args()

    if args.test_email_alert:
        logger.info("Sending test email alert...")
        if args.test_email_status == "success":
            sent = send_success_alert(
                EMAIL_ALERTS,
                RUN_ID,
                LOG_FILE_PATH,
                {"TEST_EMAIL": 1},
                logger,
            )
        else:
            sent = send_failure_alert(
                EMAIL_ALERTS,
                RUN_ID,
                LOG_FILE_PATH,
                "Test failure email alert from Plant Sales pipeline.",
                logger,
            )
        sys.exit(0 if sent else 1)

    override = {}
    if args.hostname:     override["hostname"]     = args.hostname
    if args.username:     override["username"]     = args.username
    if args.password:     override["password"]     = args.password
    if args.port:         override["port"]         = args.port
    if args.service_name: override["service_name"] = args.service_name

    loader = CompleteDynamicDataLoader(override or None, args.source_file)
    loader.run()
    
