"""``GET``/``HEAD`` ``/api/health``: pemeriksaan hidup untuk Docker, Render, dan pinger.

Semua uji di sini tanpa basis data: aplikasi dibangun dengan pabrik sesi tanpa mesin, jadi bila rute ini
suatu hari menyentuh basis data, ujinya jatuh. Itu disengaja: pinger tiap 10 menit tidak boleh
membangunkan PostgreSQL terkelola (Neon) yang tidur bila tidak dipakai.
"""
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.main import create_app
from app.storage import PenyimpananLokal


@pytest.fixture
async def klien(cfg: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(cfg, session_factory=async_sessionmaker(), penyimpanan=PenyimpananLokal(cfg.media_root))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


async def test_health_hidup_tanpa_login_dan_tanpa_basis_data(klien: httpx.AsyncClient) -> None:
    r = await klien.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["cache-control"] == "no-store"


async def test_health_menjawab_head_karena_banyak_pinger_memakainya(klien: httpx.AsyncClient) -> None:
    assert (await klien.head("/api/health")).status_code == 200


async def test_openapi_tanpa_operation_id_ganda(klien: httpx.AsyncClient) -> None:
    """GET dan HEAD pada satu rute bersama ID operasi yang sama (FastAPI hanya memperingatkan), dan itu
    merusak pembuat klien OpenAPI; karena itu HEAD didaftarkan terpisah dan disembunyikan dari skema."""
    r = await klien.get("/api/openapi.json")
    assert r.status_code == 200
    ids = [op["operationId"] for jalur in r.json()["paths"].values() for op in jalur.values()]
    assert len(ids) == len(set(ids))


async def test_health_tetap_memeriksa_host(klien: httpx.AsyncClient) -> None:
    """Host yang tidak ada di ALLOWED_HOSTS ditolak, termasuk untuk /api/health. Di Render, isi
    ALLOWED_HOSTS dengan nama layanan (xxx.onrender.com); kalau tidak, pinger pun mendapat 400."""
    r = await klien.get("/api/health", headers={"Host": "penyusup.example.com"})
    assert r.status_code == 400
