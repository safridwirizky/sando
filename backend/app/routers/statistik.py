"""Statistik, proyeksi indeks, rekap per OPD, dan ekspor CSV format IGA."""
import csv
import io
from collections import defaultdict

from fastapi import APIRouter
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from .. import konstanta as k
from ..deps import Db, PenggunaLogin, Verifikator
from ..layanan import daftar_inovasi, hitung_semua, opd_ringkas, periode_aktif, periode_dari_id
from ..models import OPD, Inovasi, NilaiSPD, Periode, catat
from ..penilaian import NOL, proyeksi, rata_satu_desimal, skor_nilai
from ..schemas import RekapOPDOut, RingkasanOut

router = APIRouter(prefix="/statistik", tags=["statistik"])
router_ekspor = APIRouter(prefix="/ekspor", tags=["ekspor"])


async def hitung_skor_spd(db: AsyncSession, periode: Periode):
    """Jumlah skor seluruh baris SPD periode itu (bukti dukung dihitung seperti SID)."""
    baris = await db.execute(
        select(NilaiSPD).where(NilaiSPD.periode_id == periode.id)
        .options(joinedload(NilaiSPD.indikator), selectinload(NilaiSPD.daftar_berkas)))
    return sum((skor_nilai(n, n.indikator.bobot) for n in baris.scalars().unique()), NOL)


@router.get("/ringkasan", response_model=RingkasanOut)
async def ringkasan(pengguna: PenggunaLogin, db: Db) -> dict:
    periode = await periode_aktif(db)
    pasangan = await hitung_semua(db, await daftar_inovasi(db, pengguna, Inovasi.periode_id == periode.id))
    daftar = [i for i, _ in pasangan]
    skor_spd = await hitung_skor_spd(db, periode) if pengguna.bisa_verifikasi else None
    opd_aktif = set((await db.execute(select(OPD.id).where(OPD.aktif.is_(True)))).scalars())
    terlibat = {i.opd_id for i in daftar}

    def hitung(bidang: str, pilihan: tuple[tuple[str, str], ...]) -> list[dict]:
        return [{"label": label, "jumlah": sum(1 for i in daftar if getattr(i, bidang) == kode)}
                for kode, label in pilihan]

    return {
        "tahun": periode.tahun,
        "total_inovasi": len(daftar),
        "layak": sum(1 for _, h in pasangan if h.layak),
        "menunggu_verifikasi": sum(1 for i in daftar if i.status == k.DIAJUKAN),
        "terverifikasi": sum(1 for i in daftar if i.status == k.TERVERIFIKASI),
        "opd_terlibat": len(terlibat),
        "opd_belum_lapor": len(opd_aktif - terlibat),
        "proyeksi_klaim": proyeksi(pasangan, terverifikasi=False,
                                   bisa_verifikasi=pengguna.bisa_verifikasi, skor_spd=skor_spd),
        "proyeksi_terverifikasi": proyeksi(pasangan, terverifikasi=True,
                                           bisa_verifikasi=pengguna.bisa_verifikasi, skor_spd=skor_spd),
        "per_tahapan": hitung("tahapan", k.TAHAPAN),
        "per_bentuk": hitung("bentuk", k.BENTUK),
    }


@router.get("/opd", response_model=list[RekapOPDOut])
async def rekap_opd(_: Verifikator, db: Db) -> list[dict]:
    periode = await periode_aktif(db)
    pasangan = await hitung_semua(db, await daftar_inovasi(db, None, Inovasi.periode_id == periode.id))
    per_opd: dict[int, list] = defaultdict(list)
    for i, h in pasangan:
        per_opd[i.opd_id].append((i, h))
    daftar_opd = (await db.execute(select(OPD).where(OPD.aktif.is_(True)).order_by(OPD.nama))).scalars()
    hasil = []
    for opd in daftar_opd:
        isi = per_opd.get(opd.id, [])
        hasil.append({
            "opd": opd_ringkas(opd),
            "jumlah": len(isi),
            "terverifikasi": sum(1 for i, _ in isi if i.status == k.TERVERIFIKASI),
            "layak": sum(1 for _, h in isi if h.layak),
            "rata_skor_klaim": rata_satu_desimal(sum((h.skor_klaim for _, h in isi), NOL), len(isi)),
            "rata_skor_terverifikasi": rata_satu_desimal(
                sum((h.skor_terverifikasi for _, h in isi), NOL), len(isi)),
        })
    return sorted(hasil, key=lambda x: (-x["jumlah"], -x["rata_skor_terverifikasi"]))


@router_ekspor.get("/iga")
async def ekspor_iga(pengguna: Verifikator, db: Db, periode_id: int | None = None) -> Response:
    """CSV berkolom formulir IGA, hanya inovasi terverifikasi dan lolos kelayakan."""
    periode = await periode_dari_id(db, periode_id)
    daftar = await daftar_inovasi(db, None, Inovasi.periode_id == periode.id,
                                  Inovasi.status == k.TERVERIFIKASI)
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(["No", "Nama Inovasi", "OPD Pelaksana", "Tahapan", "Inisiator", "Nama Inisiator",
                "Klasifikasi", "Jenis", "Bentuk", "Asta Cita", "Klaster PKPN", "Urusan",
                "Waktu Uji Coba", "Penerapan Awal", "Pengembangan Terbaru", "Rancang Bangun",
                "Tujuan", "Manfaat", "Hasil", "Anggaran", "Skor SID Terverifikasi"])
    n = 0
    for i, h in await hitung_semua(db, daftar):
        if not h.layak:
            continue
        n += 1
        w.writerow([n, i.nama, i.opd.nama, k.label(k.TAHAPAN, i.tahapan), k.label(k.INISIATOR, i.inisiator),
                    i.nama_inisiator, k.label(k.KLASIFIKASI, i.klasifikasi), k.label(k.JENIS, i.jenis),
                    k.label(k.BENTUK, i.bentuk), k.label(k.ASTA_CITA, i.asta_cita) or "",
                    k.label(k.PKPN, i.pkpn_klaster) or "", i.urusan,
                    i.mulai_uji_coba or "", i.mulai_penerapan or "",
                    i.pengembangan_terbaru or "", i.rancang_bangun, i.tujuan, i.manfaat,
                    i.hasil, i.anggaran or "", f"{h.skor_terverifikasi} dari 111"])
    catat(db, pengguna, "ekspor CSV", periode.tahun, f"{n} inovasi")
    await db.commit()
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="inovasi-rote-ndao-{periode.tahun}.csv"'})
