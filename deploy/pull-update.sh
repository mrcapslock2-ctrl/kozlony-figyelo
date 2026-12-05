#!/usr/bin/env bash
# A szerveren fut (systemd időzítő, 2 percenként): ha a GitHubon új verzió van a main ágon,
# letölti, elkészíti az image-et, és a remote-deploy.sh-val biztonságosan elindítja.
# FORCE=1: akkor is telepít, ha nincs új verzió.
set -euo pipefail

# saját másolatból fut, mert a frissítés közben ezt a fájlt is lecserélheti
if [ -z "${KF_SELF_COPY:-}" ]; then
  self="$(mktemp /tmp/kozlony-update.XXXXXX)"
  cp "$0" "$self"
  KF_SELF_COPY=1 exec bash "$self" "$@"
fi
trap 'rm -f "$0"' EXIT

BASE=/opt/kozlony-figyelo
SRC="$BASE/src"
CONF="$BASE/config.env"
STATE="$BASE/deployed-commit"
BRANCH="${BRANCH:-main}"

exec 9>"$BASE/.update.lock"
flock -n 9 || { echo "Már fut egy frissítés."; exit 0; }

git -C "$SRC" fetch -q origin "$BRANCH"
remote="$(git -C "$SRC" rev-parse "origin/$BRANCH")"
current="$(cat "$STATE" 2>/dev/null || true)"
# ha a közös Caddyfile-ból (pl. kézi szerkesztéskor) kikerült a blokkunk, telepítsük újra
cf="$(cat "$BASE/run/.caddyfile-path" 2>/dev/null || true)"
if [ -n "$cf" ] && [ -f "$cf" ] && ! grep -q '^# >>> kozlony-figyelo' "$cf"; then
  echo "==> A kozlony-figyelo blokk hiányzik a Caddyfile-ból – visszaállítom."
  FORCE=1
fi
if [ -z "${FORCE:-}" ]; then
  [ "$remote" = "$current" ] && exit 0
  # egy már egyszer elbukott verziót nem próbálunk újra 2 percenként (FORCE=1 felülírja)
  [ "$remote" = "$(cat "$BASE/failed-commit" 2>/dev/null || true)" ] && exit 0
fi

echo "==> Új verzió: ${remote:0:7} (eddig: ${current:0:7})"
git -C "$SRC" reset -q --hard "$remote"

IMAGE="kozlony-figyelo:${remote:0:12}"
echo "==> Image készítése: $IMAGE"
docker build -q -t "$IMAGE" -t kozlony-figyelo:latest "$SRC" >/dev/null

set -a
# shellcheck disable=SC1090
. "$CONF"
set +a
export IMAGE LOCAL_IMAGE=1 APP_DIR="$BASE/run"
COMPOSE_B64="$(base64 -w0 "$SRC/deploy/docker-compose.prod.yml")"
CADDY_B64="$(base64 -w0 "$SRC/deploy/Caddyfile")"
export COMPOSE_B64 CADDY_B64

if bash "$SRC/deploy/remote-deploy.sh"; then
  echo "$remote" > "$STATE"
  rm -f "$BASE/failed-commit"
  # régi image-ek takarítása (az utolsó 3 marad – visszaálláshoz)
  docker images kozlony-figyelo --format '{{.CreatedAt}}|{{.Tag}}' | grep -v '|latest$' | sort -r | tail -n +4 \
    | cut -d'|' -f2 | xargs -r -I{} docker rmi -f "kozlony-figyelo:{}" >/dev/null 2>&1 || true
  exit 0
fi

echo "HIBA: az új verzió (${remote:0:7}) telepítése nem sikerült." >&2
echo "$remote" > "$BASE/failed-commit"
if [ -n "$current" ] && docker image inspect "kozlony-figyelo:${current:0:12}" >/dev/null 2>&1; then
  echo "==> Visszaállás az előző verzióra: ${current:0:7}" >&2
  git -C "$SRC" reset -q --hard "$current"
  IMAGE="kozlony-figyelo:${current:0:12}"
  COMPOSE_B64="$(base64 -w0 "$SRC/deploy/docker-compose.prod.yml")"
  CADDY_B64="$(base64 -w0 "$SRC/deploy/Caddyfile")"
  export IMAGE COMPOSE_B64 CADDY_B64
  bash "$SRC/deploy/remote-deploy.sh" || echo "A visszaállás sem sikerült – nézd meg: journalctl -u kozlony-figyelo-update" >&2
fi
exit 1
