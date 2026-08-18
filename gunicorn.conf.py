"""
gunicorn.conf.py — Production Gunicorn configuration for PearlCare
"""
import multiprocessing
import os

# ── Binding ─────────────────────────────────────────
bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"

# ── Workers ─────────────────────────────────────────
# Formula: (2 × CPU cores) + 1  — good starting point for async apps
workers = int(os.getenv("WORKERS", multiprocessing.cpu_count() * 2 + 1))
worker_class = "uvicorn.workers.UvicornWorker"  # ASGI worker for FastAPI

# ── Timeouts ─────────────────────────────────────────
timeout          = 120    # kill worker if request takes longer than 2 min
graceful_timeout = 30     # wait 30s for in-flight requests on shutdown
keepalive        = 5      # keep idle connections alive for 5s

# ── Concurrency ─────────────────────────────────────
worker_connections = 1000  # max simultaneous connections per worker
threads            = 1     # threads per worker (UvicornWorker is async, keep 1)

# ── Logging ─────────────────────────────────────────
loglevel      = os.getenv("LOG_LEVEL", "info")
accesslog     = "-"     # stdout → captured by Docker logging
errorlog      = "-"     # stderr → captured by Docker logging
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)sµs'

# ── Process naming ─────────────────────────────────
proc_name = "pearlcare"

# ── Security ─────────────────────────────────────────
limit_request_line   = 4096   # max HTTP request line size (bytes)
limit_request_fields = 100    # max HTTP headers
limit_request_field_size = 8190

# ── Lifecycle hooks ─────────────────────────────────
def on_starting(server):
    server.log.info("🦷 PearlCare starting up — %d workers", workers)

def on_exit(server):
    server.log.info("🦷 PearlCare shutting down gracefully")

def worker_exit(server, worker):
    server.log.info("Worker %s exited", worker.pid)

def post_fork(server, worker):
    server.log.debug("Worker %s spawned", worker.pid)
