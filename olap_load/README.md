# OLAP Load Pipeline

Runs the Oracle OLAP stored procedure load in dependency order.

## Setup

1. Create and activate a Python virtual environment.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and fill in the Oracle connection values.
4. Load the environment variables before running the pipeline.

In PowerShell:

```powershell
$env:OLAP_DB_HOST="your-oracle-host.example.com"
$env:OLAP_DB_PORT="1521"
$env:OLAP_DB_SERVICE_NAME="ORCL"
$env:OLAP_DB_USER="your_username"
$env:OLAP_DB_PASSWORD="your_password"
$env:OLAP_DB_SCHEMA="YOUR_SCHEMA"
```

## Run

```powershell
python olap_pipeline.py
```

To skip procedure validation:

```powershell
python olap_pipeline.py --skip-validation
```

## Git Notes

Do not commit `.env`, log files, or Python cache files. They are excluded by
`.gitignore`. If credentials were previously committed, rotate the database
password before publishing the repository.
