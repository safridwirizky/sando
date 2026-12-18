"""Indikator Satuan *Pemerintah* Daerah (SPD, tingkat kabupaten -- IID): diisi sekali per tahun oleh
verifikator/admin.

15 indikator (20 baris dengan sub a/b), nilai 0-3, bukti berupa berkas PDF atau tautan. Isian ini milik
Kabupaten Rote Ndao secara keseluruhan (``nilai_spd.opd_id`` kosong); isian Satuan *Perangkat* Daerah per
OPD untuk IIPD ada di ``routers/spd_opd.py``.
"""
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlalchemy import select

from .. import iga
from .. import konstanta as k
from ..deps import Cfg, Db, Simpanan, Verifikator
from ..layanan import (
    ambil_atau_buat_nilai_spd, baris_spd_pemda, cari_indikator, indikator_spd_aktif, nilai_spd_pemda,
    pastikan_ekstensi_diizinkan, periode_aktif, tidak_ditemukan,
)
from ..models import BerkasSPD, NilaiSPD, catat, utcnow
from ..schemas import NilaiSPDIn, NilaiSPDOut, PesanOut
from ..storage import hapus_diam_diam, kunci_spd, nama_asli_bersih, tipe_isi

router = APIRouter(prefix="/spd", tags=["spd"])


@router.get("", response_model=list[NilaiSPDOut])
async def daftar_spd(_: Verifikator, db: Db, simpanan: Simpanan) -> list[dict]:
    periode = await periode_aktif(db)
    ada = {n.indikator_id: n for n in await nilai_spd_pemda(db, periode.id)}
    indikator = (await indikator_spd_aktif(db, {periode.id}))[periode.id]
    return [baris_spd_pemda(ind, ada.get(ind.id), simpanan) for ind in indikator]


@router.put("/{indikator_id}", response_model=PesanOut)
async def ubah_spd(indikator_id: int, data: NilaiSPDIn, pengguna: Verifikator, db: Db) -> dict:
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD)
    if not 0 <= data.pilihan <= iga.MAKS_PILIHAN:
        raise HTTPException(400, f"Pilihan parameter harus 0 sampai {iga.MAKS_PILIHAN}.")
    n = await ambil_atau_buat_nilai_spd(db, periode.id, None, ind.id)
    n.pilihan, n.keterangan, n.tautan = data.pilihan, data.keterangan, data.tautan
    n.diperbarui_oleh_id = pengguna.id
    n.diperbarui_pada = utcnow()
    catat(db, pengguna, "ubah nilai SPD", ind.kode, ind.nama)
    await db.commit()
    return {"pesan": f"Indikator {ind.kode} tersimpan."}


@router.post("/{indikator_id}/berkas", response_model=PesanOut)
async def unggah_berkas_spd(indikator_id: int, berkas: Annotated[UploadFile, File()],
                            pengguna: Verifikator, db: Db, cfg: Cfg, simpanan: Simpanan) -> dict:
    isi = await berkas.read()
    if len(isi) > cfg.maks_ukuran_berkas:
        raise HTTPException(413, "Ukuran berkas melebihi 1 MB. Kecilkan dulu atau kirim tautan.")
    nama_asli = nama_asli_bersih(berkas.filename)
    pastikan_ekstensi_diizinkan(nama_asli, iga.EKSTENSI_SPD, "indikator SPD")
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD)
    n = await ambil_atau_buat_nilai_spd(db, periode.id, None, ind.id)

    kunci = kunci_spd(periode.tahun, nama_asli)
    await simpanan.simpan(kunci, isi, tipe_isi(nama_asli))
    try:
        db.add(BerkasSPD(nilai_id=n.id, berkas=kunci, nama_asli=nama_asli, diunggah_oleh_id=pengguna.id))
        n.diperbarui_oleh_id = pengguna.id
        n.diperbarui_pada = utcnow()
        catat(db, pengguna, "unggah bukti SPD", ind.kode, ind.nama)
        await db.commit()
    except Exception:
        await db.rollback()
        await hapus_diam_diam(simpanan, [kunci])      # jangan tinggalkan berkas tanpa baris
        raise
    return {"pesan": "Berkas tersimpan."}


@router.delete("/{indikator_id}/berkas/{berkas_id}", response_model=PesanOut)
async def hapus_berkas_spd(indikator_id: int, berkas_id: int, pengguna: Verifikator, db: Db,
                           simpanan: Simpanan) -> dict:
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD)
    b = (await db.execute(
        select(BerkasSPD).join(NilaiSPD, BerkasSPD.nilai_id == NilaiSPD.id)
        .where(BerkasSPD.id == berkas_id, NilaiSPD.indikator_id == ind.id,
               NilaiSPD.periode_id == periode.id, NilaiSPD.opd_id.is_(None)))).scalar_one_or_none()
    if b is None:
        raise tidak_ditemukan()
    kunci = b.berkas
    await db.delete(b)
    catat(db, pengguna, "hapus bukti SPD", ind.kode, ind.nama)
    await db.commit()
    await hapus_diam_diam(simpanan, [kunci])
    return {"pesan": "Berkas dihapus."}
