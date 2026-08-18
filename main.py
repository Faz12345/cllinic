"""
PearlCare Dental Clinic – FastAPI Backend  (PRODUCTION)
NoSQL:  JSON file-based document store
Cache:  Real Redis in production, fakeredis fallback for dev
Server: Gunicorn + UvicornWorker
"""

import json
import uuid
import os
import logging
from datetime import date, datetime
from typing import Optional, List
from pathlib import Path

import fakeredis
try:
    import redis as real_redis
    _redis_available = True
except ImportError:
    _redis_available = False

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

# ── Logging ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("pearlcare")

# ── Environment ─────────────────────────────────────────
APP_ENV   = os.getenv("APP_ENV", "development")
DB_PATH   = os.getenv("DB_PATH", str(Path(__file__).parent / "db.json"))
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_DB   = int(os.getenv("REDIS_DB", 0))
REDIS_PASS = os.getenv("REDIS_PASSWORD", None)

IS_PROD = APP_ENV == "production"
logger.info("Starting PearlCare | env=%s | db=%s", APP_ENV, DB_PATH)

# ─────────────────────────────────────────
# App Setup
# ─────────────────────────────────────────
app = FastAPI(
    title="PearlCare Dental Clinic API",
    version="2.0.0",
    docs_url="/api/docs" if not IS_PROD else None,   # hide Swagger in prod
    redoc_url="/api/redoc" if not IS_PROD else None,
)

# ── Middleware ───────────────────────────────────────
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if not IS_PROD else os.getenv("ALLOWED_HOSTS", "").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE = Path(__file__).parent
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

# ── Prometheus metrics ───────────────────────────────
try:
    from prometheus_fastapi_instrumentator import Instrumentator
    Instrumentator().instrument(app).expose(app, endpoint="/metrics")
    logger.info("Prometheus metrics enabled at /metrics")
except ImportError:
    logger.warning("prometheus_fastapi_instrumentator not installed — metrics disabled")

# ─────────────────────────────────────────
# NoSQL Database (JSON file-based, MongoDB-style)
# ─────────────────────────────────────────
DB_FILE = Path(DB_PATH)

def _load_db() -> dict:
    if DB_FILE.exists():
        with open(DB_FILE) as f:
            return json.load(f)
    return {"patients": [], "appointments": [], "treatments": [], "activity": []}

def _save_db(db: dict):
    with open(DB_FILE, "w") as f:
        json.dump(db, f, indent=2, default=str)

def get_collection(name: str) -> list:
    return _load_db().get(name, [])

def insert_doc(collection: str, doc: dict) -> dict:
    db = _load_db()
    doc["_id"] = str(uuid.uuid4())[:8].upper()
    doc["createdAt"] = datetime.now().isoformat()
    doc["updatedAt"] = datetime.now().isoformat()
    db[collection].append(doc)
    _save_db(db)
    # Invalidate cache
    REDIS.delete(f"cache:{collection}:all")
    return doc

def update_doc(collection: str, doc_id: str, update: dict) -> dict:
    db = _load_db()
    for i, doc in enumerate(db[collection]):
        if doc["_id"] == doc_id:
            db[collection][i].update(update)
            db[collection][i]["updatedAt"] = datetime.now().isoformat()
            _save_db(db)
            REDIS.delete(f"cache:{collection}:all")
            return db[collection][i]
    raise HTTPException(404, "Document not found")

def delete_doc(collection: str, doc_id: str):
    db = _load_db()
    orig = len(db[collection])
    db[collection] = [d for d in db[collection] if d["_id"] != doc_id]
    if len(db[collection]) == orig:
        raise HTTPException(404, "Document not found")
    _save_db(db)
    REDIS.delete(f"cache:{collection}:all")

def find_doc(collection: str, doc_id: str) -> dict:
    for doc in get_collection(collection):
        if doc["_id"] == doc_id:
            return doc
    raise HTTPException(404, "Document not found")

# ─────────────────────────────────────────
# Redis Cache — real Redis in prod, fakeredis in dev
# ─────────────────────────────────────────
def _connect_redis():
    if IS_PROD and _redis_available:
        try:
            r = real_redis.Redis(
                host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB,
                password=REDIS_PASS, decode_responses=True,
                socket_connect_timeout=3, socket_timeout=3,
            )
            r.ping()
            logger.info("Connected to Redis at %s:%s", REDIS_HOST, REDIS_PORT)
            return r
        except Exception as e:
            logger.warning("Redis unavailable (%s) — falling back to fakeredis", e)
    logger.info("Using fakeredis (in-memory cache)")
    return fakeredis.FakeRedis(decode_responses=True)

REDIS = _connect_redis()
CACHE_STATS = {"hits": 0, "misses": 0}

def cache_get(key: str):
    val = REDIS.get(key)
    if val:
        CACHE_STATS["hits"] += 1
        return json.loads(val)
    CACHE_STATS["misses"] += 1
    return None

def cache_set(key: str, data, ttl: int = 60):
    REDIS.setex(key, ttl, json.dumps(data, default=str))

# ─────────────────────────────────────────
# Seed Data
# ─────────────────────────────────────────
def seed():
    db = _load_db()
    if db["patients"]:
        return
    patients = [
        {"patientId":"PC-0001","firstName":"Meera","lastName":"Kapoor","dob":"1990-05-14","gender":"Female","phone":"+91 98765 11111","email":"meera@email.com","bloodType":"B+","address":"Andheri, Mumbai","allergies":"None","emergencyName":"Raj Kapoor","emergencyPhone":"+91 98765 22222","status":"Active"},
        {"patientId":"PC-0002","firstName":"Arjun","lastName":"Sharma","dob":"1985-11-22","gender":"Male","phone":"+91 97654 22222","email":"arjun@email.com","bloodType":"O+","address":"Thane, MH","allergies":"Penicillin allergy","emergencyName":"Priya Sharma","emergencyPhone":"+91 97654 33333","status":"Active"},
        {"patientId":"PC-0003","firstName":"Fatima","lastName":"Sheikh","dob":"2000-03-07","gender":"Female","phone":"+91 96543 33333","email":"fatima@email.com","bloodType":"A+","address":"Navi Mumbai, MH","allergies":"Latex allergy","emergencyName":"Ali Sheikh","emergencyPhone":"+91 96543 44444","status":"Active"},
        {"patientId":"PC-0004","firstName":"Rahul","lastName":"Verma","dob":"1978-08-19","gender":"Male","phone":"+91 95432 44444","email":"rahul@email.com","bloodType":"AB+","address":"Virar, MH","allergies":"Aspirin sensitivity","emergencyName":"Sunita Verma","emergencyPhone":"+91 95432 55555","status":"Active"},
        {"patientId":"PC-0005","firstName":"Sneha","lastName":"Patil","dob":"1995-12-30","gender":"Female","phone":"+91 94321 55555","email":"sneha@email.com","bloodType":"O-","address":"Borivali, MH","allergies":"None","emergencyName":"Deepak Patil","emergencyPhone":"+91 94321 66666","status":"Inactive"},
    ]
    today = str(date.today())
    appointments = [
        {"patientId":"PC-0001","type":"Checkup","date":today,"time":"09:00","doctor":"Dr. Anjali Sharma","duration":30,"notes":"Regular 6-month checkup","status":"Scheduled"},
        {"patientId":"PC-0002","type":"Surgery","date":today,"time":"11:00","doctor":"Dr. Rohan Mehta","duration":90,"notes":"Wisdom tooth extraction","status":"Scheduled"},
        {"patientId":"PC-0003","type":"Cleaning","date":today,"time":"14:00","doctor":"Dr. Priya Nair","duration":45,"notes":"Routine cleaning","status":"Scheduled"},
        {"patientId":"PC-0004","type":"X-Ray","date":"2025-12-01","time":"10:00","doctor":"Dr. Vikram Patel","duration":30,"notes":"Full mouth X-ray","status":"Completed"},
        {"patientId":"PC-0001","type":"Whitening","date":"2025-11-15","time":"15:00","doctor":"Dr. Anjali Sharma","duration":60,"notes":"In-office whitening session","status":"Completed"},
    ]
    treatments = [
        {"patientId":"PC-0001","type":"Checkup","date":"2025-10-01","doctor":"Dr. Anjali Sharma","tooth":"","cost":500,"notes":"Normal checkup. No issues found. Recommended flossing."},
        {"patientId":"PC-0002","type":"Root Canal","date":"2025-09-15","doctor":"Dr. Rohan Mehta","tooth":"36","cost":8500,"notes":"Root canal on lower left molar. Antibiotics prescribed: Amoxicillin 500mg."},
        {"patientId":"PC-0003","type":"Filling","date":"2025-11-01","doctor":"Dr. Priya Nair","tooth":"21","cost":1200,"notes":"Composite filling on upper incisor. No complications."},
        {"patientId":"PC-0004","type":"X-Ray","date":"2025-12-01","doctor":"Dr. Vikram Patel","tooth":"","cost":600,"notes":"OPG X-ray. Minor bone loss observed. Follow-up in 3 months."},
    ]
    for p in patients:
        insert_doc("patients", p)
    for a in appointments:
        insert_doc("appointments", a)
    for t in treatments:
        insert_doc("treatments", t)

# ─────────────────────────────────────────
# Pydantic Models
# ─────────────────────────────────────────
class PatientIn(BaseModel):
    patientId: Optional[str] = None
    firstName: str
    lastName: str
    dob: str
    gender: str
    phone: str
    email: Optional[str] = ""
    bloodType: str
    address: Optional[str] = ""
    allergies: Optional[str] = ""
    emergencyName: Optional[str] = ""
    emergencyPhone: Optional[str] = ""
    status: str = "Active"

class AppointmentIn(BaseModel):
    patientId: str
    patientName: Optional[str] = None   # for walk-in / manually entered name
    type: str
    date: str
    time: str
    doctor: str
    duration: int = 30
    notes: Optional[str] = ""
    status: str = "Scheduled"

class TreatmentIn(BaseModel):
    patientId: str
    type: str
    date: str
    doctor: str
    tooth: Optional[str] = ""
    cost: float = 0
    notes: Optional[str] = ""

class StatusUpdate(BaseModel):
    status: str

# ─────────────────────────────────────────
# Routes – Patients
# ─────────────────────────────────────────
@app.get("/api/patients")
def list_patients(search: str = "", blood: str = "", status: str = ""):
    cached = cache_get("cache:patients:all")
    if cached is None:
        cached = get_collection("patients")
        cache_set("cache:patients:all", cached, ttl=120)
    result = cached
    if search:
        q = search.lower()
        result = [p for p in result if q in f"{p['firstName']} {p['lastName']} {p['patientId']} {p['phone']}".lower()]
    if blood:
        result = [p for p in result if p.get("bloodType") == blood]
    if status:
        result = [p for p in result if p.get("status") == status]
    return {"data": result, "count": len(result)}

@app.get("/api/patients/{pid}")
def get_patient(pid: str):
    cached = cache_get(f"cache:patient:{pid}")
    if cached:
        return cached
    doc = find_doc("patients", pid)
    cache_set(f"cache:patient:{pid}", doc, ttl=300)
    return doc

@app.post("/api/patients", status_code=201)
def create_patient(p: PatientIn):
    data = p.dict()
    count = len(get_collection("patients"))
    data["patientId"] = data.get("patientId") or f"PC-{str(count+1).zfill(4)}"
    return insert_doc("patients", data)

@app.put("/api/patients/{pid}")
def update_patient(pid: str, p: PatientIn):
    REDIS.delete(f"cache:patient:{pid}")
    return update_doc("patients", pid, p.dict(exclude_none=True))

@app.delete("/api/patients/{pid}")
def remove_patient(pid: str):
    REDIS.delete(f"cache:patient:{pid}")
    delete_doc("patients", pid)
    return {"ok": True}

# ─────────────────────────────────────────
# Routes – Appointments
# ─────────────────────────────────────────
@app.get("/api/appointments")
def list_appointments(type: str = "", status: str = "", date_: str = Query("", alias="date"), patientId: str = ""):
    cached = cache_get("cache:appointments:all")
    if cached is None:
        cached = get_collection("appointments")
        cache_set("cache:appointments:all", cached, ttl=60)
    result = cached
    if type:   result = [a for a in result if a.get("type") == type]
    if status: result = [a for a in result if a.get("status") == status]
    if date_:  result = [a for a in result if a.get("date") == date_]
    if patientId: result = [a for a in result if a.get("patientId") == patientId]
    result.sort(key=lambda a: (a.get("date",""), a.get("time","")), reverse=True)
    return {"data": result, "count": len(result)}

@app.get("/api/appointments/{aid}")
def get_appointment(aid: str):
    return find_doc("appointments", aid)

@app.post("/api/appointments", status_code=201)
def create_appointment(a: AppointmentIn):
    return insert_doc("appointments", a.dict())

@app.put("/api/appointments/{aid}/status")
def update_appointment_status(aid: str, body: StatusUpdate):
    return update_doc("appointments", aid, {"status": body.status})

@app.delete("/api/appointments/{aid}")
def remove_appointment(aid: str):
    delete_doc("appointments", aid)
    return {"ok": True}

@app.get("/api/appointments/slots/{date_str}")
def get_booked_slots(date_str: str):
    appts = get_collection("appointments")
    booked = [a["time"] for a in appts if a.get("date") == date_str and a.get("status") != "Cancelled"]
    return {"booked": booked}

# ─────────────────────────────────────────
# Routes – Treatments
# ─────────────────────────────────────────
@app.get("/api/treatments")
def list_treatments(patientId: str = ""):
    cached = cache_get("cache:treatments:all")
    if cached is None:
        cached = get_collection("treatments")
        cache_set("cache:treatments:all", cached, ttl=180)
    result = cached
    if patientId:
        result = [t for t in result if t.get("patientId") == patientId]
    result.sort(key=lambda t: t.get("date",""), reverse=True)
    return {"data": result, "count": len(result)}

@app.post("/api/treatments", status_code=201)
def create_treatment(t: TreatmentIn):
    return insert_doc("treatments", t.dict())

@app.delete("/api/treatments/{tid}")
def remove_treatment(tid: str):
    delete_doc("treatments", tid)
    return {"ok": True}

# ─────────────────────────────────────────
# Routes – Dashboard Stats
# ─────────────────────────────────────────
@app.get("/api/stats")
def get_stats():
    cached = cache_get("cache:stats")
    if cached:
        return {**cached, "_cached": True}
    today_str = str(date.today())
    patients = get_collection("patients")
    appointments = get_collection("appointments")
    treatments = get_collection("treatments")
    stats = {
        "totalPatients": len(patients),
        "totalAppointments": len(appointments),
        "todayCount": len([a for a in appointments if a.get("date") == today_str]),
        "completed": len([a for a in appointments if a.get("status") == "Completed"]),
        "scheduled": len([a for a in appointments if a.get("status") == "Scheduled"]),
        "cancelled": len([a for a in appointments if a.get("status") == "Cancelled"]),
        "treatmentBreakdown": {
            "Checkup": len([t for t in treatments if t.get("type") == "Checkup"]),
            "Surgery": len([t for t in treatments if t.get("type") in ["Surgery","Root Canal","Extraction"]]),
            "Other": len([t for t in treatments if t.get("type") not in ["Checkup","Surgery","Root Canal","Extraction"]]),
        },
        "_cached": False
    }
    cache_set("cache:stats", stats, ttl=30)
    return stats

# ─────────────────────────────────────────
# Routes – Cache Monitor
# ─────────────────────────────────────────
@app.get("/api/cache/info")
def cache_info():
    keys = REDIS.keys("*")
    entries = []
    for k in keys:
        ttl = REDIS.ttl(k)
        entries.append({"key": k, "ttl": ttl})
    total = CACHE_STATS["hits"] + CACHE_STATS["misses"]
    return {
        "keys": entries,
        "hits": CACHE_STATS["hits"],
        "misses": CACHE_STATS["misses"],
        "hitRate": round(CACHE_STATS["hits"] / total * 100) if total else 0
    }

@app.post("/api/cache/flush")
def flush_cache():
    REDIS.flushall()
    CACHE_STATS["hits"] = 0
    CACHE_STATS["misses"] = 0
    return {"ok": True, "message": "Cache flushed"}

@app.post("/api/cache/warmup")
def warmup_cache():
    cache_set("cache:patients:all", get_collection("patients"), 300)
    cache_set("cache:appointments:all", get_collection("appointments"), 120)
    cache_set("cache:treatments:all", get_collection("treatments"), 180)
    return {"ok": True, "warmed": 3}

# ─────────────────────────────────────────
# Serve Frontend
# ─────────────────────────────────────────
@app.get("/")
def root():
    return FileResponse(BASE / "templates" / "index.html")

@app.get("/health")
def health():
    """Liveness probe — is the process alive?"""
    return {"status": "ok", "env": APP_ENV}

@app.get("/ready")
def ready():
    """Readiness probe — can we serve traffic?"""
    try:
        REDIS.ping()
        redis_ok = True
    except Exception:
        redis_ok = False
    db_ok = Path(DB_PATH).exists()
    status = "ready" if db_ok else "not_ready"
    code   = 200 if db_ok else 503
    return JSONResponse(
        status_code=code,
        content={"status": status, "redis": redis_ok, "db": db_ok, "env": APP_ENV}
    )

@app.on_event("startup")
def startup():
    logger.info("PearlCare startup — seeding demo data if empty")
    seed()
    logger.info("Startup complete")

@app.on_event("shutdown")
def shutdown():
    logger.info("PearlCare shutting down gracefully")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
