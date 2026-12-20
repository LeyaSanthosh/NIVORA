import os
import re
import secrets
from datetime import date, datetime, time, timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from backend.database import DatabaseService

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.config["JSON_SORT_KEYS"] = False
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or secrets.token_urlsafe(32)

db = DatabaseService(BASE_DIR)


def parse_date(value):
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def valid_time(value):
    return isinstance(value, str) and re.fullmatch(
        r"([01]\d|2[0-3]):[0-5]\d", value
    ) is not None


def clean_text(value, limit=500):
    if value is None:
        return ""
    return str(value).strip()[:limit]


def require_json_fields(payload, fields):
    missing = [field for field in fields if not clean_text(payload.get(field))]
    if missing:
        return jsonify({"error": f"Required field missing: {', '.join(missing)}"}), 400
    return None


def read_json_object():
    payload = request.get_json(silent=True)
    if payload is None:
        return {}
    return payload if isinstance(payload, dict) else None


def validate_medicine_dates(payload):
    dates = {}
    for field in ("start_date", "end_date", "expiry_date"):
        value = payload.get(field)
        dates[field] = parse_date(value) if value else None
        if value and dates[field] is None:
            return f"Enter a valid {field.replace('_', ' ')}"
    if dates["start_date"] and dates["end_date"] and dates["end_date"] < dates["start_date"]:
        return "End date cannot be before the start date"
    return None


def reminder_occurrences(reminder, start, days=7):
    try:
        scheduled = time.fromisoformat(reminder.get("time", ""))
    except ValueError:
        return []
    repeat = reminder.get("repeat", "Every day")
    occurrences = []
    for offset in range(days + 1):
        day = start.date() + timedelta(days=offset)
        if repeat == "Weekdays" and day.weekday() >= 5:
            continue
        if repeat == "Weekends" and day.weekday() < 5:
            continue
        occurrence = datetime.combine(day, scheduled)
        if occurrence >= start:
            occurrences.append(occurrence)
    return occurrences


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def status():
    return jsonify({
        "mode": db.mode,
        "message": db.message,
        "aws_error": db.error if db.mode == "Local SQLite" and db.error else None,
    })


@app.get("/api/dashboard")
def dashboard():
    medicines = db.list("medicine")
    reminders = db.list("reminder")
    checklist = db.list("checklist")
    today = date.today().isoformat()
    today_items = [item for item in checklist if item.get("date") == today]
    keys = ("hydration", "nutrition", "sleep", "hygiene", "winter_care")
    completed = sum(
        1 for item in today_items
        for key in keys
        if item.get(key)
    )
    checklist_progress = int(completed / 5 * 100) if today_items else 0

    expiry_alerts = 0
    now = date.today()
    for medicine in medicines:
        expiry = parse_date(medicine.get("expiry_date"))
        if expiry and expiry <= now + timedelta(days=30):
            expiry_alerts += 1

    current_time = datetime.now()
    upcoming_reminders = sum(
        1 for reminder in reminders
        if reminder_occurrences(reminder, current_time, days=7)
    )
    return jsonify({
        "total_medicines": len(medicines),
        "upcoming_reminders": upcoming_reminders,
        "expiry_alerts": expiry_alerts,
        "checklist_progress": checklist_progress,
        "medicines": medicines,
        "reminders": reminders,
    })


@app.route("/api/medicines", methods=["GET", "POST"])
def medicines():
    if request.method == "GET":
        return jsonify(db.list("medicine"))
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["name", "schedule"])
    if error:
        return error
    date_error = validate_medicine_dates(payload)
    if date_error:
        return jsonify({"error": date_error}), 400

    record = db.create("medicine", {
        "name": clean_text(payload["name"], 120),
        "schedule": clean_text(payload["schedule"], 300),
        "start_date": clean_text(payload.get("start_date")),
        "end_date": clean_text(payload.get("end_date")),
        "expiry_date": clean_text(payload.get("expiry_date")),
        "notes": clean_text(payload.get("notes"), 1000),
    })
    return jsonify(record), 201


@app.route("/api/medicines/<record_id>", methods=["PUT", "DELETE"])
def medicine_detail(record_id):
    if request.method == "DELETE":
        if db.delete("medicine", record_id):
            return jsonify({"success": True})
        return jsonify({"error": "Medicine not found"}), 404
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["name", "schedule"])
    if error:
        return error
    date_error = validate_medicine_dates(payload)
    if date_error:
        return jsonify({"error": date_error}), 400
    record = db.update("medicine", record_id, {
        "name": clean_text(payload["name"], 120),
        "schedule": clean_text(payload["schedule"], 300),
        "start_date": clean_text(payload.get("start_date")),
        "end_date": clean_text(payload.get("end_date")),
        "expiry_date": clean_text(payload.get("expiry_date")),
        "notes": clean_text(payload.get("notes"), 1000),
    })
    if not record:
        return jsonify({"error": "Medicine not found"}), 404
    return jsonify(record)


@app.route("/api/reminders", methods=["GET", "POST"])
def reminders():
    if request.method == "GET":
        return jsonify(db.list("reminder"))
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["medicine", "time"])
    if error:
        return error
    if not valid_time(payload["time"]):
        return jsonify({"error": "Enter a valid time"}), 400
    repeat = clean_text(payload.get("repeat", "Every day"), 50)
    if repeat not in ("Every day", "Weekdays", "Weekends", "Custom - as prescribed"):
        return jsonify({"error": "Select a supported reminder repeat"}), 400
    record = db.create("reminder", {
        "medicine": clean_text(payload["medicine"], 120),
        "time": payload["time"],
        "repeat": repeat,
        "notes": clean_text(payload.get("notes"), 500),
    })
    return jsonify(record), 201


@app.route("/api/reminders/<record_id>", methods=["PUT", "DELETE"])
def reminder_detail(record_id):
    if request.method == "DELETE":
        if db.delete("reminder", record_id):
            return jsonify({"success": True})
        return jsonify({"error": "Reminder not found"}), 404
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["medicine", "time"])
    if error:
        return error
    if not valid_time(payload["time"]):
        return jsonify({"error": "Enter a valid time"}), 400
    repeat = clean_text(payload.get("repeat", "Every day"), 50)
    if repeat not in ("Every day", "Weekdays", "Weekends", "Custom - as prescribed"):
        return jsonify({"error": "Select a supported reminder repeat"}), 400
    record = db.update("reminder", record_id, {
        "medicine": clean_text(payload["medicine"], 120),
        "time": payload["time"],
        "repeat": repeat,
        "notes": clean_text(payload.get("notes"), 500),
    })
    if not record:
        return jsonify({"error": "Reminder not found"}), 404
    return jsonify(record)


@app.route("/api/checklist", methods=["GET", "POST"])
def checklist():
    today = date.today().isoformat()
    if request.method == "GET":
        items = db.list("checklist")
        return jsonify(next((item for item in items if item.get("date") == today), {
            "date": today,
            "hydration": False,
            "nutrition": False,
            "sleep": False,
            "hygiene": False,
            "winter_care": False,
        }))
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    allowed = ("hydration", "nutrition", "sleep", "hygiene", "winter_care")
    if any(key in payload and not isinstance(payload[key], bool) for key in allowed):
        return jsonify({"error": "Checklist values must be true or false"}), 400
    data = {"date": today}
    data.update({key: bool(payload.get(key, False)) for key in allowed})
    existing = [item for item in db.list("checklist") if item.get("date") == today]
    if existing:
        record = db.update("checklist", existing[0]["id"], data)
    else:
        record = db.create("checklist", data)
    return jsonify(record)


@app.route("/api/contacts", methods=["GET", "POST"])
def contacts():
    if request.method == "GET":
        return jsonify(db.list("contact"))
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["name", "phone"])
    if error:
        return error
    phone = re.sub(r"[\s()-]", "", clean_text(payload["phone"], 30))
    if not re.fullmatch(r"\+?[0-9]{6,15}", phone):
        return jsonify({"error": "Enter a valid phone number"}), 400
    record = db.create("contact", {
        "name": clean_text(payload["name"], 120),
        "phone": phone,
        "relation": clean_text(payload.get("relation"), 80),
    })
    return jsonify(record), 201


@app.route("/api/contacts/<record_id>", methods=["PUT", "DELETE"])
def contact_detail(record_id):
    if request.method == "DELETE":
        if db.delete("contact", record_id):
            return jsonify({"success": True})
        return jsonify({"error": "Contact not found"}), 404
    payload = read_json_object()
    if payload is None:
        return jsonify({"error": "Request body must be a JSON object"}), 400
    error = require_json_fields(payload, ["name", "phone"])
    if error:
        return error
    phone = re.sub(r"[\s()-]", "", clean_text(payload["phone"], 30))
    if not re.fullmatch(r"\+?[0-9]{6,15}", phone):
        return jsonify({"error": "Enter a valid phone number"}), 400
    record = db.update("contact", record_id, {
        "name": clean_text(payload["name"], 120),
        "phone": phone,
        "relation": clean_text(payload.get("relation"), 80),
    })
    if not record:
        return jsonify({"error": "Contact not found"}), 404
    return jsonify(record)


@app.errorhandler(404)
def not_found(_error):
    return jsonify({"error": "Resource not found"}), 404


@app.errorhandler(Exception)
def handle_error(error):
    if isinstance(error, HTTPException):
        return jsonify({"error": error.description}), error.code
    app.logger.exception("Unhandled application error")
    return jsonify({"error": "An unexpected error occurred"}), 500


if __name__ == "__main__":
    app.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )