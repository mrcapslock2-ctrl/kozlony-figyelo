#!/usr/bin/env bash
# A szerveren fut, a GitHub Actions indítja SSH-n keresztül.
#
# Alapelv: a szerver MÁS OLDALAIT NEM ÉRINTJÜK.
#  - Az app a saját könyvtárában, saját Docker-projektként fut, csak 127.0.0.1-en.
#  - Meglévő nginx/Apache esetén EGYETLEN saját konfigurációs fájlt adunk hozzá a saját
#    domainünkhöz; más fájlhoz nem nyúlunk. Újratöltés előtt konfigurációs teszt fut;
#    hiba esetén a saját fájlunkat visszavonjuk, és a webszerver változatlanul fut tovább.
#  - Ha a domain már egy másik oldal konfigurációjában szerepel, megállunk.
#  - Saját webszervert (Caddy) csak akkor indítunk, ha a 80/443-as port szabad.
#
# Bemenet (környezeti változók): IMAGE, DOMAIN, GHCR_USER, GHCR_TOKEN (vagy LOCAL_IMAGE=1), COMPOSE_B64, CADDY_B64,
# app-beállítások (ANTHROPIC_API_KEY, ADMIN_TOKEN, NTFY_TOPIC, CONTACT_EMAIL, ANTHROPIC_MODEL, EXTRA_ENV),
# opcionális: WEB_MODE (auto|nginx|apache|caddy|caddy-docker|none), APP_PORT (alap: 8740).
set -euo pipefail

APP_DIR="${APP_DIR:-$HOME/kozlony-figyelo}"
APP_PORT="${APP_PORT:-8740}"
WEB_MODE="${WEB_MODE:-auto}"
ETC="${ETC_ROOT:-/etc}"          # tesztekhez felülírható
MARK="# kozlony-figyelo: automatikusan kezelt fájl – a GitHub Actions telepítő írja"
EMAIL="${CONTACT_EMAIL:-admin@${DOMAIN}}"

SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo -n"; fi
log()  { echo "==> $*"; }
fail() { echo "HIBA: $*" >&2; exit 1; }

case "$DOMAIN" in ""|*/*|*" "*) fail "Érvénytelen DOMAIN: '$DOMAIN' (https:// és / nélkül add meg)";; esac

# ---------------------------------------------------------------- Docker
if ! command -v docker >/dev/null 2>&1; then
  log "Docker nincs telepítve – telepítés (get.docker.com)…"
  curl -fsSL https://get.docker.com | $SUDO sh
fi
DOCKER="docker"
if ! docker info >/dev/null 2>&1; then DOCKER="$SUDO docker"; fi
$DOCKER compose version >/dev/null 2>&1 || fail "a 'docker compose' nem érhető el (docker-compose-plugin csomag)."

# ---------------------------------------------------------------- webszerver felismerése
listener() { # ki figyel a megadott porton? folyamatnév, "?" ha foglalt, de nem látszik, ki; üres, ha szabad
  local line
  line="$($SUDO ss -ltnpH "sport = :$1" 2>/dev/null || ss -ltnH "sport = :$1" 2>/dev/null || true)"
  [ -z "$line" ] && return 0
  local name
  name="$(printf '%s\n' "$line" | sed -n 's/.*users:(("\([^"]*\)".*/\1/p' | head -n1)"
  echo "${name:-?}"
}
our_caddy_running() { $DOCKER ps --format '{{.Names}}' 2>/dev/null | grep -q '^kozlony-figyelo-caddy'; }
shared_caddy() { # egy MÁSIK projekt Caddy-konténere, amely a 80-as portot publikálja
  local c
  for c in $($DOCKER ps --format '{{.Names}}' 2>/dev/null); do
    case "$c" in kozlony-figyelo-*) continue ;; esac
    if $DOCKER port "$c" 2>/dev/null | grep -qE '^80/tcp' && \
       $DOCKER inspect -f '{{.Config.Image}}' "$c" 2>/dev/null | grep -qi 'caddy'; then
      echo "$c"; return 0
    fi
  done
}

if [ "$WEB_MODE" = "auto" ]; then
  p80="$(listener 80)"; p443="$(listener 443)"; who="${p80:-$p443}"
  case "$who" in
    "")                 WEB_MODE="caddy" ;;
    "?")                fail "A 80/443-as port foglalt, de nem látom, melyik program használja (kevés jogosultság). Használj root vagy jelszó nélküli sudo-s felhasználót, vagy add meg a WEB_MODE változót." ;;
    nginx*)             WEB_MODE="nginx" ;;
    apache2*|httpd*)    WEB_MODE="apache" ;;
    docker-proxy*)      if our_caddy_running; then WEB_MODE="caddy"
                        elif [ -n "$(shared_caddy)" ]; then WEB_MODE="caddy-docker"
                        else fail "A 80/443-as portot egy másik Docker-konténer használja (nem Caddy). Állítsd be a WEB_MODE változót (nginx/apache/none), vagy szólj."; fi ;;
    caddy*)             fail "A szerveren Caddy fut. Add hozzá a Caddyfile-hoz:  $DOMAIN { reverse_proxy 127.0.0.1:$APP_PORT }  majd állítsd a WEB_MODE változót 'none'-ra." ;;
    *)                  fail "Ismeretlen webszerver figyel a 80/443-as porton ($who). A többi oldal védelmében megállok. Állítsd a WEB_MODE változót 'none'-ra, és irányítsd a domaint a 127.0.0.1:$APP_PORT címre." ;;
  esac
fi
log "Webszerver mód: $WEB_MODE"

# ---------------------------------------------------------------- előzetes ellenőrzés: domain-ütközés
domain_used_elsewhere() { # $1 = konfigurációs könyvtár, $2 = a saját fájlunk
  $SUDO grep -rlsE "^[^#]*(server_name|ServerName|ServerAlias)[[:space:]].*(^|[[:space:]])${DOMAIN//./\\.}([[:space:];]|$)" "$1" 2>/dev/null \
    | grep -v -F "$2" | grep -v '/sites-enabled/kozlony-figyelo' | head -n1 || true
}
CBEGIN="# >>> kozlony-figyelo: automatikusan kezelt blokk – a telepítő írja, kézzel ne szerkeszd"
CEND="# <<< kozlony-figyelo"
if [ "$WEB_MODE" = "caddy-docker" ]; then
  CADDY_C="${CADDY_CONTAINER:-$(shared_caddy)}"
  [ -n "$CADDY_C" ] || fail "Nem találom a meglévő Caddy-konténert."
  CADDYFILE="$($DOCKER inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}' "$CADDY_C")"
  { [ -n "$CADDYFILE" ] && [ -f "$CADDYFILE" ]; } || fail "A(z) $CADDY_C Caddyfile-ja nem egy szerveren lévő fájl – kézi beállítás kell."
  PROXY_NET="$($DOCKER inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{println}}{{end}}' "$CADDY_C" | grep -v '^$' | head -n1)"
  [ -n "$PROXY_NET" ] || fail "Nem találom a(z) $CADDY_C hálózatát."
  log "Meglévő Caddy: $CADDY_C, beállítás: $CADDYFILE, hálózat: $PROXY_NET"
fi
caddy_outside_block() { sed "/^# >>> kozlony-figyelo/,/^# <<< kozlony-figyelo/d" "$CADDYFILE"; }

case "$WEB_MODE" in
  caddy-docker)
    if caddy_outside_block | grep -qE "(^|[[:space:],])${DOMAIN//./\\.}([[:space:],{]|$)"; then
      other="$CADDYFILE"
    else other=""; fi ;;
  nginx)  other="$(domain_used_elsewhere "$ETC/nginx" "kozlony-figyelo.conf")" ;;
  apache) other="$(domain_used_elsewhere "$ETC/apache2" "kozlony-figyelo.conf")$(domain_used_elsewhere "$ETC/httpd" "kozlony-figyelo.conf")" ;;
  *)      other="" ;;
esac
[ -n "$other" ] && fail "A(z) $DOMAIN domain már szerepel egy másik oldal beállításaiban ($other). A többi oldal védelmében semmit nem változtatok."

# ---------------------------------------------------------------- port
port_owner="$(listener "$APP_PORT")"
if [ -n "$port_owner" ] && ! $DOCKER ps --format '{{.Names}} {{.Ports}}' | grep -q "^kozlony-figyelo-app.*127.0.0.1:$APP_PORT->"; then
  fail "A(z) $APP_PORT port foglalt ($port_owner). Adj meg másik portot az APP_PORT változóval."
fi

# ---------------------------------------------------------------- fájlok, beállítások
mkdir -p "$APP_DIR/data"
cd "$APP_DIR"
echo "$COMPOSE_B64" | base64 -d > docker-compose.yml
echo "$CADDY_B64" | base64 -d > Caddyfile
umask 077
{
  echo "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}"
  echo "PUBLIC_URL=https://${DOMAIN}"
  echo "VAPID_SUBJECT=mailto:${EMAIL}"
  [ -n "${ADMIN_TOKEN:-}" ] && echo "ADMIN_TOKEN=${ADMIN_TOKEN}"
  [ -n "${NTFY_TOPIC:-}" ] && echo "NTFY_TOPIC=${NTFY_TOPIC}"
  [ -n "${ANTHROPIC_MODEL:-}" ] && echo "ANTHROPIC_MODEL=${ANTHROPIC_MODEL}"
  [ -n "${EXTRA_ENV:-}" ] && printf '%s\n' "$EXTRA_ENV"
  true
} > .env
umask 022
printf 'IMAGE=%s\nDOMAIN=%s\nAPP_PORT=%s\n' "$IMAGE" "$DOMAIN" "$APP_PORT" > .deploy-env
PROFILE=""
[ "$WEB_MODE" = "caddy" ] && PROFILE="--profile caddy"
FILES="-f docker-compose.yml"
if [ "$WEB_MODE" = "caddy-docker" ]; then
  # az app csatlakozik a meglévő Caddy hálózatához (ahogy a többi app is)
  printf 'services:\n  app:\n    networks: [default, proxy]\nnetworks:\n  proxy:\n    external: true\n    name: %s\n' "$PROXY_NET" > docker-compose.proxy.yml
  FILES="$FILES -f docker-compose.proxy.yml"
else
  rm -f docker-compose.proxy.yml
fi
# shellcheck disable=SC2086
compose() { $DOCKER compose --env-file .deploy-env $FILES $PROFILE "$@"; }

# ---------------------------------------------------------------- app indítása
if [ -n "${LOCAL_IMAGE:-}" ]; then
  log "Helyben készített image: $IMAGE"
else
  log "Bejelentkezés a GitHub csomagtárba…"
  echo "$GHCR_TOKEN" | $DOCKER login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
  log "Image letöltése: $IMAGE"
  compose pull
  $DOCKER logout ghcr.io >/dev/null 2>&1 || true
fi
log "Indítás…"
compose up -d --remove-orphans

log "Ellenőrzés: válaszol-e az app…"
ok=""
for _ in $(seq 1 30); do
  if compose exec -T app python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/status', timeout=3)" 2>/dev/null; then ok=1; break; fi
  sleep 3
done
if [ -z "$ok" ]; then
  echo "Az app nem válaszolt 90 másodpercen belül. Napló:" >&2
  compose logs --tail 80 app >&2
  exit 1
fi
log "Az app fut (127.0.0.1:$APP_PORT)."

# ---------------------------------------------------------------- domain bekötése

install_site() { # $1 = cél, $2 = tartalom, $3 = teszt parancs, $4 = újratöltés, $5.. = engedélyező lépések
  local target="$1" content="$2" test_cmd="$3" reload_cmd="$4"; shift 4
  if $SUDO test -f "$target" && ! $SUDO grep -qF "$MARK" "$target"; then
    fail "$target már létezik, és nem a telepítő hozta létre – nem írom felül."
  fi
  local backup=""
  if $SUDO test -f "$target"; then backup="$(mktemp)"; $SUDO cat "$target" > "$backup"; fi
  printf '%s\n' "$content" | $SUDO tee "$target" >/dev/null
  for step in "$@"; do eval "$SUDO $step" >/dev/null; done
  if ! eval "$SUDO $test_cmd" >/tmp/kozlony-webtest.log 2>&1; then
    log "A webszerver konfigurációs tesztje hibát jelzett – a saját fájlomat visszavonom, más nem változott:"
    cat /tmp/kozlony-webtest.log >&2
    if [ -n "$backup" ]; then $SUDO tee "$target" < "$backup" >/dev/null; else $SUDO rm -f "$target"; fi
    [ -n "${UNDO_ENABLE:-}" ] && eval "$SUDO $UNDO_ENABLE" >/dev/null 2>&1 || true
    exit 1
  fi
  eval "$SUDO $reload_cmd"
}

ensure_certbot() { # $1 = nginx|apache
  command -v certbot >/dev/null 2>&1 && return 0
  if command -v apt-get >/dev/null 2>&1; then
    log "certbot telepítése…"
    $SUDO apt-get update -qq && $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq certbot "python3-certbot-$1" >/dev/null
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y -q certbot "python3-certbot-$1" >/dev/null
  else
    return 1
  fi
}

issue_cert() { # $1 = nginx|apache ; csak a saját domainre kér tanúsítványt
  if $SUDO test -d "$ETC/letsencrypt/live/$DOMAIN"; then log "Van már tanúsítvány: $DOMAIN"; fi
  if ensure_certbot "$1"; then
    $SUDO certbot "--$1" -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect --keep-until-expiring \
      || log "FIGYELEM: a HTTPS-tanúsítvány most nem sikerült (DNS még nem frissült?). Az app http-n elérhető; a következő telepítéskor újra próbálom."
  else
    log "FIGYELEM: certbot nem telepíthető automatikusan – HTTPS nélkül fut. Telepítsd a certbotot, majd futtasd újra a telepítést."
  fi
}

case "$WEB_MODE" in
  nginx)
    if $SUDO test -d "$ETC/nginx/sites-available"; then
      target="$ETC/nginx/sites-available/kozlony-figyelo.conf"; link="$ETC/nginx/sites-enabled/kozlony-figyelo.conf"
      enable_step="ln -sfn $target $link"; UNDO_ENABLE="rm -f $link"
    else
      target="$ETC/nginx/conf.d/kozlony-figyelo.conf"; enable_step="true"; UNDO_ENABLE=""
    fi
    other="$(domain_used_elsewhere "$ETC/nginx" "$target")"
    [ -n "$other" ] && fail "A(z) $DOMAIN domain már szerepel egy másik nginx-oldalban ($other). A többi oldal védelmében megállok."
    # ha a certbot már beírta a 443-as részt, a meglévő fájlt megtartjuk
    if $SUDO test -f "$target" && $SUDO grep -qF "$MARK" "$target" && $SUDO grep -q "proxy_pass http://127.0.0.1:$APP_PORT;" "$target"; then
      log "Az nginx-oldal már be van állítva: $target"
    else
      install_site "$target" "$MARK
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    client_max_body_size 5m;
    location / {
        proxy_pass http://127.0.0.1:$APP_PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}" "nginx -t" "nginx -s reload" "$enable_step"
      log "nginx-oldal hozzáadva: $target"
    fi
    issue_cert nginx
    ;;
  apache)
    if $SUDO test -d "$ETC/apache2/sites-available"; then
      target="$ETC/apache2/sites-available/kozlony-figyelo.conf"; conf_root="$ETC/apache2"
      enable_steps=("a2enmod -q proxy proxy_http" "a2ensite -q kozlony-figyelo"); UNDO_ENABLE="a2dissite -q kozlony-figyelo"
      test_cmd="apache2ctl configtest"; reload_cmd="systemctl reload apache2"
    else
      target="$ETC/httpd/conf.d/kozlony-figyelo.conf"; conf_root="$ETC/httpd"
      enable_steps=("true"); UNDO_ENABLE=""; test_cmd="apachectl configtest"; reload_cmd="systemctl reload httpd"
    fi
    other="$(domain_used_elsewhere "$conf_root" "$target")"
    [ -n "$other" ] && fail "A(z) $DOMAIN domain már szerepel egy másik Apache-oldalban ($other). A többi oldal védelmében megállok."
    if $SUDO test -f "$target" && $SUDO grep -qF "$MARK" "$target" && $SUDO grep -q "127.0.0.1:$APP_PORT/" "$target"; then
      log "Az Apache-oldal már be van állítva: $target"
    else
      install_site "$target" "$MARK
<VirtualHost *:80>
    ServerName $DOMAIN
    ProxyPreserveHost On
    ProxyPass / http://127.0.0.1:$APP_PORT/
    ProxyPassReverse / http://127.0.0.1:$APP_PORT/
</VirtualHost>" "$test_cmd" "$reload_cmd" "${enable_steps[@]}"
      log "Apache-oldal hozzáadva: $target"
    fi
    issue_cert apache
    ;;
  caddy-docker)
    block="$CBEGIN
$DOMAIN {
	encode zstd gzip
	reverse_proxy kozlony-figyelo-app-1:8000
}
$CEND"
    current_block="$(sed -n "/^# >>> kozlony-figyelo/,/^# <<< kozlony-figyelo/p" "$CADDYFILE")"
    if [ "$current_block" = "$block" ]; then
      log "A Caddy-beállítás már tartalmazza a kozlony-figyelo blokkot."
    else
      backup="$CADDYFILE.bak-$(date +%Y%m%d%H%M%S)"
      cp -p "$CADDYFILE" "$backup"
      log "Caddyfile mentése: $backup"
      newconf="$(caddy_outside_block; printf '%s\n' "$block")"
      # helyben írjuk felül (ugyanaz a fájl marad – a konténer így látja a változást)
      printf '%s\n' "$newconf" > "$CADDYFILE"
      if ! $DOCKER exec "$CADDY_C" caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/kozlony-caddy.log 2>&1; then
        cat "$backup" > "$CADDYFILE"
        tail -n 20 /tmp/kozlony-caddy.log >&2
        fail "A Caddy ellenőrzése hibát jelzett – az eredeti beállítást visszaállítottam, a többi oldal változatlanul fut."
      fi
      if ! $DOCKER exec "$CADDY_C" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/kozlony-caddy.log 2>&1; then
        cat "$backup" > "$CADDYFILE"
        $DOCKER exec "$CADDY_C" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || true
        tail -n 20 /tmp/kozlony-caddy.log >&2
        fail "A Caddy újratöltése nem sikerült – az eredeti beállítást visszaállítottam."
      fi
      log "Caddy újratöltve (leállás nélkül): $DOMAIN -> kozlony-figyelo-app-1:8000. A HTTPS-tanúsítványt a Caddy kéri."
    fi
    echo "$CADDYFILE" > .caddyfile-path
    ;;
  caddy)
    log "Nincs más webszerver a 80/443-as porton – a beépített Caddy szolgálja ki a domaint (automatikus HTTPS)."
    ;;
  none)
    log "WEB_MODE=none: a domaint neked kell a 127.0.0.1:$APP_PORT címre irányítanod a webszerveredben."
    ;;
  *) fail "Ismeretlen WEB_MODE: $WEB_MODE" ;;
esac

$DOCKER image prune -f >/dev/null 2>&1 || true

# ---------------------------------------------------------------- külső ellenőrzés (nem kritikus)
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "https://$DOMAIN/api/status" || true)"
if [ "$code" = "200" ]; then
  log "Kész: https://$DOMAIN"
else
  log "Az app fut, de a https://$DOMAIN cím még nem válaszol ($code). Ha most állítottad be a DNS-t, várj pár percet."
fi
