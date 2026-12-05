#!/usr/bin/env bash
# Közlöny Figyelő – egyszeri telepítés a szerveren (root-ként futtatandó).
#
#   curl -fsSLo /tmp/kf.sh https://raw.githubusercontent.com/mrcapslock2-ctrl/kozlony-figyelo/main/deploy/install.sh && bash /tmp/kf.sh
#
# Mit csinál:
#  1. telepíti a gitet és (ha hiányzik) a Dockert,
#  2. letölti a kódot az /opt/kozlony-figyelo/src mappába,
#  3. bekéri a Claude API-kulcsot (a képernyőn nem látszik), és elmenti a beállításokat,
#  4. elkészíti és elindítja az appot – a szerver többi oldalát nem érinti (lásd remote-deploy.sh),
#  5. beállít egy időzítőt: 2 percenként megnézi, van-e új verzió a GitHubon, és ha igen, frissít.
set -euo pipefail

REPO="${REPO:-https://github.com/mrcapslock2-ctrl/kozlony-figyelo.git}"
BRANCH="${BRANCH:-main}"
BASE=/opt/kozlony-figyelo
CONF="$BASE/config.env"

[ "$(id -u)" -eq 0 ] || { echo "Root-ként futtasd (sudo -i)."; exit 1; }
log() { echo; echo "==> $*"; }

log "Szükséges csomagok (git, curl)…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates >/dev/null
if ! command -v docker >/dev/null 2>&1; then
  log "Docker telepítése…"
  curl -fsSL https://get.docker.com | sh
fi

log "Kód letöltése…"
mkdir -p "$BASE"
if [ -d "$BASE/src/.git" ]; then
  git -C "$BASE/src" fetch -q origin "$BRANCH" && git -C "$BASE/src" reset -q --hard "origin/$BRANCH"
else
  git clone -q --branch "$BRANCH" "$REPO" "$BASE/src"
fi

if [ ! -f "$CONF" ]; then
  log "Beállítások"
  read -r -p "Domain [kozlony.mpszotar.hu]: " DOMAIN </dev/tty
  DOMAIN="${DOMAIN:-kozlony.mpszotar.hu}"
  read -r -p "Kapcsolattartó e-mail (push-értesítésekhez, Enter = admin@$DOMAIN): " EMAIL </dev/tty
  echo "Claude API-kulcs (console.anthropic.com → API Keys). Beíráskor nem látszik."
  echo "Ha üresen hagyod (Enter), később a weboldalon is megadhatod: 🔔 → Claude API-kulcs."
  read -r -s API_KEY </dev/tty; echo
  ADMIN_TOKEN="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)"
  umask 077
  cat > "$CONF" <<EOF
DOMAIN=$DOMAIN
CONTACT_EMAIL=${EMAIL:-admin@$DOMAIN}
ANTHROPIC_API_KEY=$API_KEY
ADMIN_TOKEN=$ADMIN_TOKEN
APP_PORT=8740
WEB_MODE=auto
EOF
  umask 022
  echo "Beállítások elmentve: $CONF (csak root olvashatja)"
  echo "Admin token (a módosító gombokhoz – írd fel): $ADMIN_TOKEN"
fi

log "Első indítás…"
FORCE=1 bash "$BASE/src/deploy/pull-update.sh"

log "Automatikus frissítés beállítása (2 percenként)…"
cat > /etc/systemd/system/kozlony-figyelo-update.service <<EOF
[Unit]
Description=Közlöny Figyelő – frissítés a GitHubról
After=network-online.target docker.service

[Service]
Type=oneshot
ExecStart=/bin/bash $BASE/src/deploy/pull-update.sh
EOF
cat > /etc/systemd/system/kozlony-figyelo-update.timer <<EOF
[Unit]
Description=Közlöny Figyelő – frissítés 2 percenként

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now kozlony-figyelo-update.timer >/dev/null
echo
echo "KÉSZ. Az app: https://$(sed -n "s/^DOMAIN=//p" "$CONF")"
echo "Frissítési napló: journalctl -u kozlony-figyelo-update -n 50"
