"""Konfigurasi aplikasi: dibaca dari variabel lingkungan dan ``backend/.env``.

Sengaja hanya memakai stdlib dan python-dotenv (tanpa SQLAlchemy atau
pydantic-settings) supaya modul ini bisa diimpor alat apa pun -- Alembic, CLI,
uji -- tanpa menyeret dependensi lain.

Pembacaan (``Settings.dari_lingkungan``) tidak melempar galat kebijakan; aturan
seperti "SECRET_KEY wajib kuat di produksi" diperiksa di ``Settings.masalah``
dan ditegakkan saat aplikasi mulai berjalan (lihat ``app.main``), bukan saat
modul diimpor. Hanya nilai yang bentuknya salah (mis. angka yang bukan angka)
yang langsung menghentikan pembacaan, dengan pesan yang menyebut nama variabelnya.
"""
import math
import os
import re
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path
from typing import Self
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from dotenv import dotenv_values, load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# WITA (UTC+8) tidak mengenal DST; selisih tetap menghindari ketergantungan tzdata.
WITA = timezone(timedelta(hours=8), "WITA")

SECRET_KEY_BAWAAN = "ganti-ini-sebelum-produksi"
MAKS_UKURAN_BERKAS = 1024 * 1024          # 1 MiB per berkas bukti (aturan lama tetap)
URL_DB_LOKAL = "postgresql+asyncpg://postgres:postgres@localhost:5432/simonda"

# Kunci yang menentukan infrastruktur mana yang dipakai: backend/.env proyek ini
# harus selalu menang atas variabel yang sudah di-export di shell, supaya variabel
# nyasar dari proyek lain di mesin yang sama (mis. DATABASE_URL) tidak diam-diam
# membelokkan SANDO ke database/penyimpanan yang salah. Kunci lain mengikuti
# perilaku bawaan python-dotenv (shell menang), sehingga
# `ALLOWED_HOSTS=...,testserver pytest` tetap bekerja.
_KUNCI_INFRASTRUKTUR = (
    "DATABASE_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET_NAME", "R2_ENDPOINT_URL",
)
_BENAR = frozenset({"1", "true", "yes", "on"})
# postgres, postgresql, dan postgresql+<driver> (psycopg, psycopg2, pg8000, asyncpg, ...).
_SKEMA_POSTGRES = re.compile(r"postgres(?:ql)?(?:\+\w+)?")


class ConfigError(RuntimeError):
    """Konfigurasi salah; pesannya ditulis untuk operator server."""


# --------------------------------------------------------------- pembaca env

def _env(nama: str, bawaan: str = "") -> str:
    return os.getenv(nama, bawaan).strip()


def _env_bool(nama: str, bawaan: bool) -> bool:
    """1/true/yes/on (huruf besar-kecil bebas) = benar; nilai lain = salah; kosong atau tidak
    ada = bawaan (supaya ``KUNCI=`` di templat .env tidak diam-diam membalik bawaan)."""
    mentah = _env(nama)
    return mentah.lower() in _BENAR if mentah else bawaan


def _env_daftar(nama: str, bawaan: str = "") -> tuple[str, ...]:
    return tuple(x.strip() for x in os.getenv(nama, bawaan).split(",") if x.strip())


def _env_angka[T: (int, float)](nama: str, bawaan: T, tipe: type[T]) -> T:
    """Angka dari .env: kosong = bawaan; selain angka > 0 menghentikan pembacaan."""
    mentah = _env(nama)
    if not mentah:
        return bawaan
    try:
        nilai = tipe(mentah)
    except ValueError:
        raise ConfigError(f"{nama} harus berupa angka (isi sekarang: {mentah!r}).") from None
    if not nilai > 0 or (isinstance(nilai, float) and not math.isfinite(nilai)):
        raise ConfigError(f"{nama} harus berupa angka terhingga lebih dari 0 (isi sekarang: {mentah!r}).")
    return nilai


def muat_dotenv(berkas: Path | None = None) -> None:
    """Muat ``backend/.env`` (bila ada); kunci infrastruktur di sana selalu menang."""
    berkas = berkas or BASE_DIR / ".env"
    load_dotenv(berkas)
    isi = dotenv_values(berkas)
    for kunci in _KUNCI_INFRASTRUKTUR:
        if kunci in isi:
            os.environ[kunci] = isi[kunci] or ""


# --------------------------------------------------------------- URL basis data

def _lokal(host: str | None) -> bool:
    return not host or host in {"localhost", "127.0.0.1", "::1"} or host.startswith("/")


def normalkan_url_db(url: str, *, wajib_ssl: bool = False) -> str:
    """Ubah URL Postgres gaya libpq/Neon menjadi URL SQLAlchemy untuk asyncpg.

    - ``postgres://``, ``postgresql://``, dan ``postgresql+<driver>://`` (psycopg, psycopg2, ...)
      menjadi ``postgresql+asyncpg://``. Hanya asyncpg yang dipasang, dan SQLAlchemy 2.1 membaca
      ``postgresql://`` polos sebagai psycopg 3, jadi URL yang tidak diubah gagal dengan
      ``No module named 'psycopg'``;
    - ``?sslmode=`` (libpq) menjadi ``?ssl=`` (asyncpg);
    - ``channel_binding`` dibuang (hanya dikenal libpq; asyncpg menolaknya);
    - ``wajib_ssl``: tambahkan ``ssl=require`` bila URL tidak menyebut SSL dan
      host-nya bukan mesin lokal (perilaku lama: DATABASE_URL selalu ber-SSL).
    """
    url = url.strip()
    bagian = urlsplit(url)
    if not _SKEMA_POSTGRES.fullmatch(bagian.scheme):
        return url
    kueri = [(k, v) for k, v in parse_qsl(bagian.query, keep_blank_values=True)
             if k != "channel_binding"]
    kueri = [("ssl", v) if k == "sslmode" else (k, v) for k, v in kueri]
    if wajib_ssl and not any(k == "ssl" for k, _ in kueri) and not _lokal(bagian.hostname):
        kueri.append(("ssl", "require"))
    return urlunsplit(("postgresql+asyncpg", bagian.netloc, bagian.path,
                       urlencode(kueri), bagian.fragment))


def _url_dari_bagian() -> str | None:
    """Rakit URL dari DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT (blok lama)."""
    nama = _env("DB_NAME")
    if not nama:
        return None
    akun = quote(_env("DB_USER"), safe="")
    sandi = _env("DB_PASSWORD")
    if sandi:
        akun = f"{akun}:{quote(sandi, safe='')}"
    kredensial = f"{akun}@" if akun else ""
    url = f"postgresql+asyncpg://{kredensial}{_env('DB_HOST', 'localhost')}:{_env('DB_PORT', '5432')}/{quote(nama, safe='')}"
    ssl = _env("DB_SSL")
    return f"{url}?ssl={quote(ssl, safe='')}" if ssl else url


# --------------------------------------------------------------- Settings

@dataclass(frozen=True)
class Settings:
    debug: bool = False
    secret_key: str = SECRET_KEY_BAWAAN
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    cors_origin_regex: str = r"^https://.*\.vercel\.app$"
    ssl_redirect: bool = True              # hanya berlaku bila debug mati
    token_jam: int = 12                    # masa berlaku token akses

    database_url: str = URL_DB_LOKAL
    db_dikonfigurasi: bool = False         # DATABASE_URL atau DB_NAME diisi
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pgbouncer: bool = False             # pooler mode transaksi (Neon "-pooler", PgBouncer)

    media_root: Path = BASE_DIR / "media"  # penyimpanan lokal (dev); tampil di /media bila debug
    maks_ukuran_berkas: int = MAKS_UKURAN_BERKAS
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = ""
    r2_endpoint_url: str = ""              # https://<account_id>.r2.cloudflarestorage.com

    # SSO Esa Office (OpenID Connect, Authorization Code + PKCE). Menyala bila
    # esa_issuer diisi; kosong = hanya login lokal. Lihat app/esa_office.py.
    esa_issuer: str = ""
    esa_client_id: str = ""
    esa_client_secret: str = ""            # hanya boleh ada di sisi server
    esa_redirect_uri: str = ""             # https://<backend>/api/auth/esa/callback
    esa_frontend_url: str = ""             # alamat frontend SANDO
    esa_scope: str = "openid profile"
    esa_algoritma: tuple[str, ...] = ("RS256", "ES256")   # hanya algoritma asimetris
    esa_timeout: float = 8.0               # detik
    # NIP verifikator/admin lama (berkata sandi lokal) yang boleh ditautkan otomatis
    # ke akun Esa Office dengan NIP yang sama.
    esa_tautkan_nip: tuple[str, ...] = ()
    # True: OPD diisi otomatis (esa_id) bila nama perangkat daerah cocok persis dengan
    # tepat satu OPD; False: hanya OPD yang esa_id-nya sudah diisi admin.
    esa_petakan_opd_otomatis: bool = True
    # True: kata sandi lokal tetap boleh bagi semua akun; False: hanya administrator
    # (cadangan bila Esa Office mati) selama SSO menyala.
    esa_login_lokal: bool = True

    @property
    def esa_aktif(self) -> bool:
        return bool(self.esa_issuer)

    @property
    def r2_aktif(self) -> bool:
        return bool(self.r2_bucket_name)

    @property
    def cookie_aman(self) -> bool:
        """Cookie ber-flag Secure di luar mode debug (HTTP lokal tidak mengirimnya)."""
        return not self.debug

    @classmethod
    def dari_lingkungan(cls, env_file: Path | None = None) -> Self:
        muat_dotenv(env_file)
        debug = _env_bool("DEBUG", False)

        dsn = _env("DATABASE_URL")
        if dsn:
            # Postgres terkelola (mis. Neon): SSL diwajibkan, seperti sebelumnya.
            url_db, db_dikonfigurasi = normalkan_url_db(dsn, wajib_ssl=True), True
        elif (dari_bagian := _url_dari_bagian()) is not None:
            url_db, db_dikonfigurasi = dari_bagian, True
        else:
            url_db, db_dikonfigurasi = URL_DB_LOKAL, False

        return cls(
            debug=debug,
            secret_key=os.getenv("SECRET_KEY", SECRET_KEY_BAWAAN),
            allowed_hosts=_env_daftar("ALLOWED_HOSTS", "localhost,127.0.0.1"),
            cors_origins=_env_daftar("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"),
            ssl_redirect=_env_bool("SSL_REDIRECT", True),
            database_url=url_db,
            db_dikonfigurasi=db_dikonfigurasi,
            db_pool_size=_env_angka("DB_POOL_SIZE", 5, int),
            db_max_overflow=_env_angka("DB_MAX_OVERFLOW", 10, int),
            db_pgbouncer=_env_bool("DB_PGBOUNCER", False),
            media_root=Path(_env("MEDIA_ROOT") or BASE_DIR / "media"),
            r2_access_key_id=_env("R2_ACCESS_KEY_ID"),
            r2_secret_access_key=_env("R2_SECRET_ACCESS_KEY"),
            r2_bucket_name=_env("R2_BUCKET_NAME"),
            r2_endpoint_url=_env("R2_ENDPOINT_URL"),
            esa_issuer=_env("ESA_OFFICE_ISSUER"),
            esa_client_id=_env("ESA_OFFICE_CLIENT_ID"),
            esa_client_secret=_env("ESA_OFFICE_CLIENT_SECRET"),
            esa_redirect_uri=_env("ESA_OFFICE_REDIRECT_URI"),
            esa_frontend_url=_env("ESA_OFFICE_FRONTEND_URL"),
            esa_scope=_env("ESA_OFFICE_SCOPE") or "openid profile",
            esa_algoritma=_env_daftar("ESA_OFFICE_ALGORITMA", "RS256,ES256"),
            esa_timeout=_env_angka("ESA_OFFICE_TIMEOUT", 8.0, float),
            esa_tautkan_nip=_env_daftar("ESA_OFFICE_TAUTKAN_NIP"),
            esa_petakan_opd_otomatis=_env_bool("ESA_OFFICE_PETAKAN_OPD_OTOMATIS", True),
            esa_login_lokal=_env_bool("ESA_OFFICE_LOGIN_LOKAL", True),
        )

    def masalah_url_db(self) -> str | None:
        """Pesan bila URL basis data bukan PostgreSQL (satu-satunya yang didukung), selain itu None.
        URL-nya sengaja tidak dicetak: bisa memuat kata sandi."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return None
        return ("DATABASE_URL harus berupa URL PostgreSQL, mis. postgresql://pengguna:sandi@localhost:5432/simonda. "
                "SANDO hanya mendukung PostgreSQL; SQLite dan MySQL tidak bisa dipakai.")

    def masalah(self) -> list[str]:
        """Daftar masalah konfigurasi yang harus diperbaiki sebelum melayani lalu lintas."""
        hasil: list[str] = []
        if (salah_url := self.masalah_url_db()) is not None:
            hasil.append(salah_url)
        if not self.debug:
            if self.secret_key == SECRET_KEY_BAWAAN or len(self.secret_key) < 32:
                hasil.append(
                    "SECRET_KEY harus diisi dengan nilai acak minimal 32 karakter bila DEBUG=0. "
                    'Buat dengan: python -c "import secrets; print(secrets.token_urlsafe(50))"')
            if not self.db_dikonfigurasi:
                hasil.append("Basis data belum dikonfigurasi: isi DATABASE_URL atau DB_NAME (dan DB_USER, "
                             "DB_PASSWORD, DB_HOST, DB_PORT) bila DEBUG=0.")
        if self.r2_bucket_name and not (
                self.r2_access_key_id and self.r2_secret_access_key and self.r2_endpoint_url):
            hasil.append("R2_BUCKET_NAME diisi, tetapi R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY dan "
                         "R2_ENDPOINT_URL belum lengkap.")
        return hasil

    def pastikan_valid(self) -> None:
        masalah = self.masalah()
        if masalah:
            raise ConfigError("Konfigurasi tidak valid:\n- " + "\n- ".join(masalah))
