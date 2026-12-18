"""Inovasi daerah: CRUD, pengajuan, verifikasi, nilai 20 indikator SIPD, bukti dukung, dan ekspor.

Rute statis (``/inovasi/ekspor``, ``/inovasi/ekspor-rekap``) didaftarkan SEBELUM rute
``/inovasi/{inovasi_id}`` supaya tidak pernah tertukar dengan id.
"""
import asyncio
import csv
import io
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import delete, or_, select

from .. import iga
from .. import konstanta as k
from ..deps import Cfg, Db, PenggunaLogin, Simpanan, Verifikator
from ..layanan import (
    ambil_atau_buat_nilai_sid, baris_nilai, cari_indikator, daftar_inovasi, detail_inovasi,
    hari_ini, hitung_semua, muat_inovasi, pastikan_boleh_ubah, pastikan_ekstensi_diizinkan,
    periode_aktif, ringkas,
)
from ..models import OPD, BerkasSID, Inovasi, NilaiSID, Pengguna, catat, utcnow
from ..rekap_docx import ItemRekap, buat_rekap_docx
from ..schemas import (
    BuktiIn, BuktiOut, EksporInovasiIn, InovasiDetail, InovasiIn, InovasiRingkas, PesanOut,
    VerifikasiBuktiIn, VerifikasiInovasiIn,
)
from ..storage import hapus_diam_diam, kunci_bukti, nama_asli_bersih, tipe_isi

router = APIRouter(prefix="/inovasi", tags=["inovasi"])

KLASIFIKASI_KEMATANGAN_LABEL = {kode: label for kode, label, _bawah, _atas in iga.KLASIFIKASI_KEMATANGAN}
TIPE_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _pola_cari(teks: str) -> str:
    return "%" + teks.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _respons_csv(baris: list[list], nama_berkas: str) -> Response:
    """CSV UTF-8 dengan BOM (supaya Excel membacanya sebagai UTF-8)."""
    buf = io.StringIO()
    buf.write("﻿")
    csv.writer(buf).writerows(baris)
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nama_berkas}"'})


async def _daftar_terfilter(db: Db, pengguna: Pengguna, ids: list[int]) -> list[Inovasi]:
    """Inovasi sesuai id yang dikirim klien (daftar yang sedang terlihat setelah difilter di tab
    Inovasi Daerah), dibatasi pada cakupan inovasi yang boleh dilihat pengguna dan menjaga
    urutan ``ids``. Operator OPD tak bisa menarik data OPD lain lewat endpoint ekspor."""
    if not ids:
        raise HTTPException(400, "Tidak ada inovasi untuk diekspor.")
    terlihat = {i.id: i for i in await daftar_inovasi(db, pengguna, Inovasi.id.in_(ids))}
    return [terlihat[i] for i in ids if i in terlihat]


# ------------------------------------------------------------------ daftar dan ekspor

@router.get("", response_model=list[InovasiRingkas])
async def daftar(
    pengguna: PenggunaLogin, db: Db,
    q: str | None = None, opd_id: int | None = None, status: str | None = None,
    tahapan: str | None = None, periode_id: int | None = None, klasifikasi: str | None = None,
) -> list[dict]:
    kondisi = [Inovasi.periode_id == (periode_id or (await periode_aktif(db)).id)]
    if q:
        pola = _pola_cari(q)
        kondisi.append(or_(Inovasi.nama.ilike(pola, escape="\\"), Inovasi.tujuan.ilike(pola, escape="\\"),
                           OPD.nama.ilike(pola, escape="\\")))
    if opd_id:
        kondisi.append(Inovasi.opd_id == opd_id)
    if status:
        kondisi.append(Inovasi.status == status)
    if tahapan:
        kondisi.append(Inovasi.tahapan == tahapan)
    pasangan = await hitung_semua(db, await daftar_inovasi(db, pengguna, *kondisi))
    hasil = [ringkas(i, h) for i, h in pasangan]
    if klasifikasi:
        hasil = [r for r in hasil if r["klasifikasi_kematangan"] == klasifikasi]
    return hasil


@router.post("/ekspor")
async def ekspor_terfilter(data: EksporInovasiIn, pengguna: PenggunaLogin, db: Db) -> Response:
    """CSV dari daftar inovasi yang sedang ditampilkan/difilter di tab Inovasi Daerah."""
    daftar_terpilih = await _daftar_terfilter(db, pengguna, data.ids)
    baris: list[list] = [[
        "Nama Inovasi", "OPD", "Status", "Tahapan", "Jenis", "Bentuk", "Urusan",
        "Klasifikasi Kematangan", "Skor Klaim", "Skor Terverifikasi", "% Terverifikasi",
        "Layak IGA", "Rancang Bangun", "Tujuan", "Manfaat", "Dampak/Hasil"]]
    for i, h in await hitung_semua(db, daftar_terpilih):
        baris.append([
            i.nama, i.opd.singkatan or i.opd.nama, k.label(k.STATUS, i.status),
            k.label(k.TAHAPAN, i.tahapan), k.label(k.JENIS, i.jenis), k.label(k.BENTUK, i.bentuk),
            i.urusan,
            KLASIFIKASI_KEMATANGAN_LABEL.get(h.klasifikasi_kematangan, h.klasifikasi_kematangan),
            h.skor_klaim, h.skor_terverifikasi, h.persen_terverifikasi,
            # Admin/verifikator menilai IID (termasuk syarat umur); operator menilai IIPD (tanpa syarat umur).
            "Ya" if (h.layak_iid if pengguna.bisa_verifikasi else h.layak) else "Tidak",
            i.rancang_bangun, i.tujuan, i.manfaat, i.hasil,
        ])
    catat(db, pengguna, "ekspor CSV terfilter", "-", f"{len(daftar_terpilih)} inovasi")
    await db.commit()
    return _respons_csv(baris, f"inovasi-daerah-{hari_ini().isoformat()}.csv")


@router.post("/ekspor-rekap")
async def ekspor_rekap_narasi(data: EksporInovasiIn, pengguna: PenggunaLogin, db: Db) -> Response:
    """Rekap Word (.docx) berisi Rancang Bangun, Tujuan, Manfaat, dan Dampak/Hasil untuk
    inovasi yang sedang terlihat/difilter. Tata letak dokumen dirakit di rekap_docx.py."""
    daftar_terpilih = await _daftar_terfilter(db, pengguna, data.ids)
    # Bila semua inovasi satu tahapan, cantumkan di sub-judul ("Inovasi Uji Coba").
    tahapan = {k.label(k.TAHAPAN, i.tahapan) for i in daftar_terpilih}
    item = [
        ItemRekap(
            nama=i.nama, opd=i.opd.singkatan or i.opd.nama, status=i.status,
            status_label=k.label(k.STATUS, i.status), rancang_bangun=i.rancang_bangun,
            tujuan=i.tujuan, manfaat=i.manfaat, hasil=i.hasil)
        for i in daftar_terpilih
    ]
    isi = await asyncio.to_thread(
        buat_rekap_docx, item, tanggal=hari_ini(), tahapan=tahapan.pop() if len(tahapan) == 1 else None)
    catat(db, pengguna, "ekspor rekap Word", "-", f"{len(daftar_terpilih)} inovasi")
    await db.commit()
    return Response(isi, media_type=TIPE_DOCX, headers={
        "Content-Disposition": f'attachment; filename="rekap-inovasi-daerah-{hari_ini().isoformat()}.docx"'})


# ------------------------------------------------------------------ CRUD

@router.post("", response_model=InovasiDetail, status_code=201)
async def buat_inovasi(data: InovasiIn, pengguna: PenggunaLogin, db: Db, simpanan: Simpanan) -> dict:
    opd_id = data.opd_id if pengguna.bisa_verifikasi else pengguna.opd_id
    if not opd_id:
        raise HTTPException(400, "Pilih OPD pelaksana terlebih dahulu.")
    periode = await periode_aktif(db)
    if await db.get(OPD, opd_id) is None:
        raise HTTPException(400, "OPD tidak ditemukan.")
    inovasi = Inovasi(periode_id=periode.id, opd_id=opd_id, dibuat_oleh_id=pengguna.id,
                      **data.model_dump(exclude={"opd_id"}))
    db.add(inovasi)
    await db.flush()
    catat(db, pengguna, "buat inovasi", inovasi.id, inovasi.nama)
    await db.commit()
    return await detail_inovasi(db, await muat_inovasi(db, pengguna, inovasi.id), pengguna, simpanan)


@router.get("/{inovasi_id}", response_model=InovasiDetail)
async def ambil_inovasi(inovasi_id: int, pengguna: PenggunaLogin, db: Db, simpanan: Simpanan) -> dict:
    return await detail_inovasi(db, await muat_inovasi(db, pengguna, inovasi_id), pengguna, simpanan)


@router.put("/{inovasi_id}", response_model=InovasiDetail)
async def ubah_inovasi(inovasi_id: int, data: InovasiIn, pengguna: PenggunaLogin, db: Db,
                       simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    pastikan_boleh_ubah(pengguna, inovasi)
    for nama, nilai in data.model_dump(exclude={"opd_id"}).items():
        setattr(inovasi, nama, nilai)
    if pengguna.bisa_verifikasi and data.opd_id:
        if await db.get(OPD, data.opd_id) is None:
            raise HTTPException(400, "OPD tidak ditemukan.")
        inovasi.opd_id = data.opd_id
    inovasi.diperbarui_pada = utcnow()
    catat(db, pengguna, "ubah inovasi", inovasi.id, inovasi.nama)
    await db.commit()
    return await detail_inovasi(db, await muat_inovasi(db, pengguna, inovasi_id), pengguna, simpanan)


@router.delete("/{inovasi_id}", response_model=PesanOut)
async def hapus_inovasi(inovasi_id: int, pengguna: PenggunaLogin, db: Db, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    pastikan_boleh_ubah(pengguna, inovasi)
    nama = inovasi.nama
    kunci = list((await db.execute(
        select(BerkasSID.berkas).join(NilaiSID, BerkasSID.nilai_id == NilaiSID.id)
        .where(NilaiSID.inovasi_id == inovasi_id))).scalars())
    await db.execute(delete(Inovasi).where(Inovasi.id == inovasi_id))   # nilai dan berkas ikut terhapus (CASCADE)
    catat(db, pengguna, "hapus inovasi", inovasi_id, nama)
    await db.commit()
    await hapus_diam_diam(simpanan, kunci)
    return {"pesan": f"Inovasi “{nama}” dihapus."}


# ------------------------------------------------------------------ pengajuan dan verifikasi

@router.post("/{inovasi_id}/ajukan", response_model=InovasiDetail)
async def ajukan(inovasi_id: int, pengguna: PenggunaLogin, db: Db, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    if inovasi.opd_id != pengguna.opd_id and not pengguna.bisa_verifikasi:
        raise HTTPException(403, "Inovasi ini milik OPD lain.")
    if inovasi.status == k.DIAJUKAN:
        raise HTTPException(409, "Inovasi ini sudah diajukan.")
    if not inovasi.tujuan.strip():
        raise HTTPException(400, "Isi kolom tujuan sebelum mengajukan.")
    sekarang = utcnow()
    inovasi.status = k.DIAJUKAN
    inovasi.diajukan_pada = sekarang
    inovasi.catatan_verifikasi = ""
    inovasi.diperbarui_pada = sekarang
    catat(db, pengguna, "ajukan inovasi", inovasi.id, inovasi.nama)
    await db.commit()
    return await detail_inovasi(db, inovasi, pengguna, simpanan)


@router.post("/{inovasi_id}/verifikasi", response_model=InovasiDetail)
async def verifikasi_inovasi(inovasi_id: int, data: VerifikasiInovasiIn, pengguna: Verifikator,
                             db: Db, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id, semua=True)
    if data.keputusan == "terima":
        inovasi.status = k.TERVERIFIKASI
    elif data.keputusan == "revisi":
        if not data.catatan.strip():
            raise HTTPException(400, "Tulis catatan agar OPD tahu apa yang harus diperbaiki.")
        inovasi.status = k.REVISI
    else:
        raise HTTPException(400, "Keputusan harus 'terima' atau 'revisi'.")
    sekarang = utcnow()
    inovasi.catatan_verifikasi = data.catatan
    inovasi.diverifikasi_oleh_id = pengguna.id
    inovasi.diverifikasi_pada = sekarang
    inovasi.diperbarui_pada = sekarang
    catat(db, pengguna, f"verifikasi: {data.keputusan}", inovasi.id, data.catatan)
    await db.commit()
    return await detail_inovasi(db, inovasi, pengguna, simpanan)


# ------------------------------------------------------------------ nilai indikator SIPD (aspek "sid")

@router.put("/{inovasi_id}/nilai/{indikator_id}", response_model=BuktiOut)
async def ubah_nilai(inovasi_id: int, indikator_id: int, data: BuktiIn, pengguna: PenggunaLogin,
                     db: Db, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    pastikan_boleh_ubah(pengguna, inovasi)
    ind = await cari_indikator(db, indikator_id, inovasi.periode_id, k.SID)
    if not 0 <= data.pilihan <= 3:
        raise HTTPException(400, "Pilihan parameter harus 0 sampai 3.")
    if (ind.nomor == k.NOMOR_KEMANFAATAN and data.pilihan > 0
            and data.basis_ukur not in dict(iga.BASIS_KEMANFAATAN)):
        raise HTTPException(
            400, "Indikator 18 (Kemanfaatan inovasi) wajib memilih satu basis ukur "
                 "(a-f) dulu -- tiap basis punya ambang parameter yang berbeda.")

    n = await ambil_atau_buat_nilai_sid(db, inovasi.id, ind.id)
    n.pilihan, n.catatan, n.tautan = data.pilihan, data.catatan, data.tautan
    n.basis_ukur = data.basis_ukur
    n.nomor_dokumen, n.tanggal_dokumen = data.nomor_dokumen, data.tanggal_dokumen
    n.diperbarui_oleh_id = pengguna.id
    n.diperbarui_pada = utcnow()
    await db.commit()
    return baris_nilai(ind, n, simpanan)


@router.post("/{inovasi_id}/nilai/{indikator_id}/berkas", response_model=PesanOut)
async def unggah_berkas(inovasi_id: int, indikator_id: int, berkas: Annotated[UploadFile, File()],
                        pengguna: PenggunaLogin, db: Db, cfg: Cfg, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    pastikan_boleh_ubah(pengguna, inovasi)
    isi = await berkas.read()
    if len(isi) > cfg.maks_ukuran_berkas:
        raise HTTPException(413, "Ukuran berkas melebihi 1 MB. Kecilkan dulu atau kirim tautan.")
    ind = await cari_indikator(db, indikator_id, inovasi.periode_id, k.SID)
    nama_asli = nama_asli_bersih(berkas.filename)
    pastikan_ekstensi_diizinkan(nama_asli, iga.ekstensi_sid_diizinkan(ind.nomor), f"indikator {ind.kode}")

    n = await ambil_atau_buat_nilai_sid(db, inovasi.id, ind.id)
    kunci = kunci_bukti(inovasi.periode.tahun, inovasi.opd.kode, inovasi.id, nama_asli)
    await simpanan.simpan(kunci, isi, tipe_isi(nama_asli))
    try:
        db.add(BerkasSID(nilai_id=n.id, berkas=kunci, nama_asli=nama_asli, diunggah_oleh_id=pengguna.id))
        n.diperbarui_oleh_id = pengguna.id
        n.diperbarui_pada = utcnow()
        catat(db, pengguna, "unggah bukti", inovasi.id, str(ind))
        await db.commit()
    except Exception:
        await db.rollback()
        await hapus_diam_diam(simpanan, [kunci])      # jangan tinggalkan berkas tanpa baris
        raise
    return {"pesan": "Berkas tersimpan."}


@router.delete("/{inovasi_id}/nilai/{indikator_id}/berkas/{berkas_id}", response_model=PesanOut)
async def hapus_berkas(inovasi_id: int, indikator_id: int, berkas_id: int, pengguna: PenggunaLogin,
                       db: Db, simpanan: Simpanan) -> dict:
    inovasi = await muat_inovasi(db, pengguna, inovasi_id)
    pastikan_boleh_ubah(pengguna, inovasi)
    ind = await cari_indikator(db, indikator_id, inovasi.periode_id, k.SID)
    b = (await db.execute(
        select(BerkasSID).join(NilaiSID, BerkasSID.nilai_id == NilaiSID.id)
        .where(BerkasSID.id == berkas_id, NilaiSID.inovasi_id == inovasi.id,
               NilaiSID.indikator_id == ind.id))).scalar_one_or_none()
    if b is None:
        raise HTTPException(404, "Not Found")
    kunci = b.berkas
    await db.delete(b)
    catat(db, pengguna, "hapus bukti", inovasi.id, str(ind))
    await db.commit()
    await hapus_diam_diam(simpanan, [kunci])
    return {"pesan": "Berkas dihapus."}


@router.post("/{inovasi_id}/nilai/{indikator_id}/verifikasi", response_model=BuktiOut)
async def verifikasi_nilai(inovasi_id: int, indikator_id: int, data: VerifikasiBuktiIn,
                           pengguna: Verifikator, db: Db, simpanan: Simpanan) -> dict:
    if data.keputusan not in dict(k.VERIFIKASI):
        raise HTTPException(400, "Keputusan tidak dikenali.")
    inovasi = await muat_inovasi(db, pengguna, inovasi_id, semua=True)
    ind = await cari_indikator(db, indikator_id, inovasi.periode_id, k.SID)
    if data.keputusan == k.DITOLAK and not data.catatan.strip():
        raise HTTPException(400, "Tulis alasan penolakan agar OPD tahu perbaikannya.")
    n = await ambil_atau_buat_nilai_sid(db, inovasi.id, ind.id)
    n.verifikasi, n.catatan_verifikator = data.keputusan, data.catatan
    n.diverifikasi_oleh_id = pengguna.id
    # Cuplikan bukti yang sedang diperiksa verifikator saat ini juga -- kalau nanti
    # berkas/tautan/pilihan berubah, penilaian.verifikasi_efektif otomatis mendeteksinya dan
    # mengembalikan status ke "menunggu".
    n.verifikasi_bukti_berkas = sorted(b.id for b in n.daftar_berkas)
    n.verifikasi_bukti_tautan = n.tautan
    n.verifikasi_bukti_pilihan = n.pilihan
    n.diperbarui_pada = utcnow()
    catat(db, pengguna, f"nilai {data.keputusan}", inovasi.id, str(ind))
    await db.commit()
    return baris_nilai(ind, n, simpanan)
