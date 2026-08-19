"""PearlCare Dental Clinic API.

MongoDB is the production source of truth, Redis is used for cache and
short-lived auth state, and the memory repository is only enabled for tests.
"""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import secrets
import smtplib
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

import redis
import fakeredis
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import OAuth2PasswordBearer
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field, SecretStr
from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("pearlcare")
APP_ENV = os.getenv("APP_ENV", "development")
IS_PROD = APP_ENV == "production"
BASE = Path(__file__).parent
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "pearlcare")
REDIS_URL = os.getenv("REDIS_URL") or f"redis://:{os.getenv('REDIS_PASSWORD', '')}@{os.getenv('REDIS_HOST', 'localhost')}:{os.getenv('REDIS_PORT', '6379')}/{os.getenv('REDIS_DB', '0')}"
SECRET_KEY = os.getenv("SECRET_KEY", "development-only-change-me")
if IS_PROD and (SECRET_KEY == "development-only-change-me" or len(SECRET_KEY) < 32):
    raise RuntimeError("SECRET_KEY must be a random value of at least 32 characters in production")
JWT_ALGORITHM = "HS256"
ACCESS_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
REFRESH_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
RESET_MINUTES = int(os.getenv("RESET_TOKEN_MINUTES", "30"))
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost")

app = FastAPI(title="PearlCare Dental Clinic API", version="3.0.0", docs_url=None if IS_PROD else "/api/docs", redoc_url=None if IS_PROD else "/api/redoc")
app.add_middleware(GZipMiddleware, minimum_size=1000)
origins = [x.strip() for x in os.getenv("CORS_ORIGINS", FRONTEND_URL).split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

memory_db: dict[str, list[dict[str, Any]]] = {c: [] for c in ("users", "patients", "appointments", "treatments", "activity")}
mongo_client: Optional[MongoClient] = None
mongo_db = None
REDIS: Optional[redis.Redis] = None
CACHE_STATS = {"hits": 0, "misses": 0}

def using_memory() -> bool:
    return APP_ENV == "testing" or os.getenv("DB_BACKEND") == "memory"

def now() -> str:
    return datetime.now(timezone.utc).isoformat()

def find_doc(collection: str, doc_id: str) -> dict[str, Any]:
    found = next((d for d in memory_db[collection] if d.get("_id") == doc_id), None) if using_memory() else mongo_db[collection].find_one({"_id": doc_id})
    if not found:
        raise HTTPException(404, "Document not found")
    return found

def all_docs(collection: str) -> list[dict[str, Any]]:
    return list(memory_db[collection]) if using_memory() else list(mongo_db[collection].find({}))

def serialize(doc: dict[str, Any]) -> dict[str, Any]:
    result = dict(doc); result.pop("passwordHash", None)
    if "_id" in result: result["_id"] = str(result["_id"])
    return result

def invalidate(collection: str, doc_id: Optional[str] = None):
    keys = [f"cache:{collection}:all", "cache:stats"]
    if doc_id: keys.append(f"cache:{collection}:{doc_id}")
    try: REDIS.delete(*keys)
    except redis.RedisError: logger.exception("Redis cache invalidation failed")

def insert_doc(collection: str, doc: dict[str, Any]) -> dict[str, Any]:
    doc = dict(doc); doc.setdefault("_id", str(uuid.uuid4())); doc["createdAt"] = doc["updatedAt"] = now()
    try:
        memory_db[collection].append(doc) if using_memory() else mongo_db[collection].insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "A record with that identifier already exists")
    invalidate(collection, doc["_id"]); return serialize(doc)

def update_doc(collection: str, doc_id: str, update: dict[str, Any]) -> dict[str, Any]:
    update = {k: v for k, v in update.items() if v is not None}; update["updatedAt"] = now()
    if using_memory():
        doc = find_doc(collection, doc_id); doc.update(update)
    else:
        doc = mongo_db[collection].find_one_and_update({"_id": doc_id}, {"$set": update}, return_document=ReturnDocument.AFTER)
        if not doc: raise HTTPException(404, "Document not found")
    invalidate(collection, doc_id); return serialize(doc)

def delete_doc(collection: str, doc_id: str):
    find_doc(collection, doc_id)
    if using_memory(): memory_db[collection][:] = [d for d in memory_db[collection] if d.get("_id") != doc_id]
    else: mongo_db[collection].delete_one({"_id": doc_id})
    invalidate(collection, doc_id)

def cache_get(key: str):
    try:
        value = REDIS.get(key)
        if value: CACHE_STATS["hits"] += 1; return json.loads(value)
        CACHE_STATS["misses"] += 1
    except redis.RedisError: logger.exception("Redis cache read failed")
    return None

def cache_set(key: str, value: Any, ttl: int):
    try: REDIS.setex(key, ttl, json.dumps(value, default=str))
    except redis.RedisError: logger.exception("Redis cache write failed")

def list_cached(collection: str, ttl: int):
    key = f"cache:{collection}:all"; cached = cache_get(key)
    if cached is None:
        cached = [serialize(d) for d in all_docs(collection)]; cache_set(key, cached, ttl)
    return cached

def get_current_user(token: str = Depends(oauth2_scheme)) -> dict[str, Any]:
    error = HTTPException(401, "Invalid or expired authentication token", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM]); user_id = payload.get("sub")
        if not user_id or payload.get("type") != "access": raise error
        user = find_doc("users", user_id)
        if user.get("disabled") or payload.get("v", 0) != user.get("tokenVersion", 0): raise error
        return user
    except (JWTError, HTTPException): raise error

def require_admin(user=Depends(get_current_user)):
    if user.get("role") != "admin": raise HTTPException(403, "Administrator access required")
    return user

def make_token(subject: str, token_type: str, expires: timedelta, version: int = 0) -> str:
    claims = {"sub": subject, "type": token_type, "v": version, "iat": datetime.now(timezone.utc), "exp": datetime.now(timezone.utc) + expires, "jti": secrets.token_urlsafe(16)}
    return jwt.encode(claims, SECRET_KEY, algorithm=JWT_ALGORITHM)

def send_reset_email(email: str, reset_token: str):
    host = os.getenv("SMTP_HOST")
    if not host:
        logger.info("Password reset generated for %s; configure SMTP_HOST to deliver it", email); return
    message = EmailMessage(); message["Subject"] = "PearlCare password reset"; message["From"] = os.getenv("SMTP_FROM", "no-reply@pearlcare.local"); message["To"] = email
    message.set_content(f"Reset your PearlCare password: {FRONTEND_URL}/?reset_token={reset_token}\nThis link expires in {RESET_MINUTES} minutes.")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=10) as smtp:
        if os.getenv("SMTP_TLS", "true").lower() == "true": smtp.starttls()
        if os.getenv("SMTP_USER"): smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(message)

def user_by_email(email: str):
    return next((u for u in memory_db["users"] if u["email"] == email), None) if using_memory() else mongo_db.users.find_one({"email": email})

class RegisterIn(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=12)
class LoginIn(BaseModel):
    email: EmailStr
    password: SecretStr
class RefreshIn(BaseModel): refresh_token: str
class ForgotIn(BaseModel): email: EmailStr
class ResetIn(BaseModel):
    token: str
    password: SecretStr = Field(min_length=12)
class PatientIn(BaseModel):
    patientId: Optional[str] = None; firstName: str; lastName: str; dob: str; gender: str; phone: str; email: Optional[str] = ""; bloodType: str; address: Optional[str] = ""; allergies: Optional[str] = ""; emergencyName: Optional[str] = ""; emergencyPhone: Optional[str] = ""; status: str = "Active"
class AppointmentIn(BaseModel):
    patientId: str; patientName: Optional[str] = None; type: str; date: str; time: str; doctor: str; duration: int = Field(30, ge=15, le=480); notes: Optional[str] = ""; status: str = "Scheduled"
class TreatmentIn(BaseModel):
    patientId: str; type: str; date: str; doctor: str; tooth: Optional[str] = ""; cost: float = Field(0, ge=0); notes: Optional[str] = ""
class StatusUpdate(BaseModel): status: str

@app.post("/api/auth/register", status_code=201)
def register(body: RegisterIn):
    email = str(body.email).lower()
    if user_by_email(email): raise HTTPException(409, "Email is already registered")
    role = "admin" if len(all_docs("users")) == 0 else "staff"
    user = insert_doc("users", {"email": email, "passwordHash": pwd_context.hash(body.password.get_secret_value()), "role": role, "disabled": False, "tokenVersion": 0})
    return {"id": user["_id"], "email": email, "role": role}

@app.post("/api/auth/login")
def login(body: LoginIn):
    user = user_by_email(str(body.email).lower())
    if not user or user.get("disabled") or not pwd_context.verify(body.password.get_secret_value(), user.get("passwordHash", "")): raise HTTPException(401, "Invalid email or password")
    version = user.get("tokenVersion", 0); access = make_token(user["_id"], "access", timedelta(minutes=ACCESS_MINUTES), version); refresh = make_token(user["_id"], "refresh", timedelta(days=REFRESH_DAYS), version)
    cache_set(f"auth:refresh:{hashlib.sha256(refresh.encode()).hexdigest()}", user["_id"], REFRESH_DAYS * 86400)
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer", "expires_in": ACCESS_MINUTES * 60}

@app.post("/api/auth/refresh")
def refresh(body: RefreshIn):
    try: payload = jwt.decode(body.refresh_token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except JWTError: raise HTTPException(401, "Invalid or expired refresh token")
    if payload.get("type") != "refresh": raise HTTPException(401, "Invalid refresh token")
    key = f"auth:refresh:{hashlib.sha256(body.refresh_token.encode()).hexdigest()}"; user_id = cache_get(key)
    if not user_id: raise HTTPException(401, "Refresh token has been revoked")
    REDIS.delete(key); user = find_doc("users", user_id); access = make_token(user_id, "access", timedelta(minutes=ACCESS_MINUTES), user.get("tokenVersion", 0)); new_refresh = make_token(user_id, "refresh", timedelta(days=REFRESH_DAYS), user.get("tokenVersion", 0)); cache_set(f"auth:refresh:{hashlib.sha256(new_refresh.encode()).hexdigest()}", user_id, REFRESH_DAYS * 86400)
    return {"access_token": access, "refresh_token": new_refresh, "token_type": "bearer", "expires_in": ACCESS_MINUTES * 60}

@app.post("/api/auth/logout")
def logout(body: RefreshIn, user=Depends(get_current_user)):
    REDIS.delete(f"auth:refresh:{hashlib.sha256(body.refresh_token.encode()).hexdigest()}"); return {"ok": True}

@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotIn):
    user = user_by_email(str(body.email).lower())
    if user:
        raw = secrets.token_urlsafe(32); cache_set(f"auth:reset:{hashlib.sha256(raw.encode()).hexdigest()}", user["_id"], RESET_MINUTES * 60); send_reset_email(str(body.email).lower(), raw)
    return {"message": "If an account exists for that email, reset instructions have been sent."}

@app.post("/api/auth/reset-password")
def reset_password(body: ResetIn):
    key = f"auth:reset:{hashlib.sha256(body.token.encode()).hexdigest()}"; user_id = cache_get(key)
    if not user_id: raise HTTPException(400, "Invalid or expired reset token")
    update_doc("users", user_id, {"passwordHash": pwd_context.hash(body.password.get_secret_value()), "tokenVersion": secrets.randbelow(2**31)}); REDIS.delete(key); return {"message": "Password reset successfully"}

@app.get("/api/me")
def me(user=Depends(get_current_user)): return {"id": user["_id"], "email": user["email"], "role": user["role"]}

@app.get("/api/patients")
def list_patients(search: str = "", blood: str = "", status_: str = Query("", alias="status"), user=Depends(get_current_user)):
    result = list_cached("patients", 120)
    if search: result = [p for p in result if search.lower() in f"{p.get('firstName','')} {p.get('lastName','')} {p.get('patientId','')} {p.get('phone','')}".lower()]
    if blood: result = [p for p in result if p.get("bloodType") == blood]
    if status_: result = [p for p in result if p.get("status") == status_]
    return {"data": result, "count": len(result)}
@app.get("/api/patients/{pid}")
def get_patient(pid: str, user=Depends(get_current_user)):
    cached = cache_get(f"cache:patients:{pid}"); result = cached or serialize(find_doc("patients", pid)); cache_set(f"cache:patients:{pid}", result, 300); return result
@app.post("/api/patients", status_code=201)
def create_patient(p: PatientIn, user=Depends(get_current_user)):
    data = p.model_dump(); data["patientId"] = data.get("patientId") or f"PC-{len(all_docs('patients'))+1:04d}"; return insert_doc("patients", data)
@app.put("/api/patients/{pid}")
def update_patient(pid: str, p: PatientIn, user=Depends(get_current_user)): return update_doc("patients", pid, p.model_dump(exclude_none=True))
@app.delete("/api/patients/{pid}")
def remove_patient(pid: str, user=Depends(require_admin)): delete_doc("patients", pid); return {"ok": True}

@app.get("/api/appointments")
def list_appointments(type: str = "", status_: str = Query("", alias="status"), date_: str = Query("", alias="date"), patientId: str = "", user=Depends(get_current_user)):
    result = list_cached("appointments", 60)
    for field, value in (("type", type), ("status", status_), ("date", date_), ("patientId", patientId)):
        if value: result = [a for a in result if a.get(field) == value]
    result.sort(key=lambda a: (a.get("date", ""), a.get("time", "")), reverse=True); return {"data": result, "count": len(result)}
@app.get("/api/appointments/slots/{date_str}")
def get_booked_slots(date_str: str, user=Depends(get_current_user)): return {"booked": [a["time"] for a in all_docs("appointments") if a.get("date") == date_str and a.get("status") != "Cancelled"]}
@app.get("/api/appointments/{aid}")
def get_appointment(aid: str, user=Depends(get_current_user)): return serialize(find_doc("appointments", aid))
@app.post("/api/appointments", status_code=201)
def create_appointment(a: AppointmentIn, user=Depends(get_current_user)): return insert_doc("appointments", a.model_dump())
@app.put("/api/appointments/{aid}/status")
def update_appointment_status(aid: str, body: StatusUpdate, user=Depends(get_current_user)): return update_doc("appointments", aid, {"status": body.status})
@app.delete("/api/appointments/{aid}")
def remove_appointment(aid: str, user=Depends(require_admin)): delete_doc("appointments", aid); return {"ok": True}

@app.get("/api/treatments")
def list_treatments(patientId: str = "", user=Depends(get_current_user)):
    result = list_cached("treatments", 180)
    if patientId: result = [t for t in result if t.get("patientId") == patientId]
    result.sort(key=lambda t: t.get("date", ""), reverse=True); return {"data": result, "count": len(result)}
@app.post("/api/treatments", status_code=201)
def create_treatment(t: TreatmentIn, user=Depends(get_current_user)): return insert_doc("treatments", t.model_dump())
@app.delete("/api/treatments/{tid}")
def remove_treatment(tid: str, user=Depends(require_admin)): delete_doc("treatments", tid); return {"ok": True}

@app.get("/api/stats")
def get_stats(user=Depends(get_current_user)):
    cached = cache_get("cache:stats")
    if cached: return {**cached, "_cached": True}
    patients, appointments, treatments = all_docs("patients"), all_docs("appointments"), all_docs("treatments"); today = str(date.today())
    result = {"totalPatients": len(patients), "totalAppointments": len(appointments), "todayCount": sum(a.get("date") == today for a in appointments), "completed": sum(a.get("status") == "Completed" for a in appointments), "scheduled": sum(a.get("status") == "Scheduled" for a in appointments), "cancelled": sum(a.get("status") == "Cancelled" for a in appointments), "treatmentBreakdown": {"Checkup": sum(t.get("type") == "Checkup" for t in treatments), "Surgery": sum(t.get("type") in ["Surgery", "Root Canal", "Extraction"] for t in treatments), "Other": sum(t.get("type") not in ["Checkup", "Surgery", "Root Canal", "Extraction"] for t in treatments)}, "_cached": False}; cache_set("cache:stats", result, 30); return result
@app.get("/api/cache/info")
def cache_info(user=Depends(require_admin)):
    keys = REDIS.scan_iter(match="cache:*"); entries = [{"key": k, "ttl": REDIS.ttl(k)} for k in keys]; total = CACHE_STATS["hits"] + CACHE_STATS["misses"]; return {"keys": entries, "hits": CACHE_STATS["hits"], "misses": CACHE_STATS["misses"], "hitRate": round(CACHE_STATS["hits"] / total * 100) if total else 0}
@app.post("/api/cache/flush")
def flush_cache(user=Depends(require_admin)):
    keys = list(REDIS.scan_iter(match="cache:*"));
    if keys: REDIS.delete(*keys)
    CACHE_STATS.update(hits=0, misses=0); return {"ok": True, "message": "Cache flushed"}
@app.post("/api/cache/warmup")
def warmup_cache(user=Depends(require_admin)):
    for c, ttl in (("patients", 300), ("appointments", 120), ("treatments", 180)): cache_set(f"cache:{c}:all", [serialize(d) for d in all_docs(c)], ttl)
    return {"ok": True, "warmed": 3}

@app.get("/")
def root(): return FileResponse(BASE / "templates" / "index.html")
@app.get("/health")
def health(): return {"status": "ok", "env": APP_ENV}
@app.get("/ready")
def ready():
    try: REDIS.ping(); redis_ok = True
    except Exception: redis_ok = False
    try: db_ok = using_memory() or bool(mongo_client.admin.command("ping"))
    except Exception: db_ok = False
    ok = redis_ok and db_ok; return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", "redis": redis_ok, "db": db_ok, "env": APP_ENV})

@app.on_event("startup")
def startup():
    global mongo_client, mongo_db, REDIS
    if using_memory():
        REDIS = fakeredis.FakeRedis(decode_responses=True)
    else:
        REDIS = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=3, socket_timeout=3); REDIS.ping()
    if not using_memory():
        mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000); mongo_client.admin.command("ping"); mongo_db = mongo_client[MONGO_DB]
        mongo_db.users.create_index("email", unique=True); mongo_db.patients.create_index("patientId", unique=True); mongo_db.appointments.create_index([("date", ASCENDING), ("patientId", ASCENDING)])
    logger.info("PearlCare started with MongoDB=%s", not using_memory())
@app.on_event("shutdown")
def shutdown():
    if mongo_client: mongo_client.close()
    if REDIS: REDIS.close()
