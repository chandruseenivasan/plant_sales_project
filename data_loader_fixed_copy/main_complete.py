import logging
import argparse

from config import (
    DB_CONFIG, SOURCE_FILE, SCHEMA_NAME, POPULATION_SEQUENCE,
    LOG_LEVEL, SAFETY, EMAIL_ALERTS
)

from connection import DatabaseManager
from email_alerts import send_pipeline_email_alert
from logging_config import setup_logging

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
)

logger = logging.getLogger(__name__)


# ============================================================================
# MAIN LOADER CLASS
# ============================================================================
class CompleteDynamicDataLoader:

    POPULATORS = {
        # MASTER TABLES
        'TEST_ITEM':               ItemDataPopulator,
        'TEST_INVOICE_TYPE':       InvoiceTypeDataPopulator,
        'TEST_LOCATION':           LocationDataPopulator,
        'TEST_CUSTOMER_ITEM_DESC': CustomerItemDescDataPopulator,

        # CUSTOMER HIERARCHY
        'TEST_CUSTOMER':           CustomerDataPopulator,
        'TEST_CUSTOMER_ACCOUNT':   AccountDataPopulator,
        'TEST_CUSTOMER_REFERENCE': CustomerReferenceDataPopulator,

        # ITEM MAPPING
        'TEST_CUSTOMER_ITEM_CODE': CustomerItemCodeDataPopulator,
        'TEST_CUSTOMER_ITEM_MAP':  CustomerItemMapDataPopulator,

        # TRANSACTIONAL
        'TEST_INVOICE':            InvoiceDataPopulator,
        'TEST_INVOICE_LINE':       InvoiceLineDataPopulator,
    }

    def __init__(self, config_override=None, source_path=None, source_sheet_name=None, run_id=None, log_file=None):
        self.config = DB_CONFIG.copy()
        if config_override:
            self.config.update(config_override)

        self.db_manager = None
        self.engine     = None
        self.source_df  = None
        self.results    = {}
        self.source_path = source_path or SOURCE_FILE['path']
        self.source_sheet_name = SOURCE_FILE['sheet_name'] if source_sheet_name is None else source_sheet_name
        self.run_id = run_id
        self.log_file = log_file

    # ============================================================================
    # STEP 1: DATABASE SETUP
    # ============================================================================
    def setup_database(self):
        logger.info("\n" + "=" * 70)
        logger.info("STEP 1: DATABASE SETUP")
        logger.info("=" * 70)

        self.db_manager = DatabaseManager(self.config)
        self.engine     = self.db_manager.connect()

        self.db_manager.setup_all_sequences_and_triggers()

    # ============================================================================
    # STEP 2: LOAD SOURCE DATA
    # ============================================================================
    def load_source_data(self):
        logger.info("\n" + "=" * 70)
        logger.info("STEP 2: LOAD SOURCE DATA")
        logger.info("=" * 70)

        self.source_df = DataProcessor.load_source_data(self.source_path, self.source_sheet_name)

        if self.source_df.empty:
            raise ValueError("Source file is empty!")

        logger.info(f"Columns found: {list(self.source_df.columns)}")

    # ============================================================================
    # STEP 3: POPULATE DATA  (incremental - inserts new, updates changed)
    # ============================================================================
    def populate_data(self):
        logger.info("\n" + "=" * 70)
        logger.info("STEP 3: DATA POPULATION  (incremental load)")
        logger.info("=" * 70)

        for table_name in POPULATION_SEQUENCE:

            if table_name not in self.POPULATORS:
                raise ValueError(f"No populator defined for {table_name}")

            try:
                logger.info(f"\n--- Processing {table_name} ---")

                populator = self.POPULATORS[table_name]
                rows = populator.populate(self.source_df, self.engine)

                self.results[table_name] = rows

            except Exception as e:
                logger.error(f"[FAIL] {table_name}: {e}")
                raise   # stop on first failure - no silent errors

    # ============================================================================
    # SUMMARY
    # ============================================================================
    def print_summary(self):
        logger.info("\n" + "=" * 70)
        logger.info("LOAD SUMMARY")
        logger.info("=" * 70)

        total = 0
        for table, rows in self.results.items():
            status = "[OK]" if rows > 0 else "[NO-OP]"
            logger.info(f"{status} {table:<40} {rows} rows affected")
            total += rows

        logger.info("-" * 70)
        logger.info(f"TOTAL ROWS AFFECTED: {total}")

    # ============================================================================
    # CLEANUP
    # ============================================================================
    def cleanup(self):
        if self.db_manager:
            self.db_manager.close()

    # ============================================================================
    # RUN
    # ============================================================================
    def run(self):
        try:
            logger.info("\n" + "#" * 70)
            logger.info("# INCREMENTAL DATA LOAD STARTED")
            logger.info("#" * 70)

            self.setup_database()
            self.load_source_data()
            self.populate_data()
            self.print_summary()

            logger.info("\n[OK] LOAD COMPLETED SUCCESSFULLY")
            total_rows = sum(int(rows or 0) for rows in self.results.values())
            self._send_email_alert(
                "success",
                f"Pipeline completed successfully. Total rows affected: {total_rows}.",
            )

        except Exception as e:
            logger.error(f"\n[CRITICAL ERROR] {e}")
            self._send_email_alert("failure", str(e))
            raise

        finally:
            self.cleanup()

    def _send_email_alert(self, status, details):
        try:
            send_pipeline_email_alert(
                EMAIL_ALERTS,
                run_id=self.run_id,
                status=status,
                details=details,
                log_file=self.log_file,
                results=self.results,
                source_path=self.source_path,
                source_sheet_name=self.source_sheet_name,
            )
        except Exception as email_error:
            logger.error(f"[EMAIL ALERT ERROR] {email_error}")


# ============================================================================
# ENTRY POINT
# ============================================================================
if __name__ == '__main__':

    parser = argparse.ArgumentParser(description="Incremental data loader")

    parser.add_argument('--hostname')
    parser.add_argument('--username')
    parser.add_argument('--password')
    parser.add_argument('--port', type=int)
    parser.add_argument('--service-name')
    parser.add_argument('--source-file', help="Path to the Excel file to load")
    parser.add_argument('--source-sheet-name', help="Excel sheet name or zero-based sheet index")
    parser.add_argument('--test-email-alert', action='store_true', help="Send a test pipeline email alert and exit")
    parser.add_argument('--test-email-status', choices=['success', 'failure'], default='success')

    args, _ = parser.parse_known_args()
    run_id, log_file = setup_logging(LOG_LEVEL)
    logger.info("Pipeline run id: %s", run_id)

    source_sheet_name = args.source_sheet_name
    if source_sheet_name is not None:
        try:
            source_sheet_name = int(source_sheet_name)
        except ValueError:
            pass

    if args.test_email_alert:
        send_pipeline_email_alert(
            EMAIL_ALERTS,
            run_id=run_id,
            status=args.test_email_status,
            details="Test email alert requested from main_complete.py.",
            log_file=log_file,
        )
        raise SystemExit(0)

    config_override = {}

    if args.hostname:     config_override['hostname']     = args.hostname
    if args.username:     config_override['username']     = args.username
    if args.password:     config_override['password']     = args.password
    if args.port:         config_override['port']         = args.port
    if args.service_name: config_override['service_name'] = args.service_name

    loader = CompleteDynamicDataLoader(
        config_override if config_override else None,
        source_path=args.source_file,
        source_sheet_name=source_sheet_name,
        run_id=run_id,
        log_file=log_file,
    )

    loader.run()
