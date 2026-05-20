"""
connection.py
=============
Creates and closes the Oracle database connection used by the OLAP pipeline.
"""

import logging

from sqlalchemy import URL, create_engine, text


logger = logging.getLogger(__name__)


class DatabaseManager:
    def __init__(self, config: dict):
        self.config = config
        self.engine = None

    def connect(self):
        cfg = self.config
        dsn = URL.create(
            "oracle+oracledb",
            username=cfg["username"],
            password=cfg["password"],
            host=cfg["hostname"],
            port=cfg["port"],
            query={"service_name": cfg["service_name"]},
        )

        logger.info(
            "Connecting to Oracle: %s:%s/%s",
            cfg["hostname"],
            cfg["port"],
            cfg["service_name"],
        )

        self.engine = create_engine(dsn, echo=False, pool_pre_ping=True)

        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM DUAL"))

        logger.info("[OK] Database connection established")
        return self.engine

    def close(self):
        if self.engine:
            self.engine.dispose()
            logger.info("[OK] Database connection closed")
