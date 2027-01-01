#!/bin/sh
set -e

mkdir -p /app/data /app/logs

if [ "$(id -u)" = "0" ]; then
  # Bind mounts often arrive as root-owned on the host; fix for the non-root bot user.
  chown -R bot:bot /app/data /app/logs || true
  exec gosu bot "$@"
fi

exec "$@"
