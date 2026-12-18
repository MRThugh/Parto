#!/bin/sh
set -eu

APP_BIN="/opt/parto/parto"

if [ ! -x "${APP_BIN}" ]; then
    echo "Parto error: executable not found at ${APP_BIN}" >&2
    exit 127
fi

exec "${APP_BIN}" "$@"
