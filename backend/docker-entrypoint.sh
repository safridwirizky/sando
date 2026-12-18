#!/bin/sh
# Titik masuk image SANDO.
#
#  1. Menjalankan migrasi Alembic (`alembic upgrade head`), kecuali JALANKAN_MIGRASI=0. Basis data yang
#     baru bangun (PostgreSQL di compose, Neon) dicoba lagi sampai MIGRASI_PERCOBAAN kali (bawaan 10).
#  2. Menjalankan perintah yang diberikan. Tanpa perintah: server uvicorn di $PORT (bawaan 8000).
#     Render mengisi $PORT sendiri; jumlah proses mengikuti WEB_CONCURRENCY (bawaan 1).
#
# Contoh perintah lain, mis. dari docker compose:
#   docker compose exec api python -m app.cli seed --tahun 2027
set -eu

if [ "${JALANKAN_MIGRASI:-1}" = "1" ]; then
    percobaan=0
    maksimal="${MIGRASI_PERCOBAAN:-10}"
    until alembic upgrade head; do
        percobaan=$((percobaan + 1))
        if [ "$percobaan" -ge "$maksimal" ]; then
            echo "[sando] migrasi gagal setelah $percobaan percobaan; berhenti." >&2
            exit 1
        fi
        echo "[sando] migrasi belum berhasil (percobaan $percobaan dari $maksimal); coba lagi dalam 3 detik." >&2
        sleep 3
    done
fi

if [ "$#" -eq 0 ]; then
    # --proxy-headers dan --forwarded-allow-ips: kontainer hanya dijangkau lewat proxy platform (Render,
    # Nginx), yang mengirim X-Forwarded-Proto. Tanpa ini, pengalihan HTTPS aplikasi berputar tanpa henti.
    set -- uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
        --proxy-headers --forwarded-allow-ips "*"
fi

exec "$@"
