"""Fixture bersama.

Hanya pytest, stdlib, ``app.config`` dan Esa Office tiruan yang diimpor di tingkat modul; uji murni
(skor, docx, protokol OIDC) tetap bisa jalan tanpa SQLAlchemy, FastAPI, atau PostgreSQL. Fixture
yang membutuhkannya mengimpor di dalam fungsi, dan fixture basis data ada di ``tests/conftest_db.py``
(mesin, sesi, klien HTTP) dan ``tests/conftest_api.py`` (data awal dan pengguna baku), keduanya
didaftarkan lewat ``pytest_plugins``, supaya berkas ini tetap ringan.

Uji yang menyentuh basis data memakai PostgreSQL sungguhan (tipe JSONB, indeks unik parsial, dan
ON CONFLICT tidak punya padanan di SQLite). Atur ``TEST_DATABASE_URL``, mis.::

    TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/sando_uji uv run pytest

Basis data itu DIKOSONGKAN setiap uji dan wajib bernama ``..._uji`` / ``..._test`` -- jangan
mengarahkannya ke data sungguhan. Tanpa variabel itu, uji berbasis data dilewati.
"""
from dataclasses import replace
from pathlib import Path

import pytest

from app.config import Settings
from tests.idp_palsu import IdP

pytest_plugins = ["tests.conftest_db", "tests.conftest_api"]

FRONTEND = "http://localhost:5173/"


class JamPalsu:
    """Jam monotonik buatan untuk menguji TTL cache tanpa menunggu."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def maju(self, detik: float) -> None:
        self.t += detik


@pytest.fixture(scope="session")
def idp_sesi() -> IdP:
    return IdP()        # membangkitkan kunci RSA: cukup sekali per sesi


@pytest.fixture
def idp(idp_sesi: IdP) -> IdP:
    idp_sesi.reset()
    return idp_sesi


@pytest.fixture
def jam() -> JamPalsu:
    return JamPalsu()


@pytest.fixture
def cfg(tmp_path: Path) -> Settings:
    """Setelan uji: SSO mati, penyimpanan lokal di folder sementara."""
    return Settings(
        debug=True, secret_key="kunci-uji-" + "x" * 40, allowed_hosts=("testserver", "localhost"),
        media_root=tmp_path / "media", db_dikonfigurasi=True)


@pytest.fixture
def cfg_esa(cfg: Settings, idp: IdP) -> Settings:
    """Setelan uji dengan SSO Esa Office menyala dan menunjuk ke Esa Office tiruan."""
    return replace(
        cfg, esa_issuer=idp.issuer, esa_client_id=idp.CLIENT_ID, esa_client_secret=idp.CLIENT_SECRET,
        esa_redirect_uri=idp.redirect_uri, esa_frontend_url=FRONTEND, esa_scope="openid profile",
        esa_algoritma=("RS256", "ES256"), esa_timeout=5.0, esa_tautkan_nip=(),
        esa_petakan_opd_otomatis=True, esa_login_lokal=True)
