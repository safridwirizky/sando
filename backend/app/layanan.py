"""Pembantu bersama untuk router: kueri, aturan akses, dan penyusun balasan.

Semua pemuatan data dilakukan di sini secara eksplisit (relasi model ``lazy="raise"``):
inovasi dimuat bersama OPD, periode, nilai SID dan berkas tiap nilai dalam beberapa query
tetap (bukan satu query per baris), sedangkan indikator SID aktif dimuat sekali per periode.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Sequence

from fastapi import HTTPException
from sqlalchemy import Select, false, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload, selectinload

from . import iga
from . import konstanta as k
from .config import WITA
from .models import Indikator, Inovasi, NilaiSID, NilaiSPD, Pengguna, Periode
from .penilaian import NOL, HasilNilai, nilai_inovasi, skor_nilai, verifikasi_efektif
from .storage import Penyimpanan

MAKS_BERKAS_MB_PESAN = "Ukuran berkas melebihi 1 MB. Kecilkan dulu atau kirim tautan."


def hari_ini() -> date:
    return datetime.now(WITA).date()


def tidak_ditemukan() -> HTTPException:
    return HTTPException(404, "Not Found")


# ---------------------------------------------------------------- periode, indikator

async def periode_aktif(db: AsyncSession) -> Periode:
    periode = (await db.execute(
        select(Periode).where(Periode.aktif.is_(True)).limit(1))).scalar_one_or_none()
    if periode is None:
        raise HTTPException(409, "Belum ada periode aktif. Buka Pengaturan dan tetapkan tahun penilaian.")
    return periode


async def periode_dari_id(db: AsyncSession, periode_id: int | None) -> Periode:
    """Periode menurut id, atau periode aktif bila id kosong. Id yang tak ada -> 404."""
    if not periode_id:
        return await periode_aktif(db)
    periode = await db.get(Periode, periode_id)
    if periode is None:
        raise tidak_ditemukan()
    return periode


async def indikator_sid_aktif(db: AsyncSession, periode_ids: set[int]) -> dict[int, list[Indikator]]:
    """Indikator SID aktif tiap periode (urut nomor, sub), dimuat dengan satu query."""
    hasil: dict[int, list[Indikator]] = {pid: [] for pid in periode_ids}
    if not periode_ids:
        return hasil
    baris = await db.execute(
        select(Indikator)
        .where(Indikator.periode_id.in_(periode_ids), Indikator.aspek == k.SID, Indikator.aktif.is_(True))
        .order_by(Indikator.nomor, Indikator.sub))
    for ind in baris.scalars():
        hasil[ind.periode_id].append(ind)
    return hasil


# ---------------------------------------------------------------- inovasi

def kueri_inovasi(pengguna: Pengguna | None) -> Select[Any]:   # Select[Inovasi] di SQLAlchemy 2.1, Select[tuple[Inovasi]] di 2.0
    """Inovasi yang boleh dilihat ``pengguna`` (None = semua), lengkap dengan yang dibutuhkan
    penilaian: OPD, periode, nilai SID, dan berkas tiap nilai."""
    q = (select(Inovasi).join(Inovasi.opd)
         .options(contains_eager(Inovasi.opd), joinedload(Inovasi.periode),
                  selectinload(Inovasi.nilai).selectinload(NilaiSID.daftar_berkas)))
    if pengguna is None or pengguna.bisa_verifikasi:
        return q
    if not pengguna.opd_id:
        return q.where(false())
    return q.where(Inovasi.opd_id == pengguna.opd_id)


async def muat_inovasi(db: AsyncSession, pengguna: Pengguna, inovasi_id: int, *,
                       semua: bool = False) -> Inovasi:
    """Satu inovasi (404 bila tak ada atau bukan milik OPD pengguna), dimuat ULANG dari basis
    data -- aman dipanggil sesudah perubahan di sesi yang sama."""
    q = (kueri_inovasi(None if semua else pengguna)
         .where(Inovasi.id == inovasi_id).execution_options(populate_existing=True))
    inovasi = (await db.execute(q)).unique().scalar_one_or_none()
    if inovasi is None:
        raise tidak_ditemukan()
    return inovasi


async def daftar_inovasi(db: AsyncSession, pengguna: Pengguna | None, *kondisi: Any) -> list[Inovasi]:
    q = (kueri_inovasi(pengguna).where(*kondisi)
         .order_by(Inovasi.diperbarui_pada.desc(), Inovasi.id.desc()))
    return list((await db.execute(q)).scalars().unique().all())


def pastikan_boleh_ubah(pengguna: Pengguna, inovasi: Inovasi) -> None:
    if pengguna.bisa_verifikasi:
        return
    if inovasi.opd_id != pengguna.opd_id:
        raise HTTPException(403, "Inovasi ini milik OPD lain.")
    if not inovasi.bisa_diubah_opd:
        raise HTTPException(
            409, "Inovasi sudah diajukan dan sedang diverifikasi. "
                 "Minta verifikator mengembalikannya bila perlu diubah.")


async def cari_indikator(db: AsyncSession, indikator_id: int, periode_id: int, aspek: str) -> Indikator:
    indikator = (await db.execute(
        select(Indikator).where(Indikator.id == indikator_id, Indikator.periode_id == periode_id,
                                Indikator.aspek == aspek))).scalar_one_or_none()
    if indikator is None:
        raise tidak_ditemukan()
    return indikator


async def ambil_atau_buat_nilai_sid(db: AsyncSession, inovasi_id: int, indikator_id: int) -> NilaiSID:
    """``get_or_create`` yang aman dari balapan: INSERT ... ON CONFLICT DO NOTHING, lalu baca."""
    await db.execute(pg_insert(NilaiSID).values(inovasi_id=inovasi_id, indikator_id=indikator_id)
                     .on_conflict_do_nothing(index_elements=["inovasi_id", "indikator_id"]))
    return (await db.execute(
        select(NilaiSID).where(NilaiSID.inovasi_id == inovasi_id, NilaiSID.indikator_id == indikator_id)
        .options(selectinload(NilaiSID.daftar_berkas)).execution_options(populate_existing=True)
    )).scalar_one()


async def ambil_atau_buat_nilai_spd(db: AsyncSession, periode_id: int, indikator_id: int) -> NilaiSPD:
    await db.execute(pg_insert(NilaiSPD).values(periode_id=periode_id, indikator_id=indikator_id)
                     .on_conflict_do_nothing(index_elements=["periode_id", "indikator_id"]))
    return (await db.execute(
        select(NilaiSPD).where(NilaiSPD.periode_id == periode_id, NilaiSPD.indikator_id == indikator_id)
        .options(selectinload(NilaiSPD.daftar_berkas)).execution_options(populate_existing=True)
    )).scalar_one()


# ---------------------------------------------------------------- berkas

def ekstensi_berkas(nama: str) -> str:
    return nama.rsplit(".", 1)[-1].lower() if "." in nama else ""


def pastikan_ekstensi_diizinkan(nama_berkas: str, diizinkan: Sequence[str], label: str) -> None:
    if ekstensi_berkas(nama_berkas) not in diizinkan:
        raise HTTPException(
            415, f"Tipe berkas tidak didukung untuk {label}. "
                 f"Format yang diterima: {', '.join(e.upper() for e in diizinkan)}.")


def daftar_berkas_out(nilai: Any, penyimpanan: Penyimpanan) -> list[dict]:
    if nilai is None:
        return []
    return [
        {"id": b.id, "url": penyimpanan.url(b.berkas),
         "nama_asli": b.nama_asli or b.berkas.rsplit("/", 1)[-1],
         "diunggah_pada": b.diunggah_pada}
        for b in nilai.daftar_berkas
    ]


# ---------------------------------------------------------------- penyusun balasan

def parameter_indikator(ind: Indikator, n: NilaiSID | None) -> tuple[str, str, str]:
    """Indikator 33 (Kemanfaatan Inovasi) punya 6 basis ukur alternatif (Lampiran II butir 33
    a-f), masing-masing dengan ambang parameter 1-3 sendiri. Basis "a" ditampilkan sebelum OPD
    memilih basisnya."""
    if ind.nomor == k.NOMOR_KEMANFAATAN:
        basis = (n.basis_ukur if n else "") or "a"
        return iga.PARAMETER_KEMANFAATAN.get(basis, iga.PARAMETER_KEMANFAATAN["a"])
    return ind.parameter_1, ind.parameter_2, ind.parameter_3


def baris_nilai(ind: Indikator, n: NilaiSID | None, penyimpanan: Penyimpanan) -> dict:
    p1, p2, p3 = parameter_indikator(ind, n)
    verifikasi = verifikasi_efektif(n) if n else k.MENUNGGU
    return {
        "indikator_id": ind.id, "kode": ind.kode, "nomor": ind.nomor,
        "variabel": ind.variabel, "nama_indikator": ind.nama,
        "bobot": ind.bobot, "wajib": ind.wajib,
        "parameter_1": p1, "parameter_2": p2, "parameter_3": p3,
        "pilihan": n.pilihan if n else 0,
        "basis_ukur": n.basis_ukur if n else "",
        "skor": skor_nilai(n, ind.bobot) if n else NOL,
        "skor_maks": ind.skor_maks,
        "catatan": n.catatan if n else "",
        "tautan": n.tautan if n else "",
        "nomor_dokumen": n.nomor_dokumen if n else "",
        "tanggal_dokumen": n.tanggal_dokumen if n else None,
        "berkas": daftar_berkas_out(n, penyimpanan),
        "verifikasi": verifikasi,
        "catatan_verifikator": n.catatan_verifikator if (n and verifikasi != k.MENUNGGU) else "",
        "diperbarui_pada": n.diperbarui_pada if n else None,
    }


def susun_bukti(inovasi: Inovasi, indikator_sid: Sequence[Indikator], penyimpanan: Penyimpanan) -> list[dict]:
    ada = {n.indikator_id: n for n in inovasi.nilai}
    return [baris_nilai(ind, ada.get(ind.id), penyimpanan) for ind in indikator_sid]


def opd_ringkas(opd: Any) -> dict:
    return {"id": opd.id, "kode": opd.kode, "nama": opd.nama}


def ringkas(inovasi: Inovasi, hasil: HasilNilai) -> dict:
    return {
        "id": inovasi.id, "nama": inovasi.nama, "tahapan": inovasi.tahapan, "jenis": inovasi.jenis,
        "bentuk": inovasi.bentuk, "urusan": inovasi.urusan, "status": inovasi.status,
        "diperbarui_pada": inovasi.diperbarui_pada,
        "opd": opd_ringkas(inovasi.opd),
        "skor_klaim": hasil.skor_klaim, "skor_terverifikasi": hasil.skor_terverifikasi,
        "persen_terverifikasi": hasil.persen_terverifikasi,
        "klasifikasi_kematangan": hasil.klasifikasi_kematangan, "layak": hasil.layak,
    }


_BIDANG_DETAIL = (
    "inisiator", "nama_inisiator", "klasifikasi", "lintang", "bujur", "asta_cita", "pkpn_klaster",
    "pkpn_program", "mulai_uji_coba", "mulai_penerapan", "pengembangan_terbaru", "rancang_bangun",
    "tujuan", "manfaat", "hasil", "anggaran", "sumber_anggaran", "pic_nama", "pic_kontak",
    "catatan_internal", "catatan_verifikasi", "diajukan_pada", "diverifikasi_pada",
)


def detail(inovasi: Inovasi, hasil: HasilNilai, indikator_sid: Sequence[Indikator],
           pengguna: Pengguna, penyimpanan: Penyimpanan) -> dict:
    data = ringkas(inovasi, hasil)
    data.update({f: getattr(inovasi, f) for f in _BIDANG_DETAIL})
    data["bisa_diubah"] = pengguna.bisa_verifikasi or (
        inovasi.opd_id == pengguna.opd_id and inovasi.bisa_diubah_opd)
    data["masalah_kelayakan"] = hasil.masalah_kelayakan
    data["wajib_belum_terisi"] = [f"{x.kode}. {x.nama}" for x in hasil.wajib_belum_terisi]
    data["bukti"] = susun_bukti(inovasi, indikator_sid, penyimpanan)
    return data


async def detail_inovasi(db: AsyncSession, inovasi: Inovasi, pengguna: Pengguna,
                         penyimpanan: Penyimpanan) -> dict:
    indikator = (await indikator_sid_aktif(db, {inovasi.periode_id}))[inovasi.periode_id]
    return detail(inovasi, nilai_inovasi(inovasi, indikator), indikator, pengguna, penyimpanan)


async def hitung_semua(db: AsyncSession, daftar: Sequence[Inovasi]) -> list[tuple[Inovasi, HasilNilai]]:
    """Pasangan (inovasi, hasil penilaian) untuk banyak inovasi sekaligus."""
    indikator = await indikator_sid_aktif(db, {i.periode_id for i in daftar})
    return [(i, nilai_inovasi(i, indikator[i.periode_id])) for i in daftar]


def desimal(nilai: Decimal | float | None) -> float | None:
    return None if nilai is None else float(nilai)
