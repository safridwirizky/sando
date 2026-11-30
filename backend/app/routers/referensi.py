"""Data acuan: OPD, periode, dan indikator."""
from fastapi import APIRouter
from sqlalchemy import select

from .. import konstanta as k
from ..deps import Db, PenggunaLogin
from ..layanan import periode_dari_id
from ..models import OPD, Indikator, Periode
from ..schemas import IndikatorOut, OPDRingkas, PeriodeOut

router = APIRouter(tags=["referensi"])


@router.get("/opd", response_model=list[OPDRingkas])
async def daftar_opd(_: PenggunaLogin, db: Db) -> list[OPD]:
    return list((await db.execute(
        select(OPD).where(OPD.aktif.is_(True)).order_by(OPD.nama))).scalars())


@router.get("/periode", response_model=list[PeriodeOut])
async def daftar_periode(_: PenggunaLogin, db: Db) -> list[Periode]:
    return list((await db.execute(select(Periode).order_by(Periode.tahun.desc()))).scalars())


@router.get("/indikator", response_model=list[IndikatorOut])
async def daftar_indikator(_: PenggunaLogin, db: Db, periode_id: int | None = None) -> list[Indikator]:
    periode = await periode_dari_id(db, periode_id)
    return list((await db.execute(
        select(Indikator).where(Indikator.periode_id == periode.id, Indikator.aktif.is_(True))
        .order_by(Indikator.nomor, Indikator.sub))).scalars())
