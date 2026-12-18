"""Aplikasi FastAPI SANDO.

Jalankan (dari folder backend/)::

    uv run fastapi dev app/main.py                       # pengembangan
    uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers   # produksi

``create_app`` menerima ketergantungan yang bisa diganti (sesi basis data, transport HTTP
Esa Office, penyimpanan berkas) supaya uji tidak butuh jaringan atau Cloudflare R2.
Pemeriksaan konfigurasi (mis. SECRET_KEY kuat di produksi) dilakukan saat aplikasi mulai
berjalan, bukan saat modul diimpor.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings
from .db import buat_engine, buat_session_factory
from .esa_office import EsaOfficeError, KlienEsaOffice, Transport
from .middleware import BatasUkuranBadan, HeaderKeamanan
from .routers import api_router
from .storage import Penyimpanan, buat_penyimpanan


def _teks_aman(nilai: object) -> str:
    """Teks yang pasti bisa dikodekan ke UTF-8 (surrogate tunggal dari JSON ``"\\ud800"`` diganti ``?``)."""
    return str(nilai).encode("utf-8", "replace").decode("utf-8")


async def galat_validasi(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Galat validasi 422 berbentuk bawaan FastAPI, ``{"detail": [{"type", "loc", "msg"}]}``, tanpa ``input``.

    ``input`` memantulkan isian pengguna (mis. kata sandi) kembali ke respons. Bila isiannya surrogate
    tunggal (JSON ``"\\ud800"``), respons galat bawaan itu sendiri gagal dikodekan ke UTF-8 dan jadi HTTP 500.
    Frontend hanya membaca ``msg`` (lihat ``extractError`` di ``frontend/src/api.ts``).
    """
    detail = [
        {"type": e["type"],
         "loc": [x if isinstance(x, int) else _teks_aman(x) for x in e["loc"]],
         "msg": _teks_aman(e["msg"])}
        for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


def create_app(
    cfg: Settings | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    esa_transport: Transport | None = None,
    penyimpanan: Penyimpanan | None = None,
) -> FastAPI:
    cfg = cfg or Settings.dari_lingkungan()
    mesin = None
    if session_factory is None:
        mesin = buat_engine(cfg)
        session_factory = buat_session_factory(mesin)

    @asynccontextmanager
    async def lifespan(aplikasi: FastAPI) -> AsyncIterator[None]:
        cfg.pastikan_valid()
        esa: KlienEsaOffice = aplikasi.state.esa
        if esa.aktif:
            # SSO yang salah konfigurasi tidak menghentikan aplikasi (login lokal administrator
            # tetap perlu bisa dipakai), tetapi kesalahannya harus terlihat di log sejak awal.
            try:
                esa.konfigurasi()
            except EsaOfficeError as e:
                esa.laporkan(e)
        yield
        if mesin is not None:
            await mesin.dispose()

    app = FastAPI(
        title="SANDO Rote Ndao", version="2.0.0", lifespan=lifespan,
        docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
    )
    app.state.cfg = cfg
    app.state.session_factory = session_factory
    app.state.esa = KlienEsaOffice(cfg, esa_transport)
    app.state.penyimpanan = penyimpanan or buat_penyimpanan(cfg)
    app.add_exception_handler(RequestValidationError, galat_validasi)   # type: ignore[arg-type]

    # Urutan pemasangan: yang terakhir dipasang berada paling luar.
    app.add_middleware(BatasUkuranBadan, maks_berkas=cfg.maks_ukuran_berkas)
    app.add_middleware(HeaderKeamanan, hsts=not cfg.debug)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_origin_regex=cfg.cors_origin_regex,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
        expose_headers=["Content-Disposition"],     # dibaca frontend untuk nama berkas unduhan
    )
    if not cfg.debug and cfg.ssl_redirect:
        app.add_middleware(HTTPSRedirectMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))

    app.include_router(api_router, prefix="/api")

    if cfg.debug and not cfg.r2_aktif:
        # Berkas unggahan dilayani dari folder lokal hanya saat pengembangan; di produksi
        # berkas ada di R2 dan diunduh lewat URL bertanda tangan.
        if not cfg.r2_endpoint_url:
            cfg.media_root.mkdir(parents=True, exist_ok=True)
            app.mount("/media", StaticFiles(directory=cfg.media_root), name="media")
    return app


app = create_app()
