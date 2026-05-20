"""
Logging configuration for the plant sales loader.
"""

import logging
import os
import sys
from datetime import datetime


def configure_logging(log_level: str, base_dir: str):
    log_dir = os.path.join(base_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file_path = os.path.join(log_dir, f"data_load_{run_id}.log")

    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file_path, mode="w", encoding="utf-8"),
        ],
        force=True,
    )
    logging.captureWarnings(True)

    return logging.getLogger(__name__), log_file_path, run_id
