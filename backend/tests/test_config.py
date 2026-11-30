"""Konfigurasi (app/config.py): pembacaan env, URL basis data, aturan ``masalah``.
Murni (tanpa basis data): ``pytest tests/test_config.py``.

Setiap uji berjalan di lingkungan yang dikosongkan dari semua kunci yang dibaca ``Settings``,
dan selalu menunjuk ke berkas .env sementara, jadi hasilnya tidak bergantung pada shell atau
``backend/.env`` milik pengembang."""
import os
from pathlib import Path
from typing import Any

import pytest

from app import config
from app.config import (
    BASE_DIR, SECRET_KEY_BAWAAN, URL_DB_LOKAL, WITA, ConfigError, Settings, muat_dotenv, normalkan_url_db,
)

KUNCI_ENV = (
    "DEBUG", "SECRET_KEY", "ALLOWED_HOSTS", "CORS_ORIGINS", "SSL_REDIRECT",
    "DATABASE_URL", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT", "DB_SSL",
    "DB_POOL_SIZE", "DB_MAX_OVERFLOW", "DB_PGBOUNCER", "MEDIA_ROOT",
    "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_ENDPOINT_URL",
    "ESA_OFFICE_ISSUER", "ESA_OFFICE_CLIENT_ID", "ESA_OFFICE_CLIENT_SECRET", "ESA_OFFICE_REDIRECT_URI",
    "ESA_OFFICE_FRONTEND_URL", "ESA_OFFICE_SCOPE", "ESA_OFFICE_ALGORITMA", "ESA_OFFICE_TIMEOUT",
    "ESA_OFFICE_TAUTKAN_NIP", "ESA_OFFICE_PETAKAN_OPD_OTOMATIS", "ESA_OFFICE_LOGIN_LOKAL",
)


@pytest.fixture(autouse=True)
def env_bersih(monkeypatch: pytest.MonkeyPatch) -> None:
    for nama in KUNCI_ENV:
        monkeypatch.setenv(nama, "")      # catat nilai asli supaya dipulihkan sesudah uji...
        monkeypatch.delenv(nama)          # ...lalu hapus


@pytest.fixture
def berkas_env(tmp_path: Path) -> Path:
    """Berkas .env yang belum ada: ``dari_lingkungan`` tidak membaca ``backend/.env`` sungguhan."""
    return tmp_path / ".env"


def baca(berkas_env: Path) -> Settings:
    return Settings.dari_lingkungan(berkas_env)


# --------------------------------------------------------------------- normalisasi URL basis data

@pytest.mark.parametrize("masuk,keluar", [
    ("postgres://u:p@h.example/db", "postgresql+asyncpg://u:p@h.example/db"),
    ("postgresql://u:p@h.example:5433/db", "postgresql+asyncpg://u:p@h.example:5433/db"),
    ("postgresql+asyncpg://u:p@h.example/db", "postgresql+asyncpg://u:p@h.example/db"),
    ("  postgres://u@h/db\n", "postgresql+asyncpg://u@h/db"),
])
def test_skema_postgres_menjadi_asyncpg(masuk, keluar):
    assert normalkan_url_db(masuk) == keluar


def test_sslmode_menjadi_ssl_dan_channel_binding_dibuang():
    url = "postgresql://u:p@h.example/db?sslmode=require&channel_binding=require"
    assert normalkan_url_db(url) == "postgresql+asyncpg://u:p@h.example/db?ssl=require"
    assert normalkan_url_db("postgres://u@h/db?application_name=x&sslmode=verify-full") == \
        "postgresql+asyncpg://u@h/db?application_name=x&ssl=verify-full"


@pytest.mark.parametrize("masuk", [
    "postgresql+psycopg://u:p@h.example/db",
    "postgresql+psycopg2://u:p@h.example/db",
    "postgresql+pg8000://u:p@h.example/db",
    "POSTGRESQL+PSYCOPG://u:p@h.example/db",
])
def test_driver_postgres_lain_diganti_asyncpg(masuk):
    """Hanya asyncpg yang dipasang, dan SQLAlchemy 2.1 membaca ``postgresql://`` polos sebagai psycopg 3:
    URL yang lolos tanpa diubah gagal di Alembic dengan ``No module named 'psycopg'``."""
    assert normalkan_url_db(masuk) == "postgresql+asyncpg://u:p@h.example/db"


def test_sslmode_pada_url_psycopg_ikut_diubah():
    assert normalkan_url_db("postgresql+psycopg://u@h.example/db?sslmode=require&channel_binding=require") == \
        "postgresql+asyncpg://u@h.example/db?ssl=require"


@pytest.mark.parametrize("url", ["sqlite+aiosqlite:///x.db", "mysql://u:p@h/db", "bukan url"])
def test_skema_lain_dibiarkan(url):
    assert normalkan_url_db(url) == url


def test_wajib_ssl_hanya_untuk_host_jauh_tanpa_ssl():
    assert normalkan_url_db("postgres://u:p@neon.example/db", wajib_ssl=True) == \
        "postgresql+asyncpg://u:p@neon.example/db?ssl=require"
    for lokal in ("localhost", "127.0.0.1", "[::1]"):
        url = f"postgres://u:p@{lokal}:5432/db"
        assert "ssl=" not in normalkan_url_db(url, wajib_ssl=True), lokal
    assert "ssl=" not in normalkan_url_db("postgres:///db?host=/var/run/postgresql", wajib_ssl=True)
    # pilihan eksplisit (termasuk sslmode gaya libpq) tidak ditimpa
    assert normalkan_url_db("postgres://u@neon.example/db?ssl=disable", wajib_ssl=True).endswith("?ssl=disable")
    assert normalkan_url_db("postgres://u@neon.example/db?sslmode=disable", wajib_ssl=True).endswith("?ssl=disable")


def test_url_dari_bagian_db_dengan_karakter_khusus():
    os.environ.update(DB_NAME="sando", DB_USER="app", DB_PASSWORD="p@ss:w/rd#1", DB_HOST="db.internal",
                      DB_PORT="6543", DB_SSL="require")
    url = config._url_dari_bagian()
    assert url == "postgresql+asyncpg://app:p%40ss%3Aw%2Frd%231@db.internal:6543/sando?ssl=require"
    # SQLAlchemy (bila terpasang) harus membaca kembali kata sandinya persis seperti semula.
    make_url = pytest.importorskip("sqlalchemy.engine").make_url
    assert make_url(url).password == "p@ss:w/rd#1" and make_url(url).host == "db.internal"


def test_url_dari_bagian_bawaan_dan_tanpa_nama():
    assert config._url_dari_bagian() is None                      # DB_NAME kosong
    os.environ["DB_NAME"] = "sando"
    assert config._url_dari_bagian() == "postgresql+asyncpg://localhost:5432/sando"
    os.environ["DB_USER"] = "app"
    assert config._url_dari_bagian() == "postgresql+asyncpg://app@localhost:5432/sando"


# --------------------------------------------------------------------- Settings.dari_lingkungan

def test_bawaan_tanpa_env(berkas_env):
    cfg = baca(berkas_env)
    assert cfg.debug is False
    assert cfg.secret_key == SECRET_KEY_BAWAAN
    assert cfg.database_url == URL_DB_LOKAL and cfg.db_dikonfigurasi is False
    assert cfg.allowed_hosts == ("localhost", "127.0.0.1")
    assert cfg.cors_origins == ("http://localhost:5173", "http://127.0.0.1:5173")
    assert cfg.ssl_redirect is True and cfg.db_pgbouncer is False
    assert (cfg.db_pool_size, cfg.db_max_overflow) == (5, 10)
    assert cfg.media_root == BASE_DIR / "media"
    assert (cfg.esa_aktif, cfg.r2_aktif) == (False, False)
    assert cfg.esa_scope == "openid profile" and cfg.esa_algoritma == ("RS256", "ES256")
    assert cfg.esa_timeout == 8.0 and cfg.esa_tautkan_nip == ()
    assert cfg.esa_petakan_opd_otomatis is True and cfg.esa_login_lokal is True
    assert cfg.cookie_aman is True


@pytest.mark.parametrize("nilai", ["1", "true", "TRUE", " Yes ", "on", "On"])
def test_boolean_benar(nilai, berkas_env):
    os.environ["DEBUG"] = nilai
    cfg = baca(berkas_env)
    assert cfg.debug is True and cfg.cookie_aman is False


@pytest.mark.parametrize("nilai", ["0", "false", "no", "off", "tidak", "2"])
def test_boolean_salah(nilai, berkas_env):
    os.environ["DEBUG"] = nilai
    os.environ["SSL_REDIRECT"] = nilai
    cfg = baca(berkas_env)
    assert cfg.debug is False and cfg.ssl_redirect is False


def test_boolean_kosong_berarti_bawaan(berkas_env):
    """``KUNCI=`` di templat .env tidak boleh membalik bawaan (mis. mematikan login lokal)."""
    os.environ.update(SSL_REDIRECT="", ESA_OFFICE_LOGIN_LOKAL="  ", ESA_OFFICE_PETAKAN_OPD_OTOMATIS="", DEBUG="")
    cfg = baca(berkas_env)
    assert (cfg.ssl_redirect, cfg.esa_login_lokal, cfg.esa_petakan_opd_otomatis, cfg.debug) == \
        (True, True, True, False)


def test_database_url_dinormalkan_dan_mengalahkan_bagian(berkas_env):
    os.environ.update(DATABASE_URL="postgres://u:p@neon.example/sando?sslmode=require&channel_binding=require",
                      DB_NAME="abaikan")
    cfg = baca(berkas_env)
    assert cfg.db_dikonfigurasi is True
    assert cfg.database_url == "postgresql+asyncpg://u:p@neon.example/sando?ssl=require"


def test_database_url_jauh_tanpa_ssl_diwajibkan_ssl(berkas_env):
    os.environ["DATABASE_URL"] = "postgresql://u:p@neon.example/sando"
    assert baca(berkas_env).database_url.endswith("?ssl=require")
    os.environ["DATABASE_URL"] = "postgresql://u:p@localhost/sando"
    assert "ssl=" not in baca(berkas_env).database_url


def test_db_dari_bagian(berkas_env):
    os.environ.update(DB_NAME="sando", DB_USER="app", DB_PASSWORD="rahasia", DB_HOST="db", DB_PORT="5433")
    cfg = baca(berkas_env)
    assert cfg.db_dikonfigurasi is True
    assert cfg.database_url == "postgresql+asyncpg://app:rahasia@db:5433/sando"


def test_daftar_dipisah_koma_dan_dirapikan(berkas_env):
    os.environ.update(ALLOWED_HOSTS=" a.example , ,b.example,", CORS_ORIGINS="https://x.example",
                      ESA_OFFICE_TAUTKAN_NIP="1987, 1990 ,", ESA_OFFICE_ALGORITMA="ES256")
    cfg = baca(berkas_env)
    assert cfg.allowed_hosts == ("a.example", "b.example")
    assert cfg.cors_origins == ("https://x.example",)
    assert cfg.esa_tautkan_nip == ("1987", "1990") and cfg.esa_algoritma == ("ES256",)


def test_angka_diterima_dengan_spasi(berkas_env):
    os.environ.update(DB_POOL_SIZE=" 7 ", DB_MAX_OVERFLOW="3", ESA_OFFICE_TIMEOUT="2.5")
    cfg = baca(berkas_env)
    assert (cfg.db_pool_size, cfg.db_max_overflow, cfg.esa_timeout) == (7, 3, 2.5)


@pytest.mark.parametrize("nama,nilai", [
    ("DB_POOL_SIZE", "banyak"), ("DB_POOL_SIZE", "2.5"), ("DB_POOL_SIZE", "0"), ("DB_POOL_SIZE", "-3"),
    ("DB_MAX_OVERFLOW", "x"), ("ESA_OFFICE_TIMEOUT", "cepat"), ("ESA_OFFICE_TIMEOUT", "0"),
    ("ESA_OFFICE_TIMEOUT", "nan"), ("ESA_OFFICE_TIMEOUT", "inf"), ("ESA_OFFICE_TIMEOUT", "-1"),
])
def test_angka_salah_menyebut_nama_variabel(nama, nilai, berkas_env):
    os.environ[nama] = nilai
    with pytest.raises(ConfigError, match=nama):
        baca(berkas_env)


def test_angka_kosong_berarti_bawaan_dan_bilangan_raksasa_tidak_meledak(berkas_env):
    os.environ["DB_POOL_SIZE"] = ""
    assert baca(berkas_env).db_pool_size == 5
    os.environ["DB_POOL_SIZE"] = "9" * 400                      # int sah; bukan OverflowError
    assert baca(berkas_env).db_pool_size == int("9" * 400)


def test_media_root_dan_esa_dari_env(berkas_env, tmp_path):
    os.environ.update(MEDIA_ROOT=str(tmp_path / "m"), ESA_OFFICE_ISSUER="https://esa.example",
                      ESA_OFFICE_CLIENT_ID="cid", ESA_OFFICE_CLIENT_SECRET="rahasia",
                      ESA_OFFICE_REDIRECT_URI="https://api.example/api/auth/esa/callback",
                      ESA_OFFICE_FRONTEND_URL="https://app.example/", ESA_OFFICE_SCOPE="openid profile nip",
                      ESA_OFFICE_LOGIN_LOKAL="0", ESA_OFFICE_PETAKAN_OPD_OTOMATIS="0")
    cfg = baca(berkas_env)
    assert cfg.media_root == tmp_path / "m"
    assert cfg.esa_aktif and cfg.esa_issuer == "https://esa.example"
    assert cfg.esa_scope == "openid profile nip"
    assert (cfg.esa_login_lokal, cfg.esa_petakan_opd_otomatis) == (False, False)


def test_r2_aktif_bila_bucket_terisi(berkas_env):
    os.environ["R2_BUCKET_NAME"] = "bukti"
    assert baca(berkas_env).r2_aktif is True


def test_wita_utc_plus_8():
    from datetime import datetime, timezone

    assert datetime(2026, 1, 1, tzinfo=timezone.utc).astimezone(WITA).hour == 8
    assert WITA.tzname(None) == "WITA"


# --------------------------------------------------------------------- aturan masalah / pastikan_valid

KUAT = "k" * 32


def produksi(**ubah) -> Settings:
    dasar: dict[str, Any] = dict(debug=False, secret_key=KUAT, db_dikonfigurasi=True)
    return Settings(**(dasar | ubah))


def test_produksi_yang_benar_tanpa_masalah():
    assert produksi().masalah() == []
    produksi().pastikan_valid()                                   # tidak melempar


@pytest.mark.parametrize("kunci", [SECRET_KEY_BAWAAN, "pendek", "k" * 31, ""])
def test_secret_key_lemah_ditolak_di_produksi(kunci):
    masalah = produksi(secret_key=kunci).masalah()
    assert len(masalah) == 1 and "SECRET_KEY" in masalah[0] and "32" in masalah[0]


def test_secret_key_tepat_32_karakter_diterima():
    assert produksi(secret_key="k" * 32).masalah() == []


def test_basis_data_wajib_dikonfigurasi_di_produksi():
    masalah = produksi(db_dikonfigurasi=False).masalah()
    assert len(masalah) == 1 and "DATABASE_URL" in masalah[0]


def test_debug_tidak_menuntut_secret_dan_basis_data():
    assert Settings(debug=True).masalah() == []


def test_r2_setengah_terisi_dilaporkan_meski_debug():
    masalah = Settings(debug=True, r2_bucket_name="bukti", r2_access_key_id="a").masalah()
    assert len(masalah) == 1 and "R2_" in masalah[0]
    lengkap = Settings(debug=True, r2_bucket_name="b", r2_access_key_id="a", r2_secret_access_key="s",
                       r2_endpoint_url="https://x.r2.cloudflarestorage.com")
    assert lengkap.masalah() == []


def test_database_url_psycopg_dari_lingkungan_dipakai_dengan_asyncpg(berkas_env):
    os.environ["DATABASE_URL"] = "postgresql+psycopg://u:p@localhost/sando"
    cfg = baca(berkas_env)
    assert cfg.database_url == "postgresql+asyncpg://u:p@localhost/sando" and cfg.masalah_url_db() is None


@pytest.mark.parametrize("url", ["sqlite:///rahasia.db", "mysql://u:rahasia@h/db", "bukan url"])
def test_url_basis_data_non_postgres_ditolak_tanpa_membocorkan_isinya(berkas_env, url):
    os.environ["DATABASE_URL"] = url
    cfg = baca(berkas_env)
    pesan = cfg.masalah_url_db()
    assert pesan is not None and "PostgreSQL" in pesan and "rahasia" not in pesan and url not in pesan
    assert pesan in cfg.masalah()
    with pytest.raises(ConfigError, match="PostgreSQL") as e:                   # juga di mode debug
        Settings(debug=True, database_url=url, db_dikonfigurasi=True).pastikan_valid()
    assert "rahasia" not in str(e.value)


def test_url_bawaan_dan_url_dari_bagian_selalu_postgres(berkas_env):
    assert baca(berkas_env).masalah_url_db() is None                            # URL_DB_LOKAL
    os.environ["DB_NAME"] = "sando"
    assert baca(berkas_env).masalah_url_db() is None                            # dirakit dari DB_*


def test_pastikan_valid_mengumpulkan_semua_masalah():
    with pytest.raises(ConfigError) as e:
        Settings(debug=False, r2_bucket_name="bukti").pastikan_valid()
    pesan = str(e.value)
    assert pesan.startswith("Konfigurasi tidak valid:")
    assert pesan.count("\n- ") == 3 and "SECRET_KEY" in pesan and "Basis data" in pesan and "R2_" in pesan


# --------------------------------------------------------------------- muat_dotenv

def test_kunci_infrastruktur_di_env_mengalahkan_shell_tetapi_kunci_lain_tidak(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql://dari-berkas/db\nR2_BUCKET_NAME=dari-berkas\n"
                   "SECRET_KEY=dari-berkas\nDEBUG=1\n", encoding="utf-8")
    os.environ.update(DATABASE_URL="postgresql://dari-shell/db", R2_BUCKET_NAME="dari-shell",
                      SECRET_KEY="dari-shell")
    muat_dotenv(env)
    assert os.environ["DATABASE_URL"] == "postgresql://dari-berkas/db"      # infrastruktur: berkas menang
    assert os.environ["R2_BUCKET_NAME"] == "dari-berkas"
    assert os.environ["SECRET_KEY"] == "dari-shell"                          # lainnya: shell menang
    assert os.environ["DEBUG"] == "1"                                        # yang belum ada diisi dari berkas


def test_kunci_infrastruktur_kosong_di_env_mengosongkan_nilai_shell(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=\n", encoding="utf-8")
    os.environ["DATABASE_URL"] = "postgresql://nyasar-dari-proyek-lain/db"
    cfg = Settings.dari_lingkungan(env)
    assert cfg.db_dikonfigurasi is False and cfg.database_url == URL_DB_LOKAL


def test_berkas_env_tidak_ada_tidak_melempar(tmp_path):
    muat_dotenv(tmp_path / "tidak-ada.env")
