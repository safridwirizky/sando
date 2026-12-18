"""Data awal dan pengelolaan master: OPD Rote Ndao, akun, periode, katalog indikator.

Dipakai perintah CLI (``app/cli.py``) dan uji. Semua fungsi memakai sesi yang diberikan,
hanya ``flush`` -- pemanggil yang menentukan kapan ``commit``. Idempoten: dijalankan ulang
tidak menggandakan data dan tidak menimpa isian yang sudah diubah pengguna (kecuali katalog
indikator, yang memang disegarkan dari ``app/iga.py``; kolom ``panduan`` hanya diisi bila masih
kosong, jadi teks buatan operator sistem tidak tertimpa).
"""
import secrets
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import iga
from . import konstanta as k
from .data_awal import DAFTAR_OPD, KOLOM_KATALOG, SANDI_OPERATOR_BAWAAN, baris_katalog
from .models import OPD, Indikator, Pengguna, Periode
from .security import hash_sandi


# ------------------------------------------------------------------ OPD dan akun

async def isi_opd(db: AsyncSession) -> tuple[list[OPD], int]:
    """Pastikan semua OPD di ``DAFTAR_OPD`` ada. -> (daftar OPD menurut urutan daftar, jumlah baru)."""
    ada = {o.kode: o for o in (await db.execute(select(OPD))).scalars()}
    baru = 0
    for kode, nama in DAFTAR_OPD:
        if kode not in ada:
            ada[kode] = OPD(kode=kode, nama=nama, singkatan=kode)
            db.add(ada[kode])
            baru += 1
    await db.flush()
    return [ada[kode] for kode, _ in DAFTAR_OPD], baru


async def isi_operator(db: AsyncSession, daftar_opd: list[OPD], sandi: str | None) -> int:
    """Satu akun operator per OPD (username = kode huruf kecil) bila belum ada.

    ``sandi`` None membuat akun tanpa kata sandi lokal (hanya masuk lewat Esa Office). Kata sandi
    di-hash terpisah untuk tiap akun (garam berbeda), bukan satu hash yang dibagi.

    Akun resmi OPD ini ditandai ``is_admin_opd`` (boleh mengisi Satuan Perangkat Daerah OPD-nya). Pegawai lain
    yang masuk lewat Esa Office dibuatkan akun operator biasa (tanpa tanda itu) oleh ``esa_akun``.
    """
    menurut_username = {o.kode.lower(): o for o in daftar_opd}
    ada = set((await db.execute(
        select(Pengguna.username).where(Pengguna.username.in_(list(menurut_username))))).scalars())
    dibuat = 0
    for username, opd in menurut_username.items():
        if username in ada:
            continue
        db.add(Pengguna(
            username=username, peran=k.OPERATOR, opd_id=opd.id, nama=f"Operator {opd.nama}"[:200],
            is_admin_opd=True, password_hash=await hash_sandi(sandi) if sandi else None))
        dibuat += 1
    await db.flush()
    return dibuat


async def buat_admin(db: AsyncSession, username: str) -> str | None:
    """Buat administrator dengan kata sandi acak. -> kata sandinya, atau None bila akun sudah ada."""
    if (await db.execute(select(Pengguna.id).where(Pengguna.username == username))).first():
        return None
    sandi = secrets.token_urlsafe(12)
    db.add(Pengguna(username=username, peran=k.ADMIN, nama="Administrator", is_staff=True,
                    is_superuser=True, password_hash=await hash_sandi(sandi)))
    await db.flush()
    return sandi


# ---------------------------------------------------------- periode dan indikator

async def aktifkan_periode(db: AsyncSession, periode: Periode) -> None:
    """Jadikan ``periode`` satu-satunya periode aktif (indeks unik parsial menjaganya)."""
    if periode.aktif:
        return
    await db.execute(update(Periode).where(Periode.aktif.is_(True), Periode.id != periode.id).values(aktif=False))
    periode.aktif = True
    await db.flush()


async def siapkan_periode(
    db: AsyncSession, tahun: int, *, aktifkan: bool = True, window_buka: date | None = None,
    window_tutup: date | None = None, catatan: str = "", pembagi_minimal: int | None = None,
    min_urusan_yandas: int | None = None,
) -> tuple[Periode, bool]:
    """Ambil periode ``tahun`` atau buat baru. -> (periode, apakah baru dibuat).

    Nilai window/catatan hanya dipakai saat membuat; periode yang sudah ada tidak diubah.
    Periode baru menyimpan parameter IID tahunnya (``iga.parameter_iid``: pembagi minimal dan minimal urusan
    wajib pelayanan dasar), kecuali dua nilai itu diberikan eksplisit. Mengaktifkan satu periode
    menonaktifkan periode aktif yang lain."""
    periode = (await db.execute(select(Periode).where(Periode.tahun == tahun))).scalar_one_or_none()
    dibuat = periode is None
    if periode is None:
        pembagi, urusan = iga.parameter_iid(tahun)
        periode = Periode(tahun=tahun, aktif=False, window_buka=window_buka, window_tutup=window_tutup,
                          catatan=catatan, pembagi_minimal=pembagi_minimal or pembagi,
                          min_urusan_yandas=min_urusan_yandas or urusan)
        db.add(periode)
        await db.flush()
    if aktifkan:
        await aktifkan_periode(db, periode)
    return periode, dibuat


async def muat_indikator(db: AsyncSession, periode: Periode) -> int:
    """Isi/segarkan katalog indikator ``periode`` dari ``app/iga.py`` (INSERT ... ON CONFLICT DO UPDATE
    pada (periode, aspek, nomor, sub)). Kolom ``panduan`` hanya diisi bila masih kosong.
    -> jumlah baris katalog."""
    baris = baris_katalog(periode.id)
    stmt = pg_insert(Indikator).values(baris)
    set_: dict[str, Any] = {kolom: stmt.excluded[kolom] for kolom in KOLOM_KATALOG}
    set_["panduan"] = func.coalesce(func.nullif(Indikator.panduan, ""), stmt.excluded.panduan)
    stmt = stmt.on_conflict_do_update(index_elements=["periode_id", "aspek", "nomor", "sub"], set_=set_)
    await db.execute(stmt)
    return len(baris)


# ------------------------------------------------------------------ gabungan

@dataclass
class HasilSeed:
    opd_baru: int
    operator_baru: int
    periode: Periode
    periode_baru: bool
    indikator: int
    sandi_admin: str | None       # None: akun administrator sudah ada


async def jalankan_seed(
    db: AsyncSession, *, tahun: int, admin: str = "admin", sandi_operator: str | None = SANDI_OPERATOR_BAWAAN,
    buat_operator: bool = True,
) -> HasilSeed:
    """OPD, akun operator tiap OPD, periode ``tahun`` (aktif), katalog indikator, dan administrator."""
    daftar_opd, opd_baru = await isi_opd(db)
    operator_baru = await isi_operator(db, daftar_opd, sandi_operator) if buat_operator else 0
    periode, periode_baru = await siapkan_periode(db, tahun, aktifkan=True)
    indikator = await muat_indikator(db, periode)
    sandi_admin = await buat_admin(db, admin)
    return HasilSeed(opd_baru, operator_baru, periode, periode_baru, indikator, sandi_admin)
