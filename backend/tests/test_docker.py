"""Berkas Docker: ini bukan uji Docker (tanpa daemon), melainkan penjaga agar berkasnya tidak bergeser
diam-diam ke bentuk yang berbahaya: data Django atau ``.env`` ikut masuk image, kontainer berjalan sebagai
root, compose memakai ``DATABASE_URL`` ke host non-lokal (otomatis ``ssl=require``, padahal PostgreSQL di
compose tanpa SSL), atau berkas yang dibutuhkan Render tersembunyi oleh ``.gitignore``.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

AKAR = Path(__file__).resolve().parents[2]
BACKEND = AKAR / "backend"


def _pola(berkas: Path) -> set[str]:
    return {b.strip() for b in berkas.read_text(encoding="utf-8").splitlines()
            if b.strip() and not b.lstrip().startswith("#")}


def test_dockerignore_menolak_data_dan_rahasia() -> None:
    pola = _pola(BACKEND / ".dockerignore")
    for wajib in ("**/.env", "db.sqlite3*", ".venv", "tests"):
        assert wajib in pola, f"{wajib} hilang dari backend/.dockerignore"


def test_dockerfile_tidak_menyalin_seluruh_konteks_dan_tidak_berjalan_sebagai_root() -> None:
    baris = [b.strip() for b in (BACKEND / "Dockerfile").read_text(encoding="utf-8").splitlines()]
    salin = [b for b in baris if b.upper().startswith("COPY ")]
    assert salin
    assert not [b for b in salin if re.match(r"COPY\s+(--\S+\s+)*\.\s", b, re.IGNORECASE)], \
        "COPY . menyeret db.sqlite3 dan .env ke image; salin berkas yang dibutuhkan saja"
    pengguna = [b.split(None, 1)[1].strip() for b in baris if b.upper().startswith("USER ")]
    assert pengguna and pengguna[-1] not in {"root", "0"}, "kontainer harus berjalan sebagai pengguna biasa"
    assert any(b.upper().startswith("ENTRYPOINT") for b in baris)


def test_entrypoint_sintaks_sh_valid(tmp_path: Path) -> None:
    mentah = (BACKEND / "docker-entrypoint.sh").read_bytes()
    assert mentah.startswith(b"#!/bin/sh")
    assert b'exec "$@"' in mentah
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("sh tidak tersedia")
    salinan = tmp_path / "entrypoint.sh"
    salinan.write_bytes(mentah.replace(b"\r\n", b"\n"))      # checkout Windows (CRLF) tidak jadi alasan gagal
    subprocess.run([sh, "-n", str(salinan)], check=True)


def test_compose_api_menunggu_db_sehat_dan_tidak_memakai_database_url() -> None:
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((AKAR / "docker-compose.yml").read_text(encoding="utf-8"))
    layanan = compose["services"]
    assert set(layanan) == {"db", "api"}
    api = layanan["api"]
    assert api["depends_on"]["db"]["condition"] == "service_healthy"
    env = api["environment"]
    assert "DATABASE_URL" not in env, "URL ke host selain localhost otomatis ssl=require; pakai DB_*"
    assert env["DB_HOST"] == "db"
    for nama, s in layanan.items():
        for port in s.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{nama}: port {port} terbuka ke seluruh jaringan"


@pytest.mark.parametrize("path", ["docker-compose.yml", "backend/Dockerfile", "backend/.dockerignore",
                                  "backend/docker-entrypoint.sh", "docker/initdb/01-basis-data-uji.sql"])
def test_berkas_docker_tidak_diabaikan_git(path: str) -> None:
    git = shutil.which("git")
    if git is None or not (AKAR / ".git").exists():
        pytest.skip("bukan salinan git")
    hasil = subprocess.run([git, "-C", str(AKAR), "check-ignore", "-q", path], capture_output=True)
    assert hasil.returncode == 1, f"{path} diabaikan .gitignore, jadi Render tidak akan menemukannya"
