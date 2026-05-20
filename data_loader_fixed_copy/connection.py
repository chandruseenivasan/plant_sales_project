"""
Database Connection Manager  (FIXED v2)
========================================
Fix applied:
- _create_trigger() now uses sqlalchemy.DDL() instead of text() so that
    Oracle's :NEW / :OLD pseudo-record syntax is NOT parsed as SQLAlchemy
    bind parameters (which caused InvalidRequestError on every trigger).
- Everything else (sequence checks, safety flags, logging) is unchanged.
"""

import logging
from sqlalchemy import create_engine, text, DDL
from sqlalchemy.engine import URL

logger = logging.getLogger(__name__)


class DatabaseManager:

    def __init__(self, config):
        self.config = config
        self.engine = None

        from config import SEQUENCES, TRIGGERS, SCHEMA_NAME, SAFETY
        from history_config import HISTORY_TABLES, HISTORY_TRIGGERS
        self.sequences = SEQUENCES
        self.triggers  = TRIGGERS
        self.history_tables = HISTORY_TABLES
        self.history_triggers = HISTORY_TRIGGERS
        self.schema    = SCHEMA_NAME
        self.db_schema = SCHEMA_NAME.upper()
        self.safety    = SAFETY

    # ------------------------------------------------------------------ #
    #  CONNECTION                                                          #
    # ------------------------------------------------------------------ #

    def connect(self):
        c = self.config
        required = ["hostname", "username", "password", "port", "service_name"]
        missing = [key for key in required if not c.get(key)]
        if not self.schema:
            missing.append("schema_name")
        if missing:
            raise ValueError(
                "Missing database configuration values: "
                + ", ".join(missing)
                + ". Set the matching ORACLE_* variables in .env or the environment."
            )

        dsn = URL.create(
            "oracle+oracledb",
            username=c["username"],
            password=c["password"],
            host=c["hostname"],
            port=int(c["port"]),
            query={"service_name": c["service_name"]},
        )
        logger.info(
            f"Connecting: {c['username']}@{c['hostname']}:{c['port']}/{c['service_name']}"
        )

        # Try thick mode first; fall back silently to thin mode
        try:
            import oracledb
            oracledb.init_oracle_client()
        except Exception:
            pass

        self.engine = create_engine(dsn, echo=False)

        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM DUAL"))

        logger.info("[OK] Database connection successful")
        return self.engine

    # ------------------------------------------------------------------ #
    #  SEQUENCES                                                           #
    # ------------------------------------------------------------------ #

    def _sequence_exists(self, conn, seq_name):
        row = conn.execute(
            text(
                "SELECT COUNT(*) FROM ALL_SEQUENCES "
                "WHERE SEQUENCE_OWNER = :owner "
                "  AND SEQUENCE_NAME  = :name"
            ),
            {"owner": self.db_schema, "name": seq_name.upper()},
        ).scalar()
        return row > 0

    def _create_sequence(self, conn, seq_name, start_with=1, increment_by=1):
        if self._sequence_exists(conn, seq_name):
            logger.info(f"  [EXISTS] Sequence {seq_name}")
            return
        if not self.safety.get("create_sequences_if_missing", True):
            logger.warning(f"  [SKIP]   Sequence {seq_name} (disabled in SAFETY)")
            return
        ddl = (
            f"CREATE SEQUENCE {self.db_schema}.{seq_name} "
            f"START WITH {start_with} INCREMENT BY {increment_by} NOCACHE NOCYCLE"
        )
        try:
            conn.execute(text(ddl))
            conn.commit()
            logger.info(f"  [CREATED] Sequence {seq_name}")
        except Exception as exc:
            if "ORA-00955" in str(exc):
                conn.rollback()
                logger.info(f"  [EXISTS] Sequence {seq_name}")
                return
            raise

    # ------------------------------------------------------------------ #
    #  TRIGGERS                                                            #
    # ------------------------------------------------------------------ #

    def _table_exists(self, conn, table_name):
        row = conn.execute(
            text(
                "SELECT COUNT(*) FROM ALL_TABLES "
                "WHERE OWNER = :owner "
                "  AND TABLE_NAME = :name"
            ),
            {"owner": self.db_schema, "name": table_name.upper()},
        ).scalar()
        return row > 0

    def _table_columns(self, conn, table_name):
        rows = conn.execute(
            text(
                "SELECT COLUMN_NAME FROM ALL_TAB_COLUMNS "
                "WHERE OWNER = :owner "
                "  AND TABLE_NAME = :name"
            ),
            {"owner": self.db_schema, "name": table_name.upper()},
        ).fetchall()
        return {row[0].upper() for row in rows}

    def _trigger_exists(self, conn, trigger_name):
        row = conn.execute(
            text(
                "SELECT COUNT(*) FROM ALL_TRIGGERS "
                "WHERE OWNER        = :owner "
                "  AND TRIGGER_NAME = :name"
            ),
            {"owner": self.db_schema, "name": trigger_name.upper()},
        ).scalar()
        return row > 0

    def _create_trigger(self, conn, table_name, trigger_name, sequence_name, pk_col):
        """
        FIX: Use sqlalchemy.DDL() instead of text() so SQLAlchemy does NOT
        interpret Oracle's :NEW.COLUMN pseudo-record as a bind parameter.
        text() raises InvalidRequestError for any token starting with ':'.
        DDL() passes the string straight to the driver without bind parsing.

        CREATE OR REPLACE is idempotent - safe to run every time.
        """
        if not self.safety.get("create_triggers_if_missing", True):
            logger.warning(f"  [SKIP]   Trigger {trigger_name} (disabled in SAFETY)")
            return

        if not self._table_exists(conn, table_name):
            logger.warning(f"  [SKIP]   Trigger {trigger_name} - table {table_name} does not exist")
            return

        ddl_str = (
            f"CREATE OR REPLACE TRIGGER {self.db_schema}.{trigger_name}\n"
            f"BEFORE INSERT ON {self.db_schema}.{table_name}\n"
            f"FOR EACH ROW\n"
            f"BEGIN\n"
            f"  IF :NEW.{pk_col} IS NULL THEN\n"
            f"    SELECT {self.db_schema}.{sequence_name}.NEXTVAL\n"
            f"    INTO :NEW.{pk_col}\n"
            f"    FROM DUAL;\n"
            f"  END IF;\n"
            f"END;"
        )

        # DDL() skips bind-parameter parsing - :NEW is passed verbatim to Oracle
        conn.execute(DDL(ddl_str))
        conn.commit()
        logger.info(f"  [OK] Trigger {trigger_name} on {table_name}.{pk_col}")

    # ------------------------------------------------------------------ #
    #  HISTORY TABLES AND TRIGGERS                                         #
    # ------------------------------------------------------------------ #

    def _create_history_table(self, conn, table_name, ddl_template):
        if self._table_exists(conn, table_name):
            logger.info(f"  [EXISTS] History table {table_name}")
            return
        ddl_str = ddl_template.format(schema=self.db_schema)
        conn.execute(DDL(ddl_str))
        conn.commit()
        logger.info(f"  [CREATED] History table {table_name}")

    def _create_history_trigger(self, conn, trigger_name, ddl_template):
        ddl_str = ddl_template.format(schema=self.db_schema)
        conn.execute(DDL(ddl_str))
        conn.commit()
        logger.info(f"  [OK] History trigger {trigger_name}")

    def _log_history_trigger_status(self, conn):
        trigger_names = [name.upper() for name in self.history_triggers]
        if not trigger_names:
            return

        placeholders = ", ".join([f":name{i}" for i in range(len(trigger_names))])
        params = {f"name{i}": name for i, name in enumerate(trigger_names)}
        params["owner"] = self.db_schema

        rows = conn.execute(
            text(
                "SELECT TRIGGER_NAME, STATUS FROM ALL_TRIGGERS "
                f"WHERE OWNER = :owner AND TRIGGER_NAME IN ({placeholders}) "
                "ORDER BY TRIGGER_NAME"
            ),
            params,
        ).fetchall()

        found = {row[0].upper(): row[1] for row in rows}
        for trigger_name in trigger_names:
            status = found.get(trigger_name)
            if status:
                logger.info(f"  [STATUS] History trigger {trigger_name}: {status}")
            else:
                logger.warning(f"  [MISSING] History trigger {trigger_name} was not found in {self.db_schema}")

        err_rows = conn.execute(
            text(
                "SELECT NAME, LINE, POSITION, TEXT FROM ALL_ERRORS "
                "WHERE OWNER = :owner AND TYPE = 'TRIGGER' "
                f"AND NAME IN ({placeholders}) "
                "ORDER BY NAME, SEQUENCE"
            ),
            params,
        ).fetchall()

        for name, line, position, err_text in err_rows:
            logger.warning(
                f"  [TRIGGER ERROR] {name} line {line}, pos {position}: {err_text}"
            )

    def setup_history_tracking(self):
        logger.info("\n--- Setting up history tables ---")
        with self.engine.connect() as conn:
            for table_name, ddl_template in self.history_tables.items():
                try:
                    self._create_history_table(conn, table_name, ddl_template)
                except Exception as exc:
                    logger.warning(f"  [WARN] Could not create history table {table_name}: {exc}")

        logger.info("\n--- Setting up history triggers ---")
        with self.engine.connect() as conn:
            for trigger_name, ddl_template in self.history_triggers.items():
                try:
                    self._create_history_trigger(conn, trigger_name, ddl_template)
                except Exception as exc:
                    logger.warning(f"  [WARN] Could not create history trigger {trigger_name}: {exc}")
            self._log_history_trigger_status(conn)

    def _create_audit_columns_trigger(self, conn, table_name):
        if not self._table_exists(conn, table_name):
            return

        cols = self._table_columns(conn, table_name)
        has_created = {"CREATED_DATE", "CREATED_BY"}.issubset(cols)
        has_updated = {"UPDATED_DATE", "UPDATED_BY"}.issubset(cols)
        if not has_created and not has_updated:
            logger.info(f"  [SKIP]   Audit columns trigger for {table_name} - no audit columns")
            return

        trigger_name = f"TRG_{table_name}_AUDIT"
        insert_block = ""
        update_block = ""
        if has_created:
            insert_block = (
                "  IF INSERTING THEN\n"
                "    IF :NEW.CREATED_DATE IS NULL THEN\n"
                "      :NEW.CREATED_DATE := SYSTIMESTAMP;\n"
                "    END IF;\n"
                "    IF :NEW.CREATED_BY IS NULL THEN\n"
                "      :NEW.CREATED_BY := SYS_CONTEXT('USERENV','SESSION_USER');\n"
                "    END IF;\n"
                "  END IF;\n"
            )
        if has_updated:
            update_block = (
                "  IF UPDATING THEN\n"
                "    :NEW.UPDATED_DATE := SYSTIMESTAMP;\n"
                "    :NEW.UPDATED_BY := SYS_CONTEXT('USERENV','SESSION_USER');\n"
                "  END IF;\n"
            )

        ddl_str = (
            f"CREATE OR REPLACE TRIGGER {self.db_schema}.{trigger_name}\n"
            f"BEFORE INSERT OR UPDATE ON {self.db_schema}.{table_name}\n"
            "FOR EACH ROW\n"
            "BEGIN\n"
            f"{insert_block}"
            f"{update_block}"
            "END;"
        )
        conn.execute(DDL(ddl_str))
        conn.commit()
        logger.info(f"  [OK] Audit columns trigger {trigger_name}")

    def setup_audit_columns_triggers(self):
        logger.info("\n--- Setting up audit columns triggers ---")
        audit_tables = {
            params["table_name"]
            for params in self.triggers.values()
            if params.get("table_name")
        }
        audit_tables.update({"TEST_INVOICE", "TEST_CUSTOMER_ITEM_MAP"})

        with self.engine.connect() as conn:
            for table_name in sorted(audit_tables):
                try:
                    self._create_audit_columns_trigger(conn, table_name)
                except Exception as exc:
                    logger.warning(
                        f"  [WARN] Could not create audit columns trigger for {table_name}: {exc}"
                    )

    # ------------------------------------------------------------------ #
    #  SETUP ALL                                                           #
    # ------------------------------------------------------------------ #

    def setup_all_sequences_and_triggers(self):
        """
        Iterate through every entry in config.py SEQUENCES and TRIGGERS,
        create anything that is missing, skip anything that already exists.
        """
        logger.info("\n--- Setting up sequences ---")
        with self.engine.connect() as conn:
            for seq_name, params in self.sequences.items():
                try:
                    self._create_sequence(
                        conn,
                        seq_name,
                        start_with=params.get("start_with", 1),
                        increment_by=params.get("increment_by", 1),
                    )
                except Exception as exc:
                    logger.warning(f"  [WARN] Could not create sequence {seq_name}: {exc}")

        logger.info("\n--- Setting up triggers ---")
        with self.engine.connect() as conn:
            for table_name, params in self.triggers.items():
                try:
                    self._create_trigger(
                        conn,
                        table_name    = params["table_name"],
                        trigger_name  = params["trigger_name"],
                        sequence_name = params["sequence_name"],
                        pk_col        = params["primary_key"],
                    )
                except Exception as exc:
                    logger.warning(
                        f"  [WARN] Could not create trigger {params['trigger_name']}: {exc}"
                    )

        self.setup_history_tracking()
        self.setup_audit_columns_triggers()

        logger.info("[OK] Sequences and triggers setup complete\n")

    # ------------------------------------------------------------------ #
    #  CLEANUP                                                             #
    # ------------------------------------------------------------------ #

    def close(self):
        if self.engine:
            self.engine.dispose()
            logger.info("Database connection closed")
