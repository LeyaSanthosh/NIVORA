import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

TEST_BOOTSTRAP_DIR = tempfile.TemporaryDirectory()
os.environ["NIVORA_STORAGE"] = "sqlite"
os.environ["SQLITE_DB_PATH"] = str(Path(TEST_BOOTSTRAP_DIR.name) / "bootstrap.sqlite3")

import app as nivora
from backend.database import DatabaseService


class NivoraApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db = nivora.db
        self.original_sqlite_path = os.environ.get("SQLITE_DB_PATH")
        os.environ["SQLITE_DB_PATH"] = str(Path(self.temp_dir.name) / "test.sqlite3")
        nivora.db = DatabaseService(nivora.BASE_DIR)
        nivora.app.config.update(TESTING=True)
        self.client = nivora.app.test_client()

    def tearDown(self):
        nivora.db = self.original_db
        if self.original_sqlite_path is None:
            os.environ.pop("SQLITE_DB_PATH", None)
        else:
            os.environ["SQLITE_DB_PATH"] = self.original_sqlite_path
        self.temp_dir.cleanup()

    def test_medicine_crud_and_expiry_dashboard(self):
        empty_medicine = self.client.post("/api/medicines", json={
            "name": "", "schedule": "As prescribed",
        })
        self.assertEqual(empty_medicine.status_code, 400)
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        soon = (date.today() + timedelta(days=10)).isoformat()
        expired = self.client.post("/api/medicines", json={
            "name": "Expired item",
            "schedule": "As prescribed",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "expiry_date": yesterday,
        })
        expiring = self.client.post("/api/medicines", json={
            "name": "Soon item",
            "schedule": "Personal schedule",
            "start_date": "2026-01-01",
            "expiry_date": soon,
        })
        self.assertEqual(expired.status_code, 201)
        self.assertEqual(expiring.status_code, 201)
        saved = expired.get_json()
        self.assertEqual(saved["start_date"], "2026-01-01")
        self.assertEqual(saved["end_date"], "2026-12-31")
        self.assertEqual(saved["expiry_date"], yesterday)
        self.assertEqual(nivora.db.get("medicine", saved["id"]), saved)
        records = self.client.get("/api/medicines").get_json()
        self.assertEqual({record["name"] for record in records}, {"Expired item", "Soon item"})

        updated = self.client.put(f"/api/medicines/{records[0]['id']}", json={
            "name": "Updated medicine",
            "schedule": "Updated personal schedule",
            "start_date": "2026-01-01",
            "expiry_date": soon,
        })
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["name"], "Updated medicine")
        invalid = self.client.post("/api/medicines", json={
            "name": "Bad date", "schedule": "Personal",
            "start_date": "2026-02-02", "end_date": "2026-01-01",
        })
        self.assertEqual(invalid.status_code, 400)
        noncanonical_date = self.client.post("/api/medicines", json={
            "name": "Bad date format", "schedule": "Personal",
            "expiry_date": "2026-2-02",
        })
        self.assertEqual(noncanonical_date.status_code, 400)
        invalid_payload = self.client.post("/api/medicines", json=["not", "an", "object"])
        self.assertEqual(invalid_payload.status_code, 400)
        dashboard = self.client.get("/api/dashboard").get_json()
        self.assertEqual(dashboard["total_medicines"], 2)
        self.assertEqual(dashboard["expiry_alerts"], 2)
        self.assertEqual(self.client.delete(f"/api/medicines/{records[0]['id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/medicines/{records[0]['id']}").status_code, 404)

    def test_reminder_crud_and_repeat_validation(self):
        created = self.client.post("/api/reminders", json={
            "medicine": "Personal medicine",
            "time": "23:59",
            "repeat": "Weekdays",
        })
        self.assertEqual(created.status_code, 201)
        reminder_id = created.get_json()["id"]
        self.assertEqual(len(self.client.get("/api/reminders").get_json()), 1)
        updated = self.client.put(f"/api/reminders/{reminder_id}", json={
            "medicine": "Updated name",
            "time": "08:30",
            "repeat": "Weekends",
            "notes": "Personal schedule",
        })
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["repeat"], "Weekends")
        invalid = self.client.put(f"/api/reminders/{reminder_id}", json={
            "medicine": "Bad time", "time": "25:61", "repeat": "Every day",
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertGreaterEqual(self.client.get("/api/dashboard").get_json()["upcoming_reminders"], 1)
        self.assertEqual(self.client.delete(f"/api/reminders/{reminder_id}").status_code, 200)
        self.assertEqual(self.client.get("/api/reminders").get_json(), [])

    def test_checklist_persists_daily_progress(self):
        initial = self.client.get("/api/checklist").get_json()
        self.assertEqual(initial["date"], date.today().isoformat())
        self.assertFalse(initial["hydration"])
        saved = self.client.post("/api/checklist", json={
            "hydration": True, "nutrition": True, "sleep": False,
            "hygiene": False, "winter_care": False,
        })
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get("/api/checklist").get_json()["hydration"], True)
        self.assertEqual(self.client.get("/api/dashboard").get_json()["checklist_progress"], 40)
        bad_value = self.client.post("/api/checklist", json={"hydration": "yes"})
        self.assertEqual(bad_value.status_code, 400)
        invalid_payload = self.client.post("/api/checklist", json=["not", "an", "object"])
        self.assertEqual(invalid_payload.status_code, 400)

    def test_emergency_contact_crud(self):
        invalid_phone = self.client.post("/api/contacts", json={
            "name": "Invalid contact", "phone": "not-a-phone",
        })
        self.assertEqual(invalid_phone.status_code, 400)
        created = self.client.post("/api/contacts", json={
            "name": "Alex",
            "phone": "+91 (98765) 43210",
            "relation": "Friend",
        })
        self.assertEqual(created.status_code, 201)
        contact_id = created.get_json()["id"]
        self.assertEqual(created.get_json()["phone"], "+919876543210")
        updated = self.client.put(f"/api/contacts/{contact_id}", json={
            "name": "Alex Updated", "phone": "9876543210", "relation": "Family",
        })
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["name"], "Alex Updated")
        self.assertEqual(self.client.get("/api/contacts").get_json()[0]["relation"], "Family")
        self.assertEqual(self.client.delete(f"/api/contacts/{contact_id}").status_code, 200)
        self.assertEqual(self.client.get("/api/contacts").get_json(), [])

    def test_pages_and_storage_status(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Winter wellness tips", response.data)
        self.assertIn(b"data-tip-filter", response.data)
        self.assertEqual(self.client.get("/api/status").get_json()["mode"], "Local SQLite")

    def test_records_persist_when_database_service_reopens(self):
        created = self.client.post("/api/contacts", json={
            "name": "Persistent contact",
            "phone": "9876543210",
        })
        self.assertEqual(created.status_code, 201)
        record_id = created.get_json()["id"]

        reopened = DatabaseService(nivora.BASE_DIR)
        self.assertEqual(reopened.get("contact", record_id)["name"], "Persistent contact")


if __name__ == "__main__":
    unittest.main()
