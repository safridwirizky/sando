"""Indikator SPD (tingkat daerah): diisi sekali per tahun oleh verifikator/admin."""
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .. import iga
from .. import konstanta as k
from ..deps import Cfg, Db, Simpanan, Verifikator
from ..layanan import (
    ambil_atau_buat_nilai_spd, cari_indikator, daftar_berkas_out, pastikan_ekstensi_diizinkan,
    periode_aktif, tidak_ditemukan,
)
from ..models import BerkasSPD, Indikator, NilaiSPD, catat, utcnow
from ..penilaian import NOL, skor_nilai
from ..schemas import NilaiSPDIn, NilaiSPDOut, PesanOut
from ..storage import hapus_diam_diam, kunci_spd, nama_asli_bersih, tipe_isi

router = APIRouter(prefix="/spd", tags=["spd"])


@router.get("", response_model=list[NilaiSPDOut])
async def daftar_spd(_: Verifikator, db: Db, simpanan: Simpanan) -> list[dict]:
    periode = await periode_aktif(db)
    ada = {n.indikator_id: n for n in (await db.execute(
        select(NilaiSPD).where(NilaiSPD.periode_id == periode.id)
        .options(selectinload(NilaiSPD.daftar_berkas)))).scalars()}
    indikator = (await db.execute(
        select(Indikator).where(Indikator.periode_id == periode.id, Indikator.aspek == k.SPD,
                                Indikator.aktif.is_(True))
        .order_by(Indikator.nomor, Indikator.sub))).scalars()
    keluar = []
    for ind in indikator:
        n = ada.get(ind.id)
        keluar.append({
            "indikator_id": ind.id, "kode": ind.kode, "variabel": ind.variabel,
            "nama": ind.nama, "bobot": ind.bobot, "wajib": ind.wajib,
            "parameter_1": ind.parameter_1, "parameter_2": ind.parameter_2,
            "parameter_3": ind.parameter_3,
            "pilihan": n.pilihan if n else 0,
            "skor": skor_nilai(n, ind.bobot) if n else NOL, "skor_maks": ind.skor_maks,
            "keterangan": n.keterangan if n else "", "tautan": n.tautan if n else "",
            "berkas": daftar_berkas_out(n, simpanan),
        })
    return keluar


@router.put("/{indikator_id}", response_model=PesanOut)
async def ubah_spd(indikator_id: int, data: NilaiSPDIn, pengguna: Verifikator, db: Db) -> dict:
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD)
    if not 0 <= data.pilihan <= 3:
        raise HTTPException(400, "Pilihan parameter harus 0 sampai 3.")
    n = await ambil_atau_buat_nilai_spd(db, periode.id, ind.id)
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
    n = await ambil_atau_buat_nilai_spd(db, periode.id, ind.id)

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
        await hapus_diam_diam(simpanan, [kunci])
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
               NilaiSPD.periode_id == periode.id))).scalar_one_or_none()
    if b is None:
        raise tidak_ditemukan()
    kunci = b.berkas
    await db.delete(b)
    catat(db, pengguna, "hapus bukti SPD", ind.kode, ind.nama)
    await db.commit()
    await hapus_diam_diam(simpanan, [kunci])
    return {"pesan": "Berkas dihapus."}
