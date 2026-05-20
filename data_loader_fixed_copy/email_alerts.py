import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path
from datetime import datetime


logger = logging.getLogger(__name__)


def _format_results(results):
    if not results:
        return ["No table-level results were recorded."]

    width = max(len(str(table)) for table in results)
    lines = []
    total = 0
    for table, rows in results.items():
        rows = int(rows or 0)
        total += rows
        state = "OK" if rows > 0 else "NO-OP"
        lines.append(f"{state:<5} {table:<{width}}  {rows:>6} rows affected")
    lines.append("-" * (width + 24))
    lines.append(f"{'TOTAL':<{width + 6}} {total:>6} rows affected")
    return lines


def send_pipeline_email_alert(
    email_config,
    run_id,
    status,
    details="",
    log_file=None,
    results=None,
    source_path=None,
    source_sheet_name=None,
):
    if not email_config.get("enabled"):
        logger.info("Email alerts are disabled")
        return False

    required = [
        "smtp_host",
        "smtp_port",
        "sender_email",
        "sender_password",
        "recipient_email",
    ]
    missing = [key for key in required if not email_config.get(key)]
    if missing:
        raise ValueError(
            "Missing email alert configuration values: "
            + ", ".join(missing)
            + ". Set the matching SMTP/ALERT variables in .env or the environment."
        )

    status_map = {
        "success": "SUCCEEDED",
        "succeeded": "SUCCEEDED",
        "failure": "FAILED",
        "failed": "FAILED",
    }
    normalized_status = status_map.get(str(status).lower(), str(status).upper())
    is_success = normalized_status == "SUCCEEDED"
    subject_status = "SUCCESS" if is_success else "FAILED"

    message = EmailMessage()
    message["From"] = email_config["sender_email"]
    message["To"] = email_config["recipient_email"]
    message["Subject"] = f"[{subject_status}] Plant Sales Incremental Load - {run_id}"

    body_lines = [
        "Plant Sales Incremental Load",
        "",
        f"Status        : {normalized_status}",
        f"Run ID        : {run_id}",
        f"Run Time      : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    if source_path:
        body_lines.append(f"Source File   : {source_path}")
    if source_sheet_name is not None:
        body_lines.append(f"Source Sheet  : {source_sheet_name}")
    if log_file:
        body_lines.append(f"Log File      : {log_file}")

    body_lines.extend(
        [
            "",
            "Summary:",
            *_format_results(results),
            "",
            "Details:",
            details or "No additional details.",
            "",
            "The full pipeline log is attached when available.",
        ]
    )

    message.set_content(
        "\n".join(body_lines)
    )

    if log_file:
        path = Path(log_file)
        if path.exists():
            message.add_attachment(
                path.read_bytes(),
                maintype="text",
                subtype="plain",
                filename=path.name,
            )

    with smtplib.SMTP(email_config["smtp_host"], int(email_config["smtp_port"])) as smtp:
        if email_config.get("smtp_use_tls", True):
            smtp.starttls()
        smtp.login(email_config["sender_email"], email_config["sender_password"])
        smtp.send_message(message)

    logger.info(
        "%s email alert sent to %s",
        normalized_status,
        email_config["recipient_email"],
    )
    return True
