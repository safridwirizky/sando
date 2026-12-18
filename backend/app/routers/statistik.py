"""Statistik, IID Kabupaten, IIPD per Perangkat Daerah, rekap per OPD, dan ekspor CSV format IGA.

Dua indeks, keduanya dari inovasi tahap Penerapan:

* IID Kabupaten Rote Ndao (juknis IID Kemendagri, ``penilaian.proyeksi_iid``): seluruh daerah dari 15 indikator
  Satuan Pemerintah Daerah dan semua inovasi. Tampil di dashboard admin/verifikator (``mode`` "iid").
* IIPD (juknis IIPD, ``penilaian.proyeksi_iipd``): SATU Perangkat Daerah/Unit Pelaksana dari 6 indikator Satuan
  Perangkat Daerah-nya dan inovasinya. Tampil di dashboard operator (PD-nya sendiri), atau untuk PD pilihan
  admin/verifikator lewat ``opd_id`` (``mode`` "iipd"); rekap seluruh PD ada di ``/statistik/opd``.
"""
import csv
import io
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import iga
from .. import konstanta as k
from ..deps import Db, PenggunaLogin, Verifikator
from ..layanan import (
    daftar_inovasi, hitung_semua, indikator_spd_aktif, indikator_spd_pd_aktif, nilai_spd_pemda,
    nilai_spd_per_opd, opd_ringkas, periode_aktif, periode_dari_id, tidak_ditemukan,
)
from ..models import OPD, Inovasi, Periode, catat
from ..penilaian import HasilNilai, iipd_opd, proyeksi_iid, skor_spd_pemda
from ..schemas import RekapOPDOut, RingkasanOut

router = APIRouter(prefix="/statistik", tags=["statistik"])
router_ekspor = APIRouter(prefix="/ekspor", tags=["ekspor"])

Pasangan = list[tuple[Inovasi, HasilNilai]]


async def _iipd_tiap_opd(db: AsyncSession, periode: Periode, pasangan: Pasangan,
                         ) -> list[tuple[OPD, Pasangan, dict[str, Any], dict[str, Any]]]:
    """Untuk setiap OPD aktif (urut nama): inovasinya, IIPD klaim, dan IIPD terverifikasi."""
    per_opd: dict[int, Pasangan] = defaultdict(list)
    for i, h in pasangan:
        per_opd[i.opd_id].append((i, h))
    indikator_spd = (await indikator_spd_pd_aktif(db, {periode.id}))[periode.id]
    nilai = await nilai_spd_per_opd(db, periode.id)
    daftar_opd = (await db.execute(select(OPD).where(OPD.aktif.is_(True)).order_by(OPD.nama))).scalars()
    hasil = []
    for opd in daftar_opd:
        isi = per_opd.get(opd.id, [])
        klaim, terverifikasi = iipd_opd(isi, nilai.get(opd.id, []), indikator_spd)
        hasil.append((opd, isi, klaim, terverifikasi))
    return hasil


async def _iid_kabupaten(db: AsyncSession, periode: Periode, pasangan: Pasangan,
                         ) -> tuple[dict[str, Any], dict[str, Any]]:
    """(IID klaim, IID terverifikasi) Kabupaten dari seluruh inovasi dan 15 indikator SPD pemda.

    Skor SPD diisi verifikator/admin sendiri, jadi sama untuk klaim dan terverifikasi. Pembagi minimal dan
    minimal urusan wajib pelayanan dasar dibaca dari periode (nilai tahun penilaiannya)."""
    indikator = (await indikator_spd_aktif(db, {periode.id}))[periode.id]
    skor_spd = skor_spd_pemda(await nilai_spd_pemda(db, periode.id), indikator)
    parameter = {"pembagi_minimal": periode.pembagi_minimal, "min_urusan": periode.min_urusan_yandas,
                 "tahun": periode.tahun}
    return (proyeksi_iid(pasangan, terverifikasi=False, skor_spd=skor_spd, **parameter),
            proyeksi_iid(pasangan, terverifikasi=True, skor_spd=skor_spd, **parameter))


@router.get("/ringkasan", response_model=RingkasanOut)
async def ringkasan(pengguna: PenggunaLogin, db: Db, opd_id: int | None = None) -> dict:
    """Ringkasan dashboard. Admin/verifikator: IID Kabupaten atas seluruh daerah, atau IIPD satu PD bila
    ``opd_id`` diberikan. Operator: IIPD PD-nya sendiri."""
    periode = await periode_aktif(db)
    opd: OPD | None
    if pengguna.bisa_verifikasi:
        opd = await db.get(OPD, opd_id) if opd_id else None
        if opd_id and opd is None:
            raise tidak_ditemukan()
    else:
        if opd_id and opd_id != pengguna.opd_id:
            raise HTTPException(403, "Data ini milik Perangkat Daerah lain.")
        opd = pengguna.opd
    mode = "iid" if (pengguna.bisa_verifikasi and opd is None) else "iipd"

    kondisi = [Inovasi.periode_id == periode.id]
    if opd is not None:
        kondisi.append(Inovasi.opd_id == opd.id)
    pasangan = await hitung_semua(db, await daftar_inovasi(db, pengguna, *kondisi))
    daftar = [i for i, _ in pasangan]

    iid_klaim = iid_terverifikasi = iipd_klaim = iipd_terverifikasi = None
    sebaran: list[dict] = []
    if mode == "iid":
        iid_klaim, iid_terverifikasi = await _iid_kabupaten(db, periode, pasangan)
        kategori = [terverifikasi["kategori"] for _, _, _, terverifikasi in
                    await _iipd_tiap_opd(db, periode, pasangan)]
        sebaran = [{"label": nama, "jumlah": kategori.count(nama)} for nama in iga.DAFTAR_KATEGORI_IIPD]
    elif opd is not None:
        indikator_spd = (await indikator_spd_pd_aktif(db, {periode.id}))[periode.id]
        nilai = (await nilai_spd_per_opd(db, periode.id, opd.id)).get(opd.id, [])
        iipd_klaim, iipd_terverifikasi = iipd_opd(pasangan, nilai, indikator_spd)

    opd_aktif = set((await db.execute(select(OPD.id).where(OPD.aktif.is_(True)))).scalars())
    terlibat = {i.opd_id for i in daftar}

    def hitung(bidang: str, pilihan: tuple[tuple[str, str], ...]) -> list[dict]:
        return [{"label": label, "jumlah": sum(1 for i in daftar if getattr(i, bidang) == kode)}
                for kode, label in pilihan]

    return {
        "tahun": periode.tahun,
        "mode": mode,
        "opd": opd_ringkas(opd) if opd is not None else None,
        "total_inovasi": len(daftar),
        # "layak" mengikuti indeks yang sedang ditampilkan: IID (termasuk syarat umur) atau IIPD (tanpa umur).
        "layak": sum(1 for _, h in pasangan if (h.layak_iid if mode == "iid" else h.layak)),
        "menunggu_verifikasi": sum(1 for i in daftar if i.status == k.DIAJUKAN),
        "terverifikasi": sum(1 for i in daftar if i.status == k.TERVERIFIKASI),
        "opd_terlibat": len(terlibat),
        "opd_belum_lapor": len(opd_aktif - terlibat),
        "iid_klaim": iid_klaim,
        "iid_terverifikasi": iid_terverifikasi,
        "iipd_klaim": iipd_klaim,
        "iipd_terverifikasi": iipd_terverifikasi,
        "sebaran_kategori": sebaran,
        "per_tahapan": hitung("tahapan", k.TAHAPAN),
        "per_bentuk": hitung("bentuk", k.BENTUK),
    }


@router.get("/opd", response_model=list[RekapOPDOut])
async def rekap_opd(_: Verifikator, db: Db) -> list[dict]:
    """IIPD semua Perangkat Daerah aktif, diurut dari IIPD terverifikasi tertinggi."""
    periode = await periode_aktif(db)
    pasangan = await hitung_semua(db, await daftar_inovasi(db, None, Inovasi.periode_id == periode.id))
    hasil = []
    for opd, isi, klaim, terverifikasi in await _iipd_tiap_opd(db, periode, pasangan):
        hasil.append({
            "opd": opd_ringkas(opd),
            "jumlah": len(isi),
            "penerapan": sum(1 for i, _ in isi if i.tahapan == k.PENERAPAN),
            "terverifikasi": sum(1 for i, _ in isi if i.status == k.TERVERIFIKASI),
            "layak": sum(1 for _, h in isi if h.layak),
            "skor_spd_klaim": klaim["skor_spd"], "skor_spd_terverifikasi": terverifikasi["skor_spd"],
            "skor_sipd_klaim": klaim["skor_sipd"], "skor_sipd_terverifikasi": terverifikasi["skor_sipd"],
            "iipd_klaim": klaim["indeks"], "iipd_terverifikasi": terverifikasi["indeks"],
            "kategori_klaim": klaim["kategori"], "kategori_terverifikasi": terverifikasi["kategori"],
        })
    return sorted(hasil, key=lambda x: (-x["iipd_terverifikasi"], -x["iipd_klaim"], x["opd"]["nama"]))


@router_ekspor.get("/iga")
async def ekspor_iga(pengguna: Verifikator, db: Db, periode_id: int | None = None) -> Response:
    """CSV berkolom formulir IGA, hanya inovasi terverifikasi dan lolos kelayakan IID (termasuk syarat umur)."""
    periode = await periode_dari_id(db, periode_id)
    daftar = await daftar_inovasi(db, None, Inovasi.periode_id == periode.id,
                                  Inovasi.status == k.TERVERIFIKASI)
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(["No", "Nama Inovasi", "OPD Pelaksana", "Tahapan", "Inisiator", "Nama Inisiator",
                "Klasifikasi", "Jenis", "Bentuk", "Asta Cita", "Klaster PKPN", "Urusan",
                "Waktu Uji Coba", "Penerapan Awal", "Pengembangan Terbaru", "Rancang Bangun",
                "Tujuan", "Manfaat", "Hasil", "Anggaran", "Skor SIPD Terverifikasi"])
    n = 0
    for i, h in await hitung_semua(db, daftar):
        if not h.layak_iid:
            continue
        n += 1
        w.writerow([n, i.nama, i.opd.nama, k.label(k.TAHAPAN, i.tahapan), k.label(k.INISIATOR, i.inisiator),
                    i.nama_inisiator, k.label(k.KLASIFIKASI, i.klasifikasi), k.label(k.JENIS, i.jenis),
                    k.label(k.BENTUK, i.bentuk), k.label(k.ASTA_CITA, i.asta_cita) or "",
                    k.label(k.PKPN, i.pkpn_klaster) or "", i.urusan,
                    i.mulai_uji_coba or "", i.mulai_penerapan or "",
                    i.pengembangan_terbaru or "", i.rancang_bangun, i.tujuan, i.manfaat,
                    i.hasil, i.anggaran or "", f"{h.skor_terverifikasi} dari {iga.MAKS_SID_INDIKATOR}"])
    catat(db, pengguna, "ekspor CSV", periode.tahun, f"{n} inovasi")
    await db.commit()
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="inovasi-rote-ndao-{periode.tahun}.csv"'})
