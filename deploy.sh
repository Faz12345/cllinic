#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════
#  PearlCare — Production Management Script
#
#  Usage:
#    ./deploy.sh setup       → first-time setup (.env, db.json)
#    ./deploy.sh up          → start all services
#    ./deploy.sh down        → stop all services
#    ./deploy.sh restart     → rolling restart (zero-downtime)
#    ./deploy.sh rebuild     → rebuild image + restart
#    ./deploy.sh logs        → tail all logs
#    ./deploy.sh logs app    → tail app logs only
#    ./deploy.sh status      → health + container status
#    ./deploy.sh shell       → bash inside app container
#    ./deploy.sh monitoring  → start with Prometheus + Grafana
#    ./deploy.sh backup      → backup db.json
#    ./deploy.sh clean       → remove everything
# ═══════════════════════════════════════════════════════

set -euo pipefail
COMPOSE="docker compose"
APP="pearlcare_app"
GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'

banner() {
  echo -e "${CYAN}"
  echo "  ╔══════════════════════════════════╗"
  echo "  ║  🦷  PearlCare — Production      ║"
  echo "  ╚══════════════════════════════════╝"
  echo -e "${NC}"
}

check_deps() {
  command -v docker >/dev/null 2>&1 || { echo -e "${RED}Docker not found. Install Docker first.${NC}"; exit 1; }
  docker compose version >/dev/null 2>&1 || { echo -e "${RED}Docker Compose plugin not found.${NC}"; exit 1; }
}

cmd=${1:-status}

case "$cmd" in

  # ── First-time setup ─────────────────────────────
  setup)
    banner
    check_deps
    echo -e "${YELLOW}Setting up PearlCare for production…${NC}"

    # Create .env from example
    if [ ! -f .env ]; then
      cp .env.example .env
      # Auto-generate a secret key
      SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || openssl rand -hex 32)
      sed -i "s/CHANGE_ME_use_openssl_rand_hex_32_output/$SECRET/" .env
      echo -e "${GREEN}  ✅ .env created with random SECRET_KEY${NC}"
      echo -e "${YELLOW}  ⚠️  Edit .env and set your domain in ALLOWED_HOSTS${NC}"
    else
      echo "  .env already exists — skipping"
    fi

    # Create empty db.json if missing
    if [ ! -f db.json ]; then
      echo '{"patients":[],"appointments":[],"treatments":[],"activity":[]}' > db.json
      echo -e "${GREEN}  ✅ db.json initialised${NC}"
    fi

    # Ensure log dirs exist
    mkdir -p logs nginx/ssl
    echo -e "${GREEN}  ✅ Directories ready${NC}"
    echo ""
    echo -e "  Run ${CYAN}./deploy.sh up${NC} to start"
    ;;

  # ── Start services ───────────────────────────────
  up)
    banner; check_deps
    echo -e "${YELLOW}Starting production stack…${NC}"
    $COMPOSE up -d
    sleep 3
    echo ""
    $COMPOSE ps
    echo ""
    echo -e "${GREEN}✅ PearlCare is live!${NC}"
    echo -e "   App:     ${CYAN}http://localhost${NC}"
    echo -e "   Health:  ${CYAN}http://localhost/health${NC}"
    echo -e "   Ready:   ${CYAN}http://localhost/ready${NC}"
    ;;

  # ── Stop services ────────────────────────────────
  down)
    echo -e "${YELLOW}Stopping stack…${NC}"
    $COMPOSE down
    echo -e "${GREEN}✅ Stopped.${NC}"
    ;;

  # ── Rolling restart (zero downtime with nginx buffer) ─
  restart)
    echo -e "${YELLOW}Rolling restart of app…${NC}"
    $COMPOSE restart pearlcare
    echo -e "${GREEN}✅ App restarted.${NC}"
    ;;

  # ── Rebuild image + restart ──────────────────────
  rebuild)
    banner; check_deps
    echo -e "${YELLOW}Rebuilding image…${NC}"
    $COMPOSE build --no-cache pearlcare
    echo -e "${YELLOW}Restarting…${NC}"
    $COMPOSE up -d --force-recreate pearlcare
    echo -e "${GREEN}✅ Rebuilt and restarted.${NC}"
    ;;

  # ── Logs ─────────────────────────────────────────
  logs)
    SERVICE=${2:-}
    if [ -n "$SERVICE" ]; then
      $COMPOSE logs -f "$SERVICE"
    else
      $COMPOSE logs -f
    fi
    ;;

  # ── Status & health ──────────────────────────────
  status)
    echo -e "${CYAN}═══ Container Status ═══${NC}"
    $COMPOSE ps 2>/dev/null || echo "Stack not running"
    echo ""
    echo -e "${CYAN}═══ Health Probes ═══${NC}"
    curl -sf http://localhost/health  2>/dev/null && echo " ← /health" || echo -e "${RED}  /health unreachable${NC}"
    curl -sf http://localhost/ready   2>/dev/null && echo " ← /ready"  || echo -e "${RED}  /ready unreachable${NC}"
    echo ""
    echo -e "${CYAN}═══ Redis ═══${NC}"
    docker exec pearlcare_redis redis-cli ping 2>/dev/null || echo "Redis not running"
    ;;

  # ── Shell ────────────────────────────────────────
  shell)
    echo -e "${CYAN}Opening shell in $APP…${NC}"
    docker exec -it $APP /bin/bash 2>/dev/null || docker exec -it $APP /bin/sh
    ;;

  # ── Start with monitoring ────────────────────────
  monitoring)
    banner; check_deps
    echo -e "${YELLOW}Starting with Prometheus + Grafana…${NC}"
    $COMPOSE --profile monitoring up -d
    echo ""
    echo -e "${GREEN}✅ Monitoring stack running!${NC}"
    echo -e "   App:        ${CYAN}http://localhost${NC}"
    echo -e "   Prometheus: ${CYAN}http://localhost:9090${NC}"
    echo -e "   Grafana:    ${CYAN}http://localhost:3000${NC}  (admin / pearlcare_admin)"
    ;;

  # ── Backup database ──────────────────────────────
  backup)
    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    mkdir -p backups
    cp db.json "backups/db_${TIMESTAMP}.json"
    echo -e "${GREEN}✅ Backup saved: backups/db_${TIMESTAMP}.json${NC}"
    # Keep only last 10 backups
    ls -t backups/db_*.json | tail -n +11 | xargs rm -f 2>/dev/null || true
    ;;

  # ── Remove everything ────────────────────────────
  clean)
    echo -e "${RED}Removing containers, images, volumes…${NC}"
    $COMPOSE --profile monitoring down -v 2>/dev/null || $COMPOSE down -v
    docker rmi pearlcare:latest 2>/dev/null || true
    echo -e "${GREEN}✅ Cleaned.${NC}"
    ;;

  *)
    echo "Usage: ./deploy.sh [setup|up|down|restart|rebuild|logs|status|shell|monitoring|backup|clean]"
    exit 1
    ;;
esac
