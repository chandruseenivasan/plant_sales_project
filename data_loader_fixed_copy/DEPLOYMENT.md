# Plant Sales Data Loader Deployment

This folder is self-contained. Run all commands from:

```powershell
C:\Users\Tom\Downloads\plant_sales_git\data_loader_fixed_copy
```

## 1. Configure environment

Copy `.env.example` to `.env` and set the deployment values. `.env` is ignored by git.

Required database values:

```text
ORACLE_HOSTNAME
ORACLE_USERNAME
ORACLE_PASSWORD
ORACLE_PORT
ORACLE_SERVICE_NAME
ORACLE_SCHEMA_NAME
```

Source Excel values:

```text
SOURCE_FILE_PATH
SOURCE_SHEET_NAME
```

Email alert values:

```text
EMAIL_ALERTS_ENABLED
SMTP_HOST
SMTP_PORT
SMTP_USE_TLS
SMTP_SENDER_EMAIL
SMTP_SENDER_PASSWORD
ALERT_RECIPIENT_EMAIL
```

For Gmail SMTP, use a Gmail app password in `SMTP_SENDER_PASSWORD`.

## 2. Install dependencies

```powershell
pip install -r requirements.txt
```

## 3. Test email alerts

```powershell
python .\main_complete.py --test-email-alert --test-email-status success
python .\main_complete.py --test-email-alert --test-email-status failure
```

When configured correctly, the script logs:

```text
SUCCEEDED email alert sent to chandruvpl1@gmail.com
```

or:

```text
FAILED email alert sent to chandruvpl1@gmail.com
```

## 4. Run the pipeline

```powershell
python .\main_complete.py
```

Optional overrides:

```powershell
python .\main_complete.py --source-file "C:\path\to\file.xlsx" --source-sheet-name 0
```

The script sends a success email when the run completes. If the run fails, it sends a failure email with the error details.

## Logs

Each run creates a dedicated log file:

```text
logs/data_load_YYYYMMDD_HHMMSS.log
```

The log includes a pipeline run id, captures Python warnings, and is attached to success and failure email alerts when email alerts are enabled.
