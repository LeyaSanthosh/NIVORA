# NIVORA - Winter Wellness

NIVORA is a responsive winter wellness and medicine organisation app built with Python, Flask, HTML, CSS and JavaScript. It helps users organise their own medicine details, expiry dates, reminders, daily wellness habits and emergency contacts. Data can be stored locally with SQLite or in Amazon DynamoDB using Boto3.

NIVORA provides general organisation and information only. It does not diagnose conditions or recommend medicines, treatments, prescriptions or dosages.

## Features

- Add, view, edit and delete medicines with personal prescribed schedules and notes
- Expiry tracking for expired, expiring soon, valid and missing expiry dates
- Personal reminders with daily, weekday or weekend repeats
- Optional browser notifications while the browser is open and permission is granted
- Daily winter wellness checklist with saved progress
- Filterable general winter wellness tips
- Emergency contacts and India emergency number 112
- Dashboard counts and Local SQLite / AWS DynamoDB status
- SQLite or DynamoDB storage for medicine, reminder, daily checklist and emergency contact records

## Requirements

- Python 3.10 or later
- Windows PowerShell instructions are below; the app can also run on other platforms with Python and pip

## Install and run with SQLite

From the project directory in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
$env:NIVORA_STORAGE = "sqlite"
python app.py
```

Open <http://127.0.0.1:5000>. SQLite is the local development mode. By default, records are stored in `nivora.db` beside `app.py`; existing database contents are retained. Set `SQLITE_DB_PATH` to use a different file.

If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal, then activate the environment again.

The app binds to `127.0.0.1` by default and starts with Flask debug mode off. To change the host, port or debug setting, set `FLASK_HOST`, `FLASK_PORT` or `FLASK_DEBUG` before starting the app. Do not enable debug mode on a public or production server. Flask uses a random in-memory secret key when `FLASK_SECRET_KEY` is blank; set a stable secret through a protected environment variable or secret manager if persistent Flask sessions are introduced.

## SQLite tests

Tests use a temporary SQLite database and do not write test records to the normal `nivora.db`:

```powershell
$env:NIVORA_STORAGE = "sqlite"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## AWS DynamoDB configuration (verified)

The application uses Boto3 for DynamoDB storage. **The integration was verified against the existing `NivoraData` table:** the actual browser Add Medicine flow saved a record through Flask, the app retrieved it, and a consistent DynamoDB read confirmed it was stored. The temporary verification record was removed afterward. This confirms the configured development environment; each deployment still needs its own valid AWS credential provider and table configuration. No AWS resources are created by the app or by the test suite.

When DynamoDB is selected, medicine, reminder, daily checklist and emergency contact records use the DynamoDB backend.

1. Configure credentials using an AWS-supported credential provider, such as an IAM role in the deployed environment or a local AWS profile. Static keys can be supplied through environment variables; do not put real keys in source code or commit them.
2. Ensure `NIVORA_STORAGE` is not set to `sqlite` in the Flask process. In PowerShell, clear an inherited local-only override before restarting: `Remove-Item Env:NIVORA_STORAGE -ErrorAction SilentlyContinue`. Then set `AWS_REGION` (or `AWS_DEFAULT_REGION`) and `DYNAMODB_TABLE_NAME`. For static credentials, also set both `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`; set `AWS_SESSION_TOKEN` only when using temporary credentials. `.env.example` contains placeholder AWS credential fields.
3. Use the existing `NivoraData` table, or configure another existing table with `DYNAMODB_TABLE_NAME`. It must have a string partition key named `id` and a string sort key named `kind`. The application uses `kind` values `medicine`, `reminder`, `checklist` and `contact`.
4. Grant the application identity only the required table-scoped permissions: `DescribeTable`, `Scan`, `GetItem`, `PutItem` and `DeleteItem`.
5. Restart the Flask app and check the page status or `GET /api/status` to see which backend was selected.

The default table name is `NivoraData` when `DYNAMODB_TABLE_NAME` is omitted. The app expects the table to exist; it does not create tables. AWS usage may incur charges based on the table settings.

### Storage fallback behavior

If DynamoDB cannot be initialized at startup, the app uses local SQLite. Set `NIVORA_STORAGE=sqlite` to force SQLite even when AWS configuration is available; remove that variable before starting the app to allow DynamoDB selection. The two backends are separate: records are not automatically copied or synchronized between them. A failure after DynamoDB has initialized does not trigger a live switch to SQLite.

## Environment and secret handling

Copy `.env.example` to `.env` for local configuration. `.env` and other environment files containing secrets are ignored by Git; `.env.example` contains placeholders and non-secret settings. AWS credentials, Flask secret keys, tokens and other secrets must remain private: never put them in source code or commit them. Prefer an IAM role or a protected local profile where available.

## Development acknowledgement

GitHub Copilot was used as AI coding assistance during development and hackathon submission preparation.
