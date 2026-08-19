"""
tests/test_api.py — PearlCare API test suite
Run: pytest tests/ -v
"""
import os
import json
import tempfile
import pytest

# Use a temp db for tests so they never touch the real db.json
@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_db.json"
    db_file.write_text('{"patients":[],"appointments":[],"treatments":[],"activity":[]}')
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("DB_BACKEND", "memory")
    monkeypatch.setenv("DB_PATH", str(db_file))
    yield db_file


@pytest.fixture()
def client(temp_db):
    # Re-import app after env vars are set
    import importlib
    import sys
    # Remove cached module so it re-reads env vars
    for mod in list(sys.modules.keys()):
        if "main" in mod:
            del sys.modules[mod]

    from fastapi.testclient import TestClient
    import main as app_module
    app_module.DB_FILE = temp_db
    test_client = TestClient(app_module.app)
    registered = test_client.post("/api/auth/register", json={"email": "admin@example.com", "password": "A-strong-test-password"})
    assert registered.status_code == 201
    tokens = test_client.post("/api/auth/login", json={"email": "admin@example.com", "password": "A-strong-test-password"}).json()
    test_client.headers.update({"Authorization": f"Bearer {tokens['access_token']}"})
    return test_client


# ── Health endpoints ─────────────────────────────
class TestHealth:
    def test_health(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

    def test_ready(self, client):
        r = client.get("/ready")
        assert r.status_code in (200, 503)
        assert "status" in r.json()

    def test_root(self, client):
        r = client.get("/")
        assert r.status_code == 200


# ── Stats ────────────────────────────────────────
class TestStats:
    def test_stats_empty(self, client):
        r = client.get("/api/stats")
        assert r.status_code == 200
        data = r.json()
        assert "totalPatients" in data
        assert "totalAppointments" in data


# ── Patients ─────────────────────────────────────
class TestPatients:
    PATIENT = {
        "firstName": "Test", "lastName": "Patient",
        "dob": "1990-01-15", "gender": "Male",
        "phone": "+91 99999 00000", "email": "test@example.com",
        "bloodType": "O+", "address": "Mumbai", "allergies": "None",
        "emergencyName": "Contact", "emergencyPhone": "+91 99999 11111",
        "status": "Active"
    }

    def test_list_empty(self, client):
        r = client.get("/api/patients")
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_create_patient(self, client):
        r = client.post("/api/patients", json=self.PATIENT)
        assert r.status_code == 201
        data = r.json()
        assert data["firstName"] == "Test"
        assert "_id" in data
        assert "patientId" in data

    def test_get_patient(self, client):
        created = client.post("/api/patients", json=self.PATIENT).json()
        r = client.get(f"/api/patients/{created['_id']}")
        assert r.status_code == 200
        assert r.json()["lastName"] == "Patient"

    def test_update_patient(self, client):
        created = client.post("/api/patients", json=self.PATIENT).json()
        updated = {**self.PATIENT, "firstName": "Updated"}
        r = client.put(f"/api/patients/{created['_id']}", json=updated)
        assert r.status_code == 200
        assert r.json()["firstName"] == "Updated"

    def test_delete_patient(self, client):
        created = client.post("/api/patients", json=self.PATIENT).json()
        r = client.delete(f"/api/patients/{created['_id']}")
        assert r.status_code == 200
        # Verify it's gone
        r2 = client.get(f"/api/patients/{created['_id']}")
        assert r2.status_code == 404

    def test_search_patient(self, client):
        client.post("/api/patients", json=self.PATIENT)
        r = client.get("/api/patients?search=Test")
        assert r.status_code == 200
        assert r.json()["count"] >= 1

    def test_filter_blood(self, client):
        client.post("/api/patients", json=self.PATIENT)
        r = client.get("/api/patients?blood=O%2B")
        assert r.status_code == 200
        assert r.json()["count"] >= 1

        r2 = client.get("/api/patients?blood=AB-")
        assert r2.json()["count"] == 0


# ── Appointments ─────────────────────────────────
class TestAppointments:
    APPT = {
        "patientId": "PC-0001",
        "type": "Checkup",
        "date": "2026-06-01",
        "time": "10:00",
        "doctor": "Dr. Anjali Sharma",
        "duration": 30,
        "notes": "Test appointment",
        "status": "Scheduled"
    }

    def test_list_empty(self, client):
        r = client.get("/api/appointments")
        assert r.status_code == 200

    def test_create_appointment(self, client):
        r = client.post("/api/appointments", json=self.APPT)
        assert r.status_code == 201
        assert r.json()["type"] == "Checkup"

    def test_walkin_appointment(self, client):
        appt = {**self.APPT, "patientId": "WALKIN", "patientName": "John Walk-in"}
        r = client.post("/api/appointments", json=appt)
        assert r.status_code == 201
        assert r.json()["patientName"] == "John Walk-in"

    def test_update_status(self, client):
        created = client.post("/api/appointments", json=self.APPT).json()
        r = client.put(f"/api/appointments/{created['_id']}/status",
                       json={"status": "Completed"})
        assert r.status_code == 200
        assert r.json()["status"] == "Completed"

    def test_booked_slots(self, client):
        client.post("/api/appointments", json=self.APPT)
        r = client.get("/api/appointments/slots/2026-06-01")
        assert r.status_code == 200
        assert "10:00" in r.json()["booked"]


# ── Treatments ────────────────────────────────────
class TestTreatments:
    TREATMENT = {
        "patientId": "PC-0001",
        "type": "Checkup",
        "date": "2026-06-01",
        "doctor": "Dr. Anjali Sharma",
        "tooth": "11",
        "cost": 500,
        "notes": "Test treatment"
    }

    def test_create_treatment(self, client):
        r = client.post("/api/treatments", json=self.TREATMENT)
        assert r.status_code == 201
        assert r.json()["cost"] == 500

    def test_list_treatments(self, client):
        client.post("/api/treatments", json=self.TREATMENT)
        r = client.get("/api/treatments")
        assert r.status_code == 200
        assert r.json()["count"] >= 1

    def test_filter_by_patient(self, client):
        client.post("/api/treatments", json=self.TREATMENT)
        r = client.get("/api/treatments?patientId=PC-0001")
        assert r.json()["count"] >= 1
        r2 = client.get("/api/treatments?patientId=NOBODY")
        assert r2.json()["count"] == 0


# ── Cache ─────────────────────────────────────────
class TestCache:
    def test_cache_info(self, client):
        r = client.get("/api/cache/info")
        assert r.status_code == 200
        assert "hitRate" in r.json()

    def test_cache_flush(self, client):
        r = client.post("/api/cache/flush")
        assert r.status_code == 200
        assert r.json()["ok"] is True

    def test_cache_warmup(self, client):
        r = client.post("/api/cache/warmup")
        assert r.status_code == 200
        assert r.json()["warmed"] == 3
