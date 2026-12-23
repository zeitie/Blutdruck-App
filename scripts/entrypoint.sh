#!/bin/sh
set -e

CERT_DIR="${BLUTDRUCK_CERT_DIR:-/app/certs}"
DATA_DIR="${BLUTDRUCK_DATA_DIR:-/app/data}"
CERT_CN="${BLUTDRUCK_CERT_CN:-blutdruck-app.local}"
CERT_DAYS="${BLUTDRUCK_CERT_DAYS:-825}"
PORT="${BLUTDRUCK_PORT:-443}"

mkdir -p "$CERT_DIR" "$DATA_DIR"

if [ ! -s "$CERT_DIR/cert.pem" ] || [ ! -s "$CERT_DIR/key.pem" ]; then
    echo "Generiere selbstsigniertes SSL-Zertifikat (CN=$CERT_CN) ..."
    openssl req -x509 -newkey rsa:2048 -nodes \
        -keyout "$CERT_DIR/key.pem" \
        -out "$CERT_DIR/cert.pem" \
        -days "$CERT_DAYS" \
        -subj "/CN=$CERT_CN" \
        -addext "subjectAltName=DNS:$CERT_CN,DNS:localhost,IP:127.0.0.1"
    chmod 600 "$CERT_DIR/key.pem"
    echo "Zertifikat erstellt: $CERT_DIR/cert.pem (Fingerprint:)"
    openssl x509 -in "$CERT_DIR/cert.pem" -noout -fingerprint -sha256
fi

export BLUTDRUCK_DB_PATH="${BLUTDRUCK_DB_PATH:-$DATA_DIR/blutdruck.db}"

# Schema einmalig vor dem Fork initialisieren: mehrere Gunicorn-Worker, die
# gleichzeitig initialisieren, kollidieren auf langsamen Dateisystemen
# (z. B. CIFS/NFS) mit "database is locked".
python - "$BLUTDRUCK_DB_PATH" <<'PY'
import sys

from app.db import init_db

init_db(sys.argv[1])
PY

exec gunicorn \
    --bind "0.0.0.0:$PORT" \
    --certfile "$CERT_DIR/cert.pem" \
    --keyfile "$CERT_DIR/key.pem" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    "app:create_app()"
