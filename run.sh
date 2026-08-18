#!/usr/bin/env bash
# ============================================================
# PearlCare Dental Clinic — Docker Build & Run Script
# Usage:
#   ./run.sh            → build + run with docker-compose
#   ./run.sh build      → build image only
#   ./run.sh run        → run with plain docker (no compose)
#   ./run.sh stop       → stop and remove containers
#   ./run.sh logs       → tail live logs
#   ./run.sh shell      → open bash inside the container
#   ./run.sh clean      → remove containers, images and volumes
# ============================================================

set -euo pipefail

IMAGE="pearlcare:latest"
CONTAINER="pearlcare_app"
PORT=8000

GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

banner() {
  echo -e "${CYAN}"
  echo "  🦷  PearlCare Dental Clinic"
  echo "  ──────────────────────────────"
  echo -e "${NC}"
}

cmd=${1:-compose}

case "$cmd" in

  # ── Build image only ─────────────────
  build)
    banner
    echo -e "${YELLOW}Building Docker image…${NC}"
    docker build -t "$IMAGE" .
    echo -e "${GREEN}✅ Image built: $IMAGE${NC}"
    docker images "$IMAGE"
    ;;

  # ── Run with docker-compose (recommended) ─────────────────
  compose | "")
    banner
    echo -e "${YELLOW}Starting with Docker Compose…${NC}"
    docker compose up --build -d
    echo ""
    echo -e "${GREEN}✅ PearlCare is running!${NC}"
    echo -e "   Open: ${CYAN}http://localhost:${PORT}${NC}"
    echo ""
    echo "   Logs:   ./run.sh logs"
    echo "   Stop:   ./run.sh stop"
    ;;

  # ── Run with plain docker (no compose) ─────────────────
  run)
    banner
    echo -e "${YELLOW}Building image…${NC}"
    docker build -t "$IMAGE" .

    echo -e "${YELLOW}Starting container…${NC}"
    docker run -d \
      --name "$CONTAINER" \
      --restart unless-stopped \
      -p "${PORT}:8000" \
      -v "$(pwd)/db.json:/app/db.json" \
      "$IMAGE"

    echo ""
    echo -e "${GREEN}✅ Container started: $CONTAINER${NC}"
    echo -e "   Open: ${CYAN}http://localhost:${PORT}${NC}"
    ;;

  # ── Stop containers ─────────────────
  stop)
    echo -e "${YELLOW}Stopping PearlCare…${NC}"
    docker compose down 2>/dev/null || docker stop "$CONTAINER" 2>/dev/null || true
    docker rm "$CONTAINER" 2>/dev/null || true
    echo -e "${GREEN}✅ Stopped.${NC}"
    ;;

  # ── Live logs ─────────────────
  logs)
    echo -e "${CYAN}Tailing logs (Ctrl+C to exit)…${NC}"
    docker compose logs -f 2>/dev/null || docker logs -f "$CONTAINER"
    ;;

  # ── Shell into the container ─────────────────
  shell)
    echo -e "${CYAN}Opening shell in $CONTAINER…${NC}"
    docker exec -it "$CONTAINER" /bin/bash 2>/dev/null || \
    docker exec -it "$CONTAINER" /bin/sh
    ;;

  # ── Remove everything ─────────────────
  clean)
    echo -e "${RED}Removing containers, image and volumes…${NC}"
    docker compose down -v 2>/dev/null || true
    docker rm -f "$CONTAINER" 2>/dev/null || true
    docker rmi "$IMAGE" 2>/dev/null || true
    echo -e "${GREEN}✅ Cleaned up.${NC}"
    ;;

  *)
    echo "Unknown command: $cmd"
    echo "Usage: ./run.sh [build|compose|run|stop|logs|shell|clean]"
    exit 1
    ;;
esac
