"""
Email alerts for the plant sales loader.
"""

import os
import smtplib
from email.message import EmailMessage


def send_pipeline_alert(
    email_config,
    run_id,
    log_file_path,
    status,
    logger,
    details=None,
):
    if not email_config.get("enabled"):
        logger.info("Email alert skipped: EMAIL_ALERTS_ENABLED is not true.")
        return False

    required = ("smtp_host", "smtp_port", "sender", "password", "recipient")
    missing = [key for key in required if not email_config.get(key)]
    if missing:
        logger.warning(
            "Email alert skipped: missing email configuration: "
            + ", ".join(missing)
        )
        return False

    status_label = status.upper()
    message = EmailMessage()
    message["From"] = email_config["sender"]
    message["To"] = email_config["recipient"]
    message["Subject"] = f"Plant Sales Pipeline {status_label} - Run {run_id}"

    body = [
        f"Plant Sales pipeline {status.lower()}.",
        "",
        f"Run ID: {run_id}",
        f"Log file: {log_file_path}",
    ]
    if details:
        body.extend(["", "Details:", str(details)])

    message.set_content(
        "\n".join(body)
    )

    if log_file_path and os.path.exists(log_file_path):
        with open(log_file_path, "rb") as log_file:
            message.add_attachment(
                log_file.read(),
                maintype="text",
                subtype="plain",
                filename=os.path.basename(log_file_path),
            )
    else:
        logger.warning(f"Email alert log attachment not found: {log_file_path}")

    try:
        with smtplib.SMTP(email_config["smtp_host"], email_config["smtp_port"], timeout=30) as server:
            if email_config.get("use_tls"):
                server.starttls()
            server.login(email_config["sender"], email_config["password"])
            server.send_message(message)
        logger.info(
            f"{status_label} email alert sent to {email_config['recipient']}"
        )
        return True
    except Exception as exc:
        logger.error(f"{status_label} email alert failed: {exc}", exc_info=True)
        return False


def send_failure_alert(email_config, run_id, log_file_path, error_text, logger):
    return send_pipeline_alert(
        email_config,
        run_id,
        log_file_path,
        "failed",
        logger,
        details=error_text,
    )


def send_success_alert(email_config, run_id, log_file_path, results, logger):
    summary_lines = []
    for table, rows in results.items():
        status = f"{rows} rows" if rows >= 0 else "FAILED"
        summary_lines.append(f"{table}: {status}")

    return send_pipeline_alert(
        email_config,
        run_id,
        log_file_path,
        "succeeded",
        logger,
        details="\n".join(summary_lines) if summary_lines else "No table results.",
    )
