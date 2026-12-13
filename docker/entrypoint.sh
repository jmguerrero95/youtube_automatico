#!/bin/sh
# Entrypoint: ajusta UID/GID del usuario app y cede privilegios.
set -eu

PUID="${STUDIO_UID:-1000}"
PGID="${STUDIO_GID:-1000}"

if [ "$(id -u)" = "0" ]; then
    if id app >/dev/null 2>&1; then
        groupmod -o -g "$PGID" app 2>/dev/null || true
        usermod -o -u "$PUID" app 2>/dev/null || true
    fi
    mkdir -p /app/data
    if ! chown -R app:app /app/data 2>/dev/null; then
        echo "[entrypoint] AVISO: no se pudo cambiar el propietario de /app/data" >&2
    fi
    exec gosu app "$@"
fi

exec "$@"
