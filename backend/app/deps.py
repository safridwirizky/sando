"""Dependensi FastAPI: sesi basis data, konfigurasi, dan pengguna yang sedang masuk.

Satu sesi per permintaan. Router memanggil ``await db.commit()`` sendiri sebelum
membalas; perubahan yang tidak di-commit dibatalkan saat sesi ditutup. Commit eksplisit
(bukan di dependensi) sengaja dipilih: saat kode keluar dependensi ber-``yield`` dijalankan
berbeda antarversi FastAPI (sebelum/sesudah balasan terkirim), dan commit tidak boleh
bergantung pada hal itu.
"""
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from .config import Settings
from .esa_office import KlienEsaOffice
from .models import Pengguna
from .security import id_dari_token
from .storage import Penyimpanan

skema_bearer = HTTPBearer(auto_error=False, description="Token akses dari POST /api/auth/masuk")


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as sesi:
        yield sesi


def get_cfg(request: Request) -> Settings:
    return request.app.state.cfg


def get_esa(request: Request) -> KlienEsaOffice:
    return request.app.state.esa


def get_penyimpanan(request: Request) -> Penyimpanan:
    return request.app.state.penyimpanan


Db = Annotated[AsyncSession, Depends(get_db)]
Cfg = Annotated[Settings, Depends(get_cfg)]
Esa = Annotated[KlienEsaOffice, Depends(get_esa)]
Simpanan = Annotated[Penyimpanan, Depends(get_penyimpanan)]


def _tidak_sah() -> HTTPException:
    return HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})


async def pengguna_saat_ini(
    db: Db, cfg: Cfg,
    kredensial: Annotated[HTTPAuthorizationCredentials | None, Depends(skema_bearer)],
) -> Pengguna:
    if kredensial is None:
        raise _tidak_sah()
    pengguna_id = id_dari_token(cfg, kredensial.credentials)
    if pengguna_id is None:
        raise _tidak_sah()
    pengguna = (await db.execute(
        select(Pengguna).options(joinedload(Pengguna.opd))
        .where(Pengguna.id == pengguna_id, Pengguna.is_active.is_(True))
    )).scalar_one_or_none()
    if pengguna is None:
        raise _tidak_sah()
    return pengguna


PenggunaLogin = Annotated[Pengguna, Depends(pengguna_saat_ini)]


async def wajib_verifikator(pengguna: PenggunaLogin) -> Pengguna:
    if not pengguna.bisa_verifikasi:
        raise HTTPException(403, "Hanya verifikator yang boleh melakukan tindakan ini.")
    return pengguna


Verifikator = Annotated[Pengguna, Depends(wajib_verifikator)]
