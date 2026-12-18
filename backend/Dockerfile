# syntax=docker/dockerfile:1

# Image backend SANDO (FastAPI + Alembic). Konteks build adalah folder backend/:
#
#   docker build -t sando-api backend
#
# Dipakai oleh docker-compose.yml (lokal) dan Render (Web Service Docker, Root Directory: backend).
# Versi Python mengikuti requires-python di pyproject.toml dan backend/.python-version.

# ---- Tahap 1: pasang dependensi persis menurut uv.lock ke /app/.venv ---------------------------
FROM python:3.14-slim AS pembangun

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install --no-cache-dir "uv==0.11.32"

WORKDIR /app

# Berkas kunci lebih dulu: lapisan ini dipakai ulang selama dependensi tidak berubah.
# --locked menggagalkan build bila uv.lock tidak sesuai pyproject.toml.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# ---- Tahap 2: image akhir (tanpa uv dan tanpa kompiler) ---------------------------------------
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}"
    # MEDIA_ROOT=/data/media

# Berjalan sebagai pengguna biasa, bukan root. /data/media menampung berkas unggahan bila R2 tidak
# dipakai; pasang volume di sana supaya tidak hilang saat kontainer dibuat ulang.
RUN groupadd --gid 10001 sando \
 && useradd --uid 10001 --gid sando --no-create-home --home-dir /app --shell /usr/sbin/nologin sando
 # && mkdir -p /data/media \
 # && chown -R sando:sando /data

WORKDIR /app

COPY --from=pembangun /app/.venv /app/.venv
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# sed membuang CR bila berkas ini ter-checkout dengan akhir baris Windows (CRLF).
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh \
 && chmod 0755 /usr/local/bin/docker-entrypoint.sh \
 && python -m compileall -q app

USER sando
EXPOSE 8000

# Menjalankan migrasi Alembic, lalu uvicorn di $PORT (bawaan 8000). Lihat docker-entrypoint.sh.
ENTRYPOINT ["docker-entrypoint.sh"]
