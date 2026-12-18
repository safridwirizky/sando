"""Akun operator OPD.

Verifikator/admin ("akun daerah") membuat dan mengelola akun operator OPD ("akun perangkat
daerah") langsung dari SANDO. Akun verifikator/admin sendiri dibuat lewat CLI
(``python -m app.cli pengguna-buat``) -- batas kepercayaan yang lebih tinggi.

Semua ASN boleh masuk lewat Esa Office dan otomatis menjadi operator OPD-nya, tetapi hanya operator yang
ditandai ``is_admin_opd`` (Admin OPD) yang boleh mengisi Satuan Perangkat Daerah OPD-nya (lihat
``PUT /akun-opd/{id}/admin-opd``); tandanya tidak pernah diubah oleh login Esa Office.
"""
from typing import cast

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager

from .. import konstanta as k
from ..deps import Db, Esa, Verifikator
from ..esa_office import KlienEsaOffice
from ..layanan import opd_ringkas, tidak_ditemukan
from ..models import OPD, Pengguna, catat
from ..schemas import AdminOPDIn, AkunOPDIn, AkunOPDOut, PesanOut, ResetSandiIn
from ..security import galat_kebijakan_sandi, hash_sandi

router = APIRouter(prefix="/akun-opd", tags=["akun-opd"])


def akun_ringkas(pengguna: Pengguna, opd: OPD) -> dict:
    return {
        "id": pengguna.id, "username": pengguna.username, "nama": pengguna.nama_tampil,
        "opd": opd_ringkas(opd), "nip": pengguna.nip, "telepon": pengguna.telepon,
        "is_active": pengguna.is_active, "is_admin_opd": pengguna.is_admin_opd,
        "esa_office": bool(pengguna.external_subject),
    }


def wajib_akun_lokal(esa: KlienEsaOffice) -> None:
    """Kata sandi lokal operator tidak berguna bila login lokal dibatasi untuk administrator."""
    if esa.login_lokal_dibatasi:
        raise HTTPException(
            409, "Akun operator dikelola lewat Esa Office; kata sandi lokal tidak dipakai untuk masuk.")


def validasi_sandi(sandi: str, pengguna: Pengguna | None = None) -> None:
    galat = galat_kebijakan_sandi(sandi, pengguna)
    if galat:
        raise HTTPException(400, "; ".join(galat))


async def _operator(db: Db, user_id: int) -> Pengguna:
    pengguna = (await db.execute(
        select(Pengguna).where(Pengguna.id == user_id, Pengguna.peran == k.OPERATOR))).scalar_one_or_none()
    if pengguna is None:
        raise tidak_ditemukan()
    return pengguna


@router.get("", response_model=list[AkunOPDOut])
async def daftar_akun_opd(_: Verifikator, db: Db) -> list[dict]:
    baris = await db.execute(
        select(Pengguna).join(Pengguna.opd).options(contains_eager(Pengguna.opd))
        .where(Pengguna.peran == k.OPERATOR).order_by(OPD.nama, Pengguna.username))
    # INNER JOIN di atas menjamin OPD terisi (kolom FK-nya boleh kosong untuk verifikator/admin).
    return [akun_ringkas(u, cast(OPD, u.opd)) for u in baris.scalars().unique()]


@router.post("", response_model=AkunOPDOut, status_code=201)
async def buat_akun_opd(data: AkunOPDIn, pengguna: Verifikator, db: Db, esa: Esa) -> dict:
    wajib_akun_lokal(esa)
    opd = (await db.execute(
        select(OPD).where(OPD.id == data.opd_id, OPD.aktif.is_(True)))).scalar_one_or_none()
    if opd is None:
        raise tidak_ditemukan()
    if (await db.execute(select(Pengguna.id).where(Pengguna.username == data.username))).first():
        raise HTTPException(400, "Username sudah dipakai.")
    validasi_sandi(data.password)
    baru = Pengguna(username=data.username, peran=k.OPERATOR, opd_id=opd.id, nama=data.nama_depan,
                    nip=data.nip, telepon=data.telepon, is_admin_opd=data.is_admin_opd,
                    password_hash=await hash_sandi(data.password))
    db.add(baru)
    try:
        await db.flush()
    except IntegrityError:                  # balapan dengan permintaan lain yang membuat username sama
        await db.rollback()
        raise HTTPException(400, "Username sudah dipakai.") from None
    catat(db, pengguna, "buat akun operator", baru.id,
          f"{baru.username} ({opd.kode})" + (", Admin OPD" if baru.is_admin_opd else ""))
    await db.commit()
    return akun_ringkas(baru, opd)


@router.put("/{user_id}/admin-opd", response_model=AkunOPDOut)
async def atur_admin_opd(user_id: int, data: AdminOPDIn, pengguna: Verifikator, db: Db) -> dict:
    """Tetapkan atau cabut status Admin OPD (boleh mengisi Satuan Perangkat Daerah OPD-nya). Berlaku untuk
    akun sandi lokal maupun akun yang masuk lewat Esa Office."""
    akun = (await db.execute(
        select(Pengguna).join(Pengguna.opd).options(contains_eager(Pengguna.opd))
        .where(Pengguna.id == user_id, Pengguna.peran == k.OPERATOR))).scalar_one_or_none()
    if akun is None:
        raise tidak_ditemukan()
    akun.is_admin_opd = data.is_admin_opd
    catat(db, pengguna, "jadikan Admin OPD" if data.is_admin_opd else "cabut Admin OPD", akun.id, akun.username)
    await db.commit()
    return akun_ringkas(akun, cast(OPD, akun.opd))


@router.post("/{user_id}/nonaktifkan", response_model=PesanOut)
async def nonaktifkan_akun_opd(user_id: int, pengguna: Verifikator, db: Db) -> dict:
    akun = await _operator(db, user_id)
    akun.is_active = False
    catat(db, pengguna, "nonaktifkan akun operator", akun.id, akun.username)
    await db.commit()
    return {"pesan": f"Akun “{akun.username}” dinonaktifkan."}


@router.post("/{user_id}/aktifkan", response_model=PesanOut)
async def aktifkan_akun_opd(user_id: int, pengguna: Verifikator, db: Db) -> dict:
    akun = await _operator(db, user_id)
    akun.is_active = True
    catat(db, pengguna, "aktifkan akun operator", akun.id, akun.username)
    await db.commit()
    return {"pesan": f"Akun “{akun.username}” diaktifkan."}


@router.post("/{user_id}/reset-sandi", response_model=PesanOut)
async def reset_sandi_akun_opd(user_id: int, data: ResetSandiIn, pengguna: Verifikator,
                               db: Db, esa: Esa) -> dict:
    wajib_akun_lokal(esa)
    akun = await _operator(db, user_id)
    validasi_sandi(data.password, akun)
    akun.password_hash = await hash_sandi(data.password)
    catat(db, pengguna, "reset sandi akun operator", akun.id, akun.username)
    await db.commit()
    return {"pesan": f"Sandi akun “{akun.username}” diperbarui."}
