import logging
import sys
import warnings
from datetime import datetime
from pathlib import Path


def setup_logging(log_level="INFO", run_id=None):
    run_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    log_dir = Path(__file__).resolve().parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / f"data_load_{run_id}.log"

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    formatter = logging.Formatter(
        "%(asctime)s - %(levelname)s - run_id=%(run_id)s - %(message)s"
    )

    stream_handler = logging.StreamHandler(
        open(sys.stdout.fileno(), mode="w", encoding="utf-8", closefd=False)
    )
    stream_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(log_file, encoding="utf-8-sig")
    file_handler.setFormatter(formatter)

    run_filter = _RunIdFilter(run_id)
    stream_handler.addFilter(run_filter)
    file_handler.addFilter(run_filter)

    root_logger.addHandler(stream_handler)
    root_logger.addHandler(file_handler)

    logging.captureWarnings(True)
    warnings.simplefilter("default")

    return run_id, log_file


class _RunIdFilter(logging.Filter):
    def __init__(self, run_id):
        super().__init__()
        self.run_id = run_id

    def filter(self, record):
        record.run_id = self.run_id
        return True
