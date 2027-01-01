#!/bin/sh
set -e

mkdir -p /app/data /app/logs

# Harden a mounted .env if present (compose usually injects via env_file, but
# operators sometimes bind-mount secrets into the container).
if [ -f /app/.env ]; then
  if chmod 600 /app/.env 2>/dev/null; then
    :
  else
    mode=$(stat -c '%a' /app/.env 2>/dev/null || stat -f '%Lp' /app/.env 2>/dev/null || echo unknown)
    case "$mode" in
      600|400) ;;
      *)
        echo "WARNING: /app/.env permissions are $mode (prefer chmod 600 .env on the host)" >&2
        ;;
    esac
  fi
fi

if [ "$(id -u)" = "0" ]; then
  # Bind mounts often arrive as root-owned on the host; fix for the non-root bot user.
  chown -R bot:bot /app/data /app/logs || true
  exec gosu bot "$@"
fi

exec "$@"
