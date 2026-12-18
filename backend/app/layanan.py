"""Pembantu bersama untuk router: kueri, aturan akses, dan penyusun balasan.

Semua pemuatan data dilakukan di sini secara eksplisit (relasi model ``lazy="raise"``):
inovasi dimuat bersama OPD, periode, nilai SIPD dan berkas tiap nilai dalam beberapa query
tetap (bukan satu query per baris), sedangkan indikator aktif dimuat sekali per periode.

Ada dua jenis nilai SPD yang tersimpan di tabel ``nilai_spd``:

* tingkat kabupaten (``opd_id`` kosong) -- 15 indikator Satuan *Pemerintah* Daerah (IID), diisi
  verifikator/admin (``nilai_spd_pemda``, ``baris_spd_pemda``);
* per Perangkat Daerah (``opd_id`` terisi) -- 6 indikator Satuan *Perangkat* Daerah (IIPD), diisi Admin OPD
  (``nilai_spd_per_opd``, ``baris_spd_pd``, ``susun_spd_pd``), dimuat dengan satu query untuk seluruh PD.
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
from .models import OPD, Indikator, Inovasi, NilaiSID, NilaiSPD, Pengguna, Periode
from .penilaian import NOL, HasilNilai, jumlah_nilai_spd_pd, nilai_inovasi, skor_nilai, verifikasi_efektif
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


async def _indikator_aktif(db: AsyncSession, periode_ids: set[int], aspek: str) -> dict[int, list[Indikator]]:
    hasil: dict[int, list[Indikator]] = {pid: [] for pid in periode_ids}
    if not periode_ids:
        return hasil
    baris = await db.execute(
        select(Indikator)
        .where(Indikator.periode_id.in_(periode_ids), Indikator.aspek == aspek, Indikator.aktif.is_(True))
        .order_by(Indikator.nomor, Indikator.sub))
    for ind in baris.scalars():
        hasil[ind.periode_id].append(ind)
    return hasil


async def indikator_sid_aktif(db: AsyncSession, periode_ids: set[int]) -> dict[int, list[Indikator]]:
    """20 indikator SIPD aktif tiap periode (urut nomor, sub), dimuat dengan satu query."""
    return await _indikator_aktif(db, periode_ids, k.SID)


async def indikator_spd_aktif(db: AsyncSession, periode_ids: set[int]) -> dict[int, list[Indikator]]:
    """15 indikator Satuan *Pemerintah* Daerah (SPD, IID kabupaten) aktif tiap periode, urut nomor dan sub."""
    return await _indikator_aktif(db, periode_ids, k.SPD)


async def indikator_spd_pd_aktif(db: AsyncSession, periode_ids: set[int]) -> dict[int, list[Indikator]]:
    """6 indikator Satuan *Perangkat* Daerah (SPD, IIPD) aktif tiap periode, urut nomor dan sub."""
    return await _indikator_aktif(db, periode_ids, k.SPD_PD)


async def nilai_spd_pemda(db: AsyncSession, periode_id: int) -> list[NilaiSPD]:
    """Baris nilai SPD tingkat kabupaten (``opd_id`` kosong) periode itu, beserta berkas tiap baris."""
    return list((await db.execute(
        select(NilaiSPD).where(NilaiSPD.periode_id == periode_id, NilaiSPD.opd_id.is_(None))
        .options(selectinload(NilaiSPD.daftar_berkas)))).scalars())


async def nilai_spd_per_opd(db: AsyncSession, periode_id: int,
                            opd_id: int | None = None) -> dict[int, list[NilaiSPD]]:
    """Baris nilai SPD perangkat daerah periode itu, dikelompokkan per OPD (beserta berkas tiap baris),
    dimuat dengan dua query tetap. ``opd_id`` membatasi pada satu OPD. Baris tingkat kabupaten (tanpa
    OPD) tidak ikut."""
    q = (select(NilaiSPD).where(NilaiSPD.periode_id == periode_id, NilaiSPD.opd_id.is_not(None))
         .options(selectinload(NilaiSPD.daftar_berkas)))
    if opd_id is not None:
        q = q.where(NilaiSPD.opd_id == opd_id)
    hasil: dict[int, list[NilaiSPD]] = {}
    for n in (await db.execute(q)).scalars():
        if n.opd_id is not None:
            hasil.setdefault(n.opd_id, []).append(n)
    return hasil


def pastikan_admin_opd(pengguna: Pengguna) -> None:
    """Halaman Satuan Perangkat Daerah hanya untuk operator yang ditandai ``is_admin_opd`` (semua ASN
    boleh masuk SANDO lewat SSO, tetapi tidak sembarang orang boleh mengisi SPD OPD-nya). Admin dan
    verifikator tidak dibatasi."""
    if not pengguna.bisa_verifikasi and not pengguna.is_admin_opd:
        raise HTTPException(
            403, "Halaman Satuan Perangkat Daerah hanya untuk Admin OPD. "
                 "Minta admin SANDO menjadikan akun Anda Admin OPD.")


async def opd_sasaran(db: AsyncSession, pengguna: Pengguna, opd_id: int | None) -> OPD:
    """Perangkat Daerah yang SPD-nya sedang dibuka. Operator hanya boleh PD-nya sendiri dan hanya bila
    ``is_admin_opd``; verifikator dan admin wajib menyebut PD yang dimaksud (``opd_id``)."""
    if pengguna.bisa_verifikasi:
        if not opd_id:
            raise HTTPException(400, "Pilih Perangkat Daerah terlebih dahulu.")
        sasaran = opd_id
    else:
        if not pengguna.opd_id:
            raise HTTPException(403, "Akun ini belum terhubung ke Perangkat Daerah.")
        pastikan_admin_opd(pengguna)
        if opd_id and opd_id != pengguna.opd_id:
            raise HTTPException(403, "Data SPD ini milik Perangkat Daerah lain.")
        sasaran = pengguna.opd_id
    opd = await db.get(OPD, sasaran)
    if opd is None:
        raise tidak_ditemukan()
    return opd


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
    """Indikator AKTIF periode itu pada ``aspek`` tersebut (404 bila tak ada) -- indikator yang sudah
    dinonaktifkan atau milik aspek lain (mis. SPD pemda lewat jalur SPD perangkat daerah) tidak bisa diisi."""
    indikator = (await db.execute(
        select(Indikator).where(Indikator.id == indikator_id, Indikator.periode_id == periode_id,
                                Indikator.aspek == aspek, Indikator.aktif.is_(True)))).scalar_one_or_none()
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


async def ambil_atau_buat_nilai_spd(db: AsyncSession, periode_id: int, opd_id: int | None,
                                    indikator_id: int) -> NilaiSPD:
    """Baris SPD untuk satu indikator, dibuat bila belum ada (aman dari balapan).

    ``opd_id`` = Perangkat Daerah pemilik baris (SPD perangkat daerah, IIPD), atau ``None`` untuk baris
    tingkat kabupaten (SPD pemda, IID). UNIQUE biasa menganggap NULL berbeda-beda, jadi baris kabupaten
    dijaga indeks unik parsial ``uq_nilai_spd_kabupaten``; ON CONFLICT tanpa sasaran menangani keduanya."""
    await db.execute(pg_insert(NilaiSPD).values(periode_id=periode_id, opd_id=opd_id, indikator_id=indikator_id)
                     .on_conflict_do_nothing())
    cocok = NilaiSPD.opd_id.is_(None) if opd_id is None else NilaiSPD.opd_id == opd_id
    return (await db.execute(
        select(NilaiSPD).where(NilaiSPD.periode_id == periode_id, cocok, NilaiSPD.indikator_id == indikator_id)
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
    """Indikator 18 (Kemanfaatan inovasi; nomor 33 pada Pedoman IGA) punya 6 basis ukur alternatif
    (juknis Bab IX butir 18 a-f), masing-masing dengan ambang parameter 1-3 sendiri. Basis "a"
    ditampilkan sebelum OPD memilih basisnya."""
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
        "parameter_1": p1, "parameter_2": p2, "parameter_3": p3, "panduan": ind.panduan,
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


def baris_spd_pemda(ind: Indikator, n: NilaiSPD | None, penyimpanan: Penyimpanan) -> dict:
    """Satu indikator Satuan Pemerintah Daerah (IID kabupaten, nilai 0-3). Bentuk keluaran sama dengan
    sebelum IIPD: diisi verifikator/admin sendiri, jadi tanpa status verifikasi."""
    return {
        "indikator_id": ind.id, "kode": ind.kode, "variabel": ind.variabel,
        "nama": ind.nama, "bobot": ind.bobot, "wajib": ind.wajib,
        "parameter_1": ind.parameter_1, "parameter_2": ind.parameter_2, "parameter_3": ind.parameter_3,
        "pilihan": n.pilihan if n else 0,
        "skor": skor_nilai(n, ind.bobot) if n else NOL, "skor_maks": ind.skor_maks,
        "keterangan": n.keterangan if n else "", "tautan": n.tautan if n else "",
        "berkas": daftar_berkas_out(n, penyimpanan),
    }


def baris_spd_pd(ind: Indikator, n: NilaiSPD | None, penyimpanan: Penyimpanan) -> dict:
    """Satu indikator Satuan Perangkat Daerah (IIPD, nilai 0-4) satu PD, dengan uraian skor 0-4 dan
    status verifikasi."""
    verifikasi = verifikasi_efektif(n) if n else k.MENUNGGU
    return {
        "indikator_id": ind.id, "kode": ind.kode, "nomor": ind.nomor,
        "variabel": ind.variabel, "nama": ind.nama, "bobot": ind.bobot, "wajib": ind.wajib,
        "parameter_0": ind.parameter_0, "parameter_1": ind.parameter_1, "parameter_2": ind.parameter_2,
        "parameter_3": ind.parameter_3, "parameter_4": ind.parameter_4, "panduan": ind.panduan,
        "pilihan": n.pilihan if n else 0,
        "skor": skor_nilai(n, ind.bobot, ind.pilihan_maks) if n else NOL,
        "skor_maks": ind.skor_maks,
        "keterangan": n.keterangan if n else "",
        "tautan": n.tautan if n else "",
        "berkas": daftar_berkas_out(n, penyimpanan),
        "verifikasi": verifikasi,
        "catatan_verifikator": n.catatan_verifikator if (n and verifikasi != k.MENUNGGU) else "",
        "diperbarui_pada": n.diperbarui_pada if n else None,
    }


async def susun_spd_pd(db: AsyncSession, periode: Periode, opd: OPD, penyimpanan: Penyimpanan) -> dict:
    """Seluruh isian Satuan Perangkat Daerah satu PD beserta jumlah nilai dan Skor SPD-nya (klaim dan
    terverifikasi)."""
    indikator = (await indikator_spd_pd_aktif(db, {periode.id}))[periode.id]
    nilai = (await nilai_spd_per_opd(db, periode.id, opd.id)).get(opd.id, [])
    ada = {n.indikator_id: n for n in nilai}
    klaim = jumlah_nilai_spd_pd(nilai, indikator, hanya_terverifikasi=False)
    terverifikasi = jumlah_nilai_spd_pd(nilai, indikator, hanya_terverifikasi=True)
    return {
        "tahun": periode.tahun, "opd": opd_ringkas(opd),
        "indikator": [baris_spd_pd(ind, ada.get(ind.id), penyimpanan) for ind in indikator],
        "jumlah_nilai_klaim": klaim, "jumlah_nilai_terverifikasi": terverifikasi,
        "jumlah_nilai_maks": iga.MAKS_NILAI_SPD_PD,
        "skor_spd_klaim": iga.bulatkan(iga.skor_spd_pd(klaim)),
        "skor_spd_terverifikasi": iga.bulatkan(iga.skor_spd_pd(terverifikasi)),
    }


def ringkas(inovasi: Inovasi, hasil: HasilNilai) -> dict:
    return {
        "id": inovasi.id, "nama": inovasi.nama, "tahapan": inovasi.tahapan, "jenis": inovasi.jenis,
        "bentuk": inovasi.bentuk, "urusan": inovasi.urusan, "status": inovasi.status,
        "diperbarui_pada": inovasi.diperbarui_pada,
        "opd": opd_ringkas(inovasi.opd),
        "skor_klaim": hasil.skor_klaim, "skor_terverifikasi": hasil.skor_terverifikasi,
        "persen_terverifikasi": hasil.persen_terverifikasi,
        "klasifikasi_kematangan": hasil.klasifikasi_kematangan,
        "layak": hasil.layak, "layak_iid": hasil.layak_iid,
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
    data["masalah_umur"] = hasil.masalah_umur
    data["wajib_belum_terisi"] = [f"{x.kode}. {x.nama}" for x in hasil.wajib_belum_terisi]
    data["bukti"] = susun_bukti(inovasi, indikator_sid, penyimpanan)
    return data


async def detail_inovasi(db: AsyncSession, inovasi: Inovasi, pengguna: Pengguna,
                         penyimpanan: Penyimpanan) -> dict:
    indikator = (await indikator_sid_aktif(db, {inovasi.periode_id}))[inovasi.periode_id]
    return detail(inovasi, nilai_inovasi(inovasi, indikator, inovasi.periode.tahun), indikator,
                  pengguna, penyimpanan)


async def hitung_semua(db: AsyncSession, daftar: Sequence[Inovasi]) -> list[tuple[Inovasi, HasilNilai]]:
    """Pasangan (inovasi, hasil penilaian) untuk banyak inovasi sekaligus. Syarat umur IID dihitung
    menurut tahun periode tiap inovasi (``Inovasi.periode`` dimuat ``kueri_inovasi``)."""
    indikator = await indikator_sid_aktif(db, {i.periode_id for i in daftar})
    return [(i, nilai_inovasi(i, indikator[i.periode_id], i.periode.tahun)) for i in daftar]


def desimal(nilai: Decimal | float | None) -> float | None:
    return None if nilai is None else float(nilai)
