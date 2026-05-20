"""
connection.py
=============
Handles Oracle DB connection via SQLAlchemy + oracledb,
and sets up sequences / PK-triggers for all tables.

KEY FIX: All trigger DDL is executed via raw_connection().cursor().execute()
instead of SQLAlchemy text(), because SQLAlchemy treats :NEW and :OLD as
bind parameters and raises InvalidRequestError.
"""

import logging
from sqlalchemy.engine import URL
from sqlalchemy import create_engine, text

from config import SEQUENCES, TRIGGERS, SCHEMA_NAME, SAFETY

logger = logging.getLogger(__name__)


class DatabaseManager:

    def __init__(self, config: dict):
        self.config = config
        self.engine = None

    # ------------------------------------------------------------------ #
    # CONNECTION                                                           #
    # ------------------------------------------------------------------ #
    def connect(self):
        cfg = self.config
        missing = [
            key for key in ("hostname", "username", "password", "service_name")
            if not cfg.get(key)
        ]
        if missing:
            raise ValueError(
                "Missing database configuration: "
                + ", ".join(missing)
                + ". Set ORACLE_HOSTNAME, ORACLE_USERNAME, ORACLE_PASSWORD, "
                  "and ORACLE_SERVICE_NAME in the deployment environment."
            )

        dsn = URL.create(
            "oracle+oracledb",
            username=cfg["username"],
            password=cfg["password"],
            host=cfg["hostname"],
            port=cfg["port"],
            query={"service_name": cfg["service_name"]},
        )
        logger.info(
            f"Connecting to Oracle: {cfg['hostname']}:{cfg['port']}/{cfg['service_name']}"
        )
        self.engine = create_engine(dsn, echo=False)
        # smoke-test
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM DUAL"))
        logger.info("[OK] Database connection established")
        return self.engine

    # ------------------------------------------------------------------ #
    # RAW DDL EXECUTOR  (bypasses SQLAlchemy bind-param parsing)          #
    # Use this for any DDL that contains :NEW / :OLD / :colname literals. #
    # ------------------------------------------------------------------ #
    def _exec_raw(self, ddl: str):
        """Execute DDL using a raw DBAPI cursor — skips SQLAlchemy parsing."""
        raw_conn = self.engine.raw_connection()
        try:
            cursor = raw_conn.cursor()
            cursor.execute(ddl)
            raw_conn.commit()
            cursor.close()
        finally:
            raw_conn.close()

    # ------------------------------------------------------------------ #
    # SEQUENCES                                                            #
    # ------------------------------------------------------------------ #
    def _sequence_exists(self, seq_name: str) -> bool:
        with self.engine.connect() as conn:
            r = conn.execute(
                text("SELECT COUNT(*) FROM user_sequences WHERE sequence_name = :s"),
                {"s": seq_name.upper()},
            )
            return r.scalar() > 0

    def _create_or_recreate_sequence(self, seq_name: str, cfg: dict):
        exists = self._sequence_exists(seq_name)

        if exists and SAFETY.get("drop_existing_sequences"):
            with self.engine.connect() as conn:
                conn.execute(text(f"DROP SEQUENCE {SCHEMA_NAME}.{seq_name}"))
                conn.commit()
            logger.info(f"  [DROPPED]  sequence {seq_name}")
            exists = False

        if not exists:
            ddl = (
                f"CREATE SEQUENCE {SCHEMA_NAME}.{seq_name} "
                f"START WITH {cfg['start_with']} "
                f"INCREMENT BY {cfg['increment_by']} "
                f"NOCACHE NOCYCLE"
            )
            with self.engine.connect() as conn:
                conn.execute(text(ddl))
                conn.commit()
            logger.info(f"  [CREATED]  sequence {seq_name}")
        else:
            logger.info(f"  [EXISTS]   sequence {seq_name}")

    # ------------------------------------------------------------------ #
    # PK TRIGGERS  — executed via raw cursor to avoid :NEW/:OLD clash     #
    # ------------------------------------------------------------------ #
    def _trigger_exists(self, trigger_name: str) -> bool:
        with self.engine.connect() as conn:
            r = conn.execute(
                text("SELECT COUNT(*) FROM user_triggers WHERE trigger_name = :t"),
                {"t": trigger_name.upper()},
            )
            return r.scalar() > 0

    def _create_or_replace_pk_trigger(self, tbl_cfg: dict):
        trig_name = tbl_cfg["trigger_name"]
        table     = tbl_cfg["table_name"]
        seq       = tbl_cfg["sequence_name"]
        pk        = tbl_cfg["primary_key"]

        if self._trigger_exists(trig_name) and SAFETY.get("drop_existing_triggers"):
            with self.engine.connect() as conn:
                conn.execute(text(f"DROP TRIGGER {SCHEMA_NAME}.{trig_name}"))
                conn.commit()
            logger.info(f"  [DROPPED]  trigger {trig_name}")

        # Raw cursor — SQLAlchemy must NOT parse this DDL (contains :NEW)
        ddl = (
            f"CREATE OR REPLACE TRIGGER {SCHEMA_NAME}.{trig_name}\n"
            f"BEFORE INSERT ON {SCHEMA_NAME}.{table}\n"
            f"FOR EACH ROW\n"
            f"BEGIN\n"
            f"    IF :NEW.{pk} IS NULL THEN\n"
            f"        SELECT {SCHEMA_NAME}.{seq}.NEXTVAL INTO :NEW.{pk} FROM DUAL;\n"
            f"    END IF;\n"
            f"END;"
        )
        self._exec_raw(ddl)
        logger.info(f"  [CREATED]  trigger {trig_name}")


    # ------------------------------------------------------------------ #
    # AUDIT TRIGGERS  (CREATED/UPDATED stamps + user)                     #
    # ------------------------------------------------------------------ #
    AUDIT_TRIGGERS = {
        'TEST_CUSTOMER':          'TRG_TC_AUDIT',
        'TEST_ITEM':              'TRG_TI_AUDIT',
        'TEST_CUSTOMER_ACCOUNT':  'TRG_TCA_AUDIT',
        'TEST_CUSTOMER_REFERENCE':'TRG_TCR_AUDIT',
        'TEST_CUSTOMER_ITEM_CODE':'TRG_TCIC_AUDIT',
        'TEST_CUSTOMER_ITEM_DESC':'TRG_TCID_AUDIT',
        'TEST_INVOICE_TYPE':      'TRG_TIT_AUDIT',
        'TEST_LOCATION':          'TRG_TL_AUDIT',
        'TEST_INVOICE':           'TRG_TI2_AUDIT',
        'TEST_INVOICE_LINE':      'TRG_TIL_AUDIT',
    }

    def _create_audit_trigger(self, table: str, trig_name: str):
        ddl = (
            f"CREATE OR REPLACE TRIGGER {SCHEMA_NAME}.{trig_name}\n"
            f"BEFORE INSERT OR UPDATE ON {SCHEMA_NAME}.{table}\n"
            f"FOR EACH ROW\n"
            f"BEGIN\n"
            f"    IF INSERTING THEN\n"
            f"        :NEW.CREATED_DATE := SYSTIMESTAMP;\n"
            f"        IF :NEW.CREATED_BY IS NULL THEN\n"
            f"            :NEW.CREATED_BY := NVL(SYS_CONTEXT(\'USERENV\',\'CLIENT_IDENTIFIER\'),\n"
            f"                                  SYS_CONTEXT(\'USERENV\',\'SESSION_USER\'));\n"
            f"        END IF;\n"
            f"    END IF;\n"
            f"    IF UPDATING THEN\n"
            f"        :NEW.UPDATED_DATE := SYSTIMESTAMP;\n"
            f"        :NEW.UPDATED_BY := NVL(SYS_CONTEXT(\'USERENV\',\'CLIENT_IDENTIFIER\'),\n"
            f"                              SYS_CONTEXT(\'USERENV\',\'SESSION_USER\'));\n"
            f"    END IF;\n"
            f"END;"
        )
        self._exec_raw(ddl)
        logger.info(f"  [CREATED]  audit trigger {trig_name}")

    def setup_audit_triggers(self):
        logger.info("\n--- Setting up audit triggers ---")
        for table, trig_name in self.AUDIT_TRIGGERS.items():
            try:
                self._create_audit_trigger(table, trig_name)
            except Exception as e:
                logger.error(f"  [FAIL] audit trigger {trig_name}: {e}")

    # ------------------------------------------------------------------ #
    # ORCHESTRATE                                                          #
    # ------------------------------------------------------------------ #
    def setup_all_sequences_and_triggers(self):
        logger.info("\n--- Setting up sequences ---")
        for seq_name, cfg in SEQUENCES.items():
            try:
                self._create_or_recreate_sequence(seq_name, cfg)
            except Exception as e:
                logger.error(f"  [FAIL] sequence {seq_name}: {e}")
                if not SAFETY.get("create_sequences_if_missing"):
                    raise

        logger.info("\n--- Setting up PK triggers ---")
        for key, tbl_cfg in TRIGGERS.items():
            try:
                self._create_or_replace_pk_trigger(tbl_cfg)
            except Exception as e:
                logger.error(f"  [FAIL] trigger for {key}: {e}")
                if not SAFETY.get("create_triggers_if_missing"):
                    raise

        self.setup_audit_triggers()

    # ------------------------------------------------------------------ #
    # CLOSE                                                                #
    # ------------------------------------------------------------------ #
    def close(self):
        if self.engine:
            self.engine.dispose()
            logger.info("[OK] Database connection closed")
