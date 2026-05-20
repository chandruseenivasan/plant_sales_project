# Git Deployment Notes

This loader is ready to run from a Git deployment job by passing environment
variables instead of storing database secrets in the source code.

For local runs, create a `.env` file in this folder. The script loads it
automatically before reading environment variables.

## Required environment variables

Use the variables from `.env.example` as the deployment contract:

- `ORACLE_HOSTNAME`
- `ORACLE_USERNAME`
- `ORACLE_PASSWORD`
- `ORACLE_PORT`
- `ORACLE_SERVICE_NAME`
- `ORACLE_SCHEMA_NAME`
- `SOURCE_FILE_PATH`

## Email Alerts

To send an email when the pipeline succeeds or fails, configure these values
in the deployment environment or local `.env` file:

```text
EMAIL_ALERTS_ENABLED=true
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_SENDER_EMAIL=your-sender@gmail.com
SMTP_SENDER_PASSWORD=your-gmail-app-password
ALERT_RECIPIENT_EMAIL=chandruvpl1@gmail.com
```

For Gmail, use an app password for `SMTP_SENDER_PASSWORD`.
The email includes the run id, status/details, and the run log file as an
attachment.

Test failure email without running the load:

```powershell
python main_complete.py --test-email-alert
```

Test success email without running the load:

```powershell
python main_complete.py --test-email-alert --test-email-status success
```

## Run command

```powershell
python main_complete.py
```

Each run creates a new log file in `logs/`:

```text
logs/data_load_YYYYMMDD_HHMMSS.log
```

The source file can also be passed directly by the deployment job:

```powershell
python main_complete.py --source-file "C:\path\to\Plant Sales  Data Jan to March 2015.xlsx"
```

Database values can also be overridden through existing command-line flags:

```powershell
python main_complete.py --hostname "$env:ORACLE_HOSTNAME" --username "$env:ORACLE_USERNAME" --password "$env:ORACLE_PASSWORD" --service-name "$env:ORACLE_SERVICE_NAME"
```
