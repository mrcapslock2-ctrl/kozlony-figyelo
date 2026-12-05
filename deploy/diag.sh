#!/usr/bin/env bash
# Csak olvasó diagnosztika: melyik webszerver szolgálja ki a 80/443-as portot, és hogyan.
# Semmit nem módosít.
set -u
echo "=== 80/443-as port"
ss -ltnpH 'sport = :80 or sport = :443' 2>/dev/null | sed 's/  */ /g' | cut -c1-160
for c in $(docker ps --format '{{.Names}}' 2>/dev/null); do
  if docker port "$c" 2>/dev/null | grep -qE '^(80|443)/tcp'; then
    echo "=== Konténer: $c ($(docker inspect -f '{{.Config.Image}}' "$c"))"
    echo "--- Csatolások:"
    docker inspect -f '{{range .Mounts}}{{.Type}} {{.Source}} -> {{.Destination}}{{println}}{{end}}' "$c"
    echo "--- Hálózatok:"
    docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{println}}{{end}}' "$c"
    echo "--- Parancs: $(docker inspect -f '{{.Config.Cmd}} {{.Config.Entrypoint}}' "$c")"
    echo "--- Compose projekt: $(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}} @ {{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$c")"
    cf=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}' "$c")
    if [ -z "$cf" ]; then
      dir=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy"}}{{.Source}}{{end}}{{end}}' "$c")
      [ -n "$dir" ] && cf="$dir/Caddyfile"
    fi
    if [ -n "$cf" ] && [ -f "$cf" ]; then
      echo "--- Caddyfile ($cf):"
      grep -vE '^\s*$' "$cf" | sed 's/\t/  /g' | head -n 60
    fi
  fi
done
