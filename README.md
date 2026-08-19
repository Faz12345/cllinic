# 🦷 PearlCare — Dental Clinic Management System

[![CI](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/ci.yml)
[![CD](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/cd.yml/badge.svg)](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/cd.yml)
[![Security](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/security.yml/badge.svg)](https://github.com/YOUR_USERNAME/pearlcare/actions/workflows/security.yml)
[![Docker](https://img.shields.io/badge/docker-ghcr.io-blue?logo=docker)](https://github.com/YOUR_USERNAME/pearlcare/pkgs/container/pearlcare)
[![Python](https://img.shields.io/badge/python-3.12-blue?logo=python)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi)](https://fastapi.tiangolo.com)

> Full-stack dental clinic management — JWT-protected patients, appointments, treatments, MongoDB persistence, Redis caching, and password reset — containerised for production.

## Quick Start
```bash
git clone https://github.com/YOUR_USERNAME/pearlcare.git && cd pearlcare
chmod +x deploy.sh && ./deploy.sh setup && ./deploy.sh up
# → http://localhost
```

## Architecture
```
Browser → Nginx (80/443) → Gunicorn/FastAPI (4 workers) → MongoDB + Redis
```

## Deploy Commands
```bash
./deploy.sh setup       # first-time init
./deploy.sh up          # start everything
./deploy.sh rebuild     # rebuild after code changes
./deploy.sh monitoring  # + Prometheus & Grafana
./deploy.sh status      # health check
./deploy.sh logs        # live logs
./deploy.sh backup      # backup database
```

## CI/CD Pipeline
- **Push to main** → lint → test → build Docker image → push to GHCR
- **git tag v1.x.x** → deploy to server via SSH → smoke tests → GitHub Release

## GitHub Secrets (for CD)
| Secret | Value |
|--------|-------|
| `DEPLOY_HOST` | Server IP |
| `DEPLOY_USER` | SSH user |
| `DEPLOY_SSH_KEY` | Private key contents |
| `DEPLOY_PATH` | `/opt/pearlcare` |

## API Endpoints
`GET /health` · `GET /ready` · `GET /api/docs` (development)
`POST /api/auth/register` · `POST /api/auth/login` · `POST /api/auth/refresh` · `POST /api/auth/forgot-password` · `POST /api/auth/reset-password`
`/api/patients` · `/api/appointments` · `/api/treatments` · `/api/cache` (Bearer JWT required)

## Authentication and password reset
Register the first account to create the administrator. Later registrations are staff accounts. Send the access token as `Authorization: Bearer <token>`. Access tokens expire quickly; refresh tokens rotate and are revoked after use. Forgot-password always returns the same response whether an email exists. Configure `SMTP_*` in `.env` to deliver reset links; never expose reset tokens in production logs.

## Production configuration
Copy `.env.example` to `.env`, set a random `SECRET_KEY` (at least 32 characters), `MONGO_URI`, `MONGO_DB`, `REDIS_URL` or Redis host settings, `CORS_ORIGINS`, and SMTP settings. Do not mount or use `db.json` in production. Back up MongoDB with `mongodump` and protect `.env` as a secret.

## Tests
```bash
pip install pytest pytest-asyncio httpx
pytest tests/ -v
```
