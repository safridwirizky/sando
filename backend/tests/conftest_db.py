"""Fixture basis data (PostgreSQL sungguhan) -- lihat ``tests/conftest.py``.

Semua impor berat ada di dalam fixture, supaya modul ini aman dimuat tanpa SQLAlchemy/FastAPI.
Fixture di sini baru dipakai oleh uji yang memintanya; tanpa ``TEST_DATABASE_URL`` uji itu dilewati.
"""
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

import pytest

from app.config import Settings
from tests.idp_palsu import IdP

SANDI = "RahasiaKuat2026"


def _url_uji() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL belum diatur: uji basis data dilewati "
                    "(mis. postgresql+asyncpg://postgres:postgres@localhost:5432/sando_uji)")
    from app.config import normalkan_url_db
    from sqlalchemy.engine import make_url

    nama = (make_url(normalkan_url_db(url)).database or "").lower()
    if not nama.endswith(("_uji", "_test")):
        pytest.exit(f"TEST_DATABASE_URL harus menunjuk ke basis data bernama '..._uji' atau '..._test' "
                    f"(sekarang: {nama!r}); basis data ini DIKOSONGKAN setiap uji.", returncode=2)
    return normalkan_url_db(url)


@pytest.fixture(scope="session")
async def engine() -> AsyncIterator[Any]:
    """Satu engine per sesi uji; skema dibuat dari model (``create_all``). Kecocokan model dengan
    migrasi Alembic diuji terpisah di ``test_migrasi.py``."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.models import Base

    mesin = create_async_engine(_url_uji(), pool_pre_ping=True)
    async with mesin.begin() as sambungan:
        await sambungan.run_sync(Base.metadata.drop_all)
        await sambungan.run_sync(Base.metadata.create_all)
    yield mesin
    async with mesin.begin() as sambungan:
        await sambungan.run_sync(Base.metadata.drop_all)
    await mesin.dispose()


@pytest.fixture
async def session_factory(engine: Any) -> AsyncIterator[Any]:
    """Pabrik sesi; seluruh tabel dikosongkan setelah tiap uji."""
    from sqlalchemy import text

    from app.db import buat_session_factory
    from app.models import Base

    yield buat_session_factory(engine)
    tabel = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with engine.begin() as sambungan:
        await sambungan.execute(text(f"TRUNCATE {tabel} RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db(session_factory: Any) -> AsyncIterator[Any]:
    """Sesi untuk menyiapkan dan memeriksa data langsung. Permintaan API memakai sesinya sendiri,
    jadi objek di sesi ini bisa basi: periksa ulang dengan ``await db.refresh(obj)`` atau query baru."""
    async with session_factory() as sesi:
        yield sesi


@pytest.fixture
def buat_app(cfg: Settings, session_factory: Any, idp: IdP) -> Callable[..., Any]:
    """Pabrik aplikasi FastAPI uji: ``buat_app(**ubah_setelan)``. Esa Office tiruan terpasang
    sebagai transport; SSO baru menyala bila ``esa_issuer`` diisi lewat ``ubah_setelan``."""
    from app.main import create_app
    from app.storage import PenyimpananLokal

    def pabrik(*, esa: bool = False, **ubah: Any) -> Any:
        # Setelan dasar lebih dulu, lalu (bila SSO diminta) isian Esa Office tiruan sebagai
        # nilai awal; ``ubah`` selalu menang, jadi uji bisa menimpa mis. ``esa_tautkan_nip``.
        dasar = replace(
            cfg, esa_issuer=idp.issuer, esa_client_id=idp.CLIENT_ID, esa_client_secret=idp.CLIENT_SECRET,
            esa_redirect_uri=idp.redirect_uri, esa_frontend_url="http://localhost:5173/",
            esa_timeout=5.0) if esa else cfg
        setelan = replace(dasar, **ubah)
        return create_app(setelan, session_factory=session_factory, esa_transport=idp,
                          penyimpanan=PenyimpananLokal(setelan.media_root))

    return pabrik


@pytest.fixture
async def buat_klien(buat_app: Callable[..., Any]) -> AsyncIterator[Callable[..., Any]]:
    """Klien HTTP untuk aplikasi uji (tanpa jaringan): ``klien = buat_klien(esa=True)``. Tiap
    klien punya cookie jar sendiri, jadi dua klien = dua browser; semuanya ditutup sesudah uji."""
    import httpx

    dibuat: list[Any] = []

    def pabrik(**ubah: Any) -> Any:
        klien = httpx.AsyncClient(transport=httpx.ASGITransport(app=buat_app(**ubah)),
                                  base_url="http://testserver")
        dibuat.append(klien)
        return klien

    yield pabrik
    for klien in dibuat:
        await klien.aclose()


@pytest.fixture
async def klien(buat_klien: Callable[..., Any]) -> Any:
    """Satu klien HTTP untuk aplikasi uji standar (SSO mati)."""
    return buat_klien()
