"""
olap_pipeline.py
================
Runs the OLAP stored procedure load in dependency order.

Usage:
    python olap_pipeline.py
"""

import argparse
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Iterable

from sqlalchemy import text

from config import OLAP_LOAD_PROCEDURES, get_db_config, get_schema_name
from connection import DatabaseManager


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / f"olap_pipeline_{datetime.now():%Y%m%d_%H%M%S}.log"


def setup_logging() -> None:
    LOG_DIR.mkdir(exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8"),
        ],
        force=True,
    )

logger = logging.getLogger(__name__)

IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_$#]*$")


def validate_identifier(value: str, label: str) -> str:
    identifier = value.strip().upper()
    if not IDENTIFIER_RE.fullmatch(identifier):
        raise ValueError(f"Invalid Oracle {label}: {value!r}")
    return identifier


class OlapPipeline:
    def __init__(self, db: DatabaseManager, schema_name: str):
        self.db = db
        self.schema_name = schema_name

    def _qualified_name(self, object_name: str) -> str:
        schema = validate_identifier(self.schema_name, "schema name")
        name = validate_identifier(object_name, "object name")
        return f"{schema}.{name}"

    def _object_status(self, object_name: str) -> str | None:
        with self.db.engine.connect() as conn:
            return conn.execute(
                text(
                    """
                    SELECT status
                    FROM user_objects
                    WHERE object_name = :object_name
                      AND object_type = 'PROCEDURE'
                    """
                ),
                {"object_name": object_name.upper()},
            ).scalar()

    def _compile_procedure(self, procedure_name: str) -> None:
        with self.db.engine.connect() as conn:
            conn.execute(
                text(f"ALTER PROCEDURE {self._qualified_name(procedure_name)} COMPILE")
            )
            conn.commit()

    def _procedure_errors(self, procedure_name: str) -> list[str]:
        with self.db.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT line, position, text
                    FROM user_errors
                    WHERE name = :procedure_name
                    ORDER BY sequence
                    """
                ),
                {"procedure_name": procedure_name.upper()},
            ).fetchall()

        return [
            f"line {row.line}, position {row.position}: {row.text.strip()}"
            for row in rows
        ]

    def validate_procedures(self, procedures: Iterable[dict]) -> None:
        missing = []
        invalid = []

        logger.info("--- Validating OLAP stored procedures ---")
        for procedure in procedures:
            procedure_name = procedure["name"].upper()
            status = self._object_status(procedure_name)

            if status is None:
                missing.append(procedure_name)
                logger.error("  [MISSING] %s", procedure_name)
            elif status != "VALID":
                try:
                    self._compile_procedure(procedure_name)
                    status = self._object_status(procedure_name)
                except Exception as exc:
                    logger.error("  [COMPILE FAIL] %s: %s", procedure_name, exc)

            if status not in (None, "VALID"):
                invalid.append(procedure_name)
                logger.error("  [INVALID] %s", procedure_name)
                errors = self._procedure_errors(procedure_name)
                if not errors:
                    logger.error("            No USER_ERRORS rows returned by Oracle.")
                for error in errors:
                    logger.error("            %s", error)
            elif status == "VALID":
                logger.info("  [OK]      %s", procedure_name)

        if missing or invalid:
            details = []
            if missing:
                details.append(f"missing: {', '.join(missing)}")
            if invalid:
                details.append(f"invalid: {', '.join(invalid)}")
            raise RuntimeError(f"Stored procedure validation failed ({'; '.join(details)})")

    def _table_count(self, table_name: str) -> int:
        with self.db.engine.connect() as conn:
            return conn.execute(
                text(f"SELECT COUNT(*) FROM {self._qualified_name(table_name)}")
            ).scalar_one()

    def run_procedure(self, procedure_name: str) -> None:
        call_sql = text(f"BEGIN {self._qualified_name(procedure_name)}; END;")
        with self.db.engine.begin() as conn:
            conn.execute(call_sql)

    def run(self, procedures: Iterable[dict], validate: bool = True) -> None:
        procedures = list(procedures)

        if validate:
            self.validate_procedures(procedures)

        logger.info("--- Running OLAP load pipeline ---")
        for index, procedure in enumerate(procedures, start=1):
            procedure_name = procedure["name"].upper()
            target_table = procedure.get("target_table", "").upper()

            logger.info("[%s/%s] Running %s", index, len(procedures), procedure_name)
            self.run_procedure(procedure_name)

            if target_table:
                count = self._table_count(target_table)
                logger.info("      %s rows: %s", target_table, count)

        logger.info("[OK] OLAP load pipeline completed")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run OLAP stored procedure pipeline.")
    parser.add_argument(
        "--skip-validation",
        action="store_true",
        help="Run procedures without checking USER_OBJECTS/USER_ERRORS first.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    setup_logging()
    db = None

    try:
        db_config = get_db_config()
        db = DatabaseManager(db_config)
        db.connect()
        pipeline = OlapPipeline(db, get_schema_name(db_config))
        pipeline.run(OLAP_LOAD_PROCEDURES, validate=not args.skip_validation)
        return 0
    except Exception:
        logger.exception("[FAIL] OLAP load pipeline failed")
        return 1
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    sys.exit(main())
