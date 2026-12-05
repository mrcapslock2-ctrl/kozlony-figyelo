#!/usr/bin/env bash
# A szerveren fut, a GitHub Actions indítja SSH-n keresztül.
# Bemenet környezeti változókban: IMAGE, DOMAIN, GHCR_USER, GHCR_TOKEN, COMPOSE_B64, CADDY_B64,
# valamint az app beállításai (ANTHROPIC_API_KEY, ADMIN_TOKEN, NTFY_TOPIC, CONTACT_EMAIL ...).
set -euo pipefail

APP_DIR="${APP_DIR:-$HOME/kozlony-figyelo}"
SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

log() { echo "==> $*"; }

# 1) Docker telepítése, ha hiányzik
if ! command -v docker >/dev/null 2>&1; then
  log "Docker nincs telepítve – telepítés (get.docker.com)…"
  curl -fsSL https://get.docker.com | $SUDO sh
fi
# ha a felhasználó a docker csoport tagja, nem kell sudo
DOCKER="docker"
if ! docker info >/dev/null 2>&1; then DOCKER="$SUDO docker"; fi
if ! $DOCKER compose version >/dev/null 2>&1; then
  log "HIBA: a 'docker compose' parancs nem érhető el. Telepítsd a docker-compose-plugin csomagot."
  exit 1
fi

# 2) Fájlok
mkdir -p "$APP_DIR/data"
cd "$APP_DIR"
echo "$COMPOSE_B64" | base64 -d > docker-compose.yml
echo "$CADDY_B64" | base64 -d > Caddyfile

# 3) Beállítások (.env) – csak a gazdagépen, szigorú jogosultsággal
umask 077
{
  echo "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}"
  echo "PUBLIC_URL=https://${DOMAIN}"
  echo "VAPID_SUBJECT=mailto:${CONTACT_EMAIL:-admin@${DOMAIN}}"
  [ -n "${ADMIN_TOKEN:-}" ] && echo "ADMIN_TOKEN=${ADMIN_TOKEN}"
  [ -n "${NTFY_TOPIC:-}" ] && echo "NTFY_TOPIC=${NTFY_TOPIC}"
  [ -n "${ANTHROPIC_MODEL:-}" ] && echo "ANTHROPIC_MODEL=${ANTHROPIC_MODEL}"
  [ -n "${EXTRA_ENV:-}" ] && printf '%s\n' "$EXTRA_ENV"
  true
} > .env
umask 022
{
  echo "IMAGE=${IMAGE}"
  echo "DOMAIN=${DOMAIN}"
} > .deploy-env

# 4) Új verzió letöltése és indítása
log "Bejelentkezés a GitHub csomagtárba…"
echo "$GHCR_TOKEN" | $DOCKER login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
log "Image letöltése: $IMAGE"
$DOCKER compose --env-file .deploy-env pull
$DOCKER logout ghcr.io >/dev/null || true
log "Indítás…"
$DOCKER compose --env-file .deploy-env up -d --remove-orphans

# 5) Ellenőrzés: válaszol-e az app
log "Ellenőrzés…"
for i in $(seq 1 30); do
  if $DOCKER compose --env-file .deploy-env exec -T app \
      python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/status', timeout=3)" 2>/dev/null; then
    log "Az app fut. Elérhető: https://${DOMAIN}"
    $DOCKER image prune -f >/dev/null || true
    exit 0
  fi
  sleep 3
done
log "HIBA: az app nem válaszolt 90 másodpercen belül. Napló:"
$DOCKER compose --env-file .deploy-env logs --tail 80 app
exit 1
