"""Indikator Satuan *Perangkat* Daerah (SPD, IIPD): 6 indikator ekosistem inovasi, nilai 0-4, untuk SETIAP
Perangkat Daerah/Unit Pelaksana.

Hanya operator ber-``is_admin_opd`` (Admin OPD) yang boleh mengisi dan mengunggah bukti untuk PD-nya sendiri;
akun lain di OPD itu -- semua ASN boleh masuk SANDO lewat Esa Office -- ditolak 403 (``layanan.opd_sasaran``).
Verifikator/admin membuka PD mana pun lewat ``?opd_id=`` (wajib bagi mereka), boleh mengisinya, dan menetapkan
keputusan tiap indikator (diterima/ditolak/menunggu). Aturan bukti dan verifikasinya sama dengan indikator
SIPD: nilai tanpa berkas/tautan bernilai nol, dan keputusan verifikator gugur sendiri bila bukti atau
nilainya berubah (``penilaian.verifikasi_efektif``).

Isian Satuan *Pemerintah* Daerah tingkat kabupaten (IID) ada di ``routers/spd.py``.
"""
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlalchemy import select

from .. import iga
from .. import konstanta as k
from ..deps import Cfg, Db, PenggunaLogin, Simpanan, Verifikator
from ..layanan import (
    ambil_atau_buat_nilai_spd, baris_spd_pd, cari_indikator, opd_sasaran, pastikan_ekstensi_diizinkan,
    periode_aktif, susun_spd_pd, tidak_ditemukan,
)
from ..models import BerkasSPD, NilaiSPD, catat, utcnow
from ..schemas import NilaiSPDIn, NilaiSPDPDOut, PesanOut, SPDPDOut, VerifikasiBuktiIn
from ..storage import hapus_diam_diam, kunci_spd_opd, nama_asli_bersih, tipe_isi

router = APIRouter(prefix="/spd-opd", tags=["spd-opd"])


@router.get("", response_model=SPDPDOut)
async def ambil_spd_pd(pengguna: PenggunaLogin, db: Db, simpanan: Simpanan, opd_id: int | None = None) -> dict:
    opd = await opd_sasaran(db, pengguna, opd_id)
    return await susun_spd_pd(db, await periode_aktif(db), opd, simpanan)


@router.put("/{indikator_id}", response_model=NilaiSPDPDOut)
async def ubah_spd_pd(indikator_id: int, data: NilaiSPDIn, pengguna: PenggunaLogin, db: Db, simpanan: Simpanan,
                      opd_id: int | None = None) -> dict:
    opd = await opd_sasaran(db, pengguna, opd_id)
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD_PD)
    if not 0 <= data.pilihan <= iga.MAKS_PILIHAN_SPD_PD:
        raise HTTPException(400, f"Nilai indikator SPD harus 0 sampai {iga.MAKS_PILIHAN_SPD_PD}.")
    n = await ambil_atau_buat_nilai_spd(db, periode.id, opd.id, ind.id)
    n.pilihan, n.keterangan, n.tautan = data.pilihan, data.keterangan, data.tautan
    n.diperbarui_oleh_id = pengguna.id
    n.diperbarui_pada = utcnow()
    catat(db, pengguna, "ubah nilai SPD OPD", f"{opd.kode}/{ind.kode}", f"{ind.nama}: {data.pilihan}")
    await db.commit()
    return baris_spd_pd(ind, n, simpanan)


@router.post("/{indikator_id}/berkas", response_model=PesanOut)
async def unggah_berkas_spd_pd(indikator_id: int, berkas: Annotated[UploadFile, File()],
                               pengguna: PenggunaLogin, db: Db, cfg: Cfg, simpanan: Simpanan,
                               opd_id: int | None = None) -> dict:
    opd = await opd_sasaran(db, pengguna, opd_id)
    isi = await berkas.read()
    if len(isi) > cfg.maks_ukuran_berkas:
        raise HTTPException(413, "Ukuran berkas melebihi 1 MB. Kecilkan dulu atau kirim tautan.")
    nama_asli = nama_asli_bersih(berkas.filename)
    pastikan_ekstensi_diizinkan(nama_asli, iga.EKSTENSI_SPD_PD, "indikator Satuan Perangkat Daerah")
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD_PD)
    n = await ambil_atau_buat_nilai_spd(db, periode.id, opd.id, ind.id)

    kunci = kunci_spd_opd(periode.tahun, opd.kode, nama_asli)
    await simpanan.simpan(kunci, isi, tipe_isi(nama_asli))
    try:
        db.add(BerkasSPD(nilai_id=n.id, berkas=kunci, nama_asli=nama_asli, diunggah_oleh_id=pengguna.id))
        n.diperbarui_oleh_id = pengguna.id
        n.diperbarui_pada = utcnow()
        catat(db, pengguna, "unggah bukti SPD OPD", f"{opd.kode}/{ind.kode}", ind.nama)
        await db.commit()
    except Exception:
        await db.rollback()
        await hapus_diam_diam(simpanan, [kunci])      # jangan tinggalkan berkas tanpa baris
        raise
    return {"pesan": "Berkas tersimpan."}


@router.delete("/{indikator_id}/berkas/{berkas_id}", response_model=PesanOut)
async def hapus_berkas_spd_pd(indikator_id: int, berkas_id: int, pengguna: PenggunaLogin, db: Db,
                              simpanan: Simpanan, opd_id: int | None = None) -> dict:
    opd = await opd_sasaran(db, pengguna, opd_id)
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD_PD)
    b = (await db.execute(
        select(BerkasSPD).join(NilaiSPD, BerkasSPD.nilai_id == NilaiSPD.id)
        .where(BerkasSPD.id == berkas_id, NilaiSPD.indikator_id == ind.id,
               NilaiSPD.periode_id == periode.id, NilaiSPD.opd_id == opd.id))).scalar_one_or_none()
    if b is None:
        raise tidak_ditemukan()
    kunci = b.berkas
    await db.delete(b)
    catat(db, pengguna, "hapus bukti SPD OPD", f"{opd.kode}/{ind.kode}", ind.nama)
    await db.commit()
    await hapus_diam_diam(simpanan, [kunci])
    return {"pesan": "Berkas dihapus."}


@router.post("/{indikator_id}/verifikasi", response_model=NilaiSPDPDOut)
async def verifikasi_spd_pd(indikator_id: int, data: VerifikasiBuktiIn, pengguna: Verifikator, db: Db,
                            simpanan: Simpanan, opd_id: int | None = None) -> dict:
    if data.keputusan not in dict(k.VERIFIKASI):
        raise HTTPException(400, "Keputusan tidak dikenali.")
    if data.keputusan == k.DITOLAK and not data.catatan.strip():
        raise HTTPException(400, "Tulis alasan penolakan agar OPD tahu perbaikannya.")
    opd = await opd_sasaran(db, pengguna, opd_id)
    periode = await periode_aktif(db)
    ind = await cari_indikator(db, indikator_id, periode.id, k.SPD_PD)
    n = await ambil_atau_buat_nilai_spd(db, periode.id, opd.id, ind.id)
    n.verifikasi, n.catatan_verifikator = data.keputusan, data.catatan
    n.diverifikasi_oleh_id = pengguna.id
    # Cuplikan bukti yang diperiksa saat ini: bila berkas/tautan/nilai berubah kemudian,
    # penilaian.verifikasi_efektif mengembalikan status ke "menunggu".
    n.verifikasi_bukti_berkas = sorted(b.id for b in n.daftar_berkas)
    n.verifikasi_bukti_tautan = n.tautan
    n.verifikasi_bukti_pilihan = n.pilihan
    n.diperbarui_pada = utcnow()
    catat(db, pengguna, f"nilai SPD OPD {data.keputusan}", f"{opd.kode}/{ind.kode}", ind.nama)
    await db.commit()
    return baris_spd_pd(ind, n, simpanan)
