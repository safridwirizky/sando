"""Impor inovasi dari "Laporan Inovasi Daerah" (PDF) ke basis data -- bagian async.

Pengurai PDF, pencocokan indikator/OPD, dan pembentuk data ada di ``app/laporan_pdf.py`` (murni).
Modul ini hanya memegang alur yang menyimpan: satu transaksi (commit) per berkas, dan satu berkas
yang gagal tidak menghentikan yang lain. Dipanggil dari ``app/cli.py`` (``import-data``).
"""
import asyncio
from collections.abc import Callable, Sequence
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import konstanta as k
from .laporan_pdf import (
    GalatImpor, HasilImpor, LEBAR, OpsiImpor, ada_bukti, baca_pdf, catatan_nilai, cocokkan_baris,
    cocokkan_opd, parse_header, parse_no_registrasi, potong, rakit_data_inovasi, tentukan_pilihan,
)
from .models import OPD, Indikator, Inovasi, NilaiSID, Pengguna, Periode, catat


# ============================================================= basis data (async) ===

async def proses_satu_berkas(
    db: AsyncSession, path: Path, periode: Periode, indikator_sid: Sequence[Indikator],
    pengguna: Pengguna | None, opd_aktif: Sequence[OPD], opd_cadangan: OPD | None, opsi: OpsiImpor,
    cetak: Callable[[str], None],
) -> HasilImpor:
    """Impor satu PDF. Menyimpan (commit) sendiri bila berhasil; pemanggil me-rollback bila melempar."""
    teks_penuh, baris = await asyncio.to_thread(baca_pdf, path)
    if not teks_penuh.strip():
        return HasilImpor(berkas=path.name, status="gagal",
                          pesan="tidak ada teks terbaca (PDF hasil pindai/gambar?)")

    h = parse_header(teks_penuh)
    no_registrasi = parse_no_registrasi(teks_penuh)
    nama = potong(h.get("nama", "").strip(), LEBAR["nama"])
    if not nama:
        return HasilImpor(berkas=path.name, status="gagal", pesan="kolom 1.1 Nama Inovasi tidak terbaca")

    opd, catatan_opd = cocokkan_opd(
        opd_aktif, h.get("nama_inisiator", ""), h.get("urusan", ""), h.get("dibuat_oleh", ""), opd_cadangan)
    if not opd:
        return HasilImpor(berkas=path.name, nama_inovasi=nama, status="gagal",
                          pesan=f"OPD tidak dapat ditentukan ({catatan_opd}); ulangi dengan --opd <kode>")
    cetak(f"  OPD: {opd.nama} ({catatan_opd})")

    data_inovasi = rakit_data_inovasi(
        h, nama_berkas=path.name, no_registrasi=no_registrasi, catatan_opd=catatan_opd, status=opsi.status)
    hasil_cocok, tak_cocok = cocokkan_baris(baris, list(indikator_sid))

    existing = (await db.execute(
        select(Inovasi).where(Inovasi.periode_id == periode.id, Inovasi.opd_id == opd.id, Inovasi.nama == nama)
        .order_by(Inovasi.id).limit(1))).scalar_one_or_none()
    if existing is not None and not opsi.perbarui:
        return HasilImpor(berkas=path.name, nama_inovasi=nama, status="dilewati",
                          pesan="sudah ada (pakai --perbarui untuk menimpa)")

    keyakinan_rendah, tertaut, perlu_bukti_manual = [], 0, []
    for info in hasil_cocok.values():
        ind = info["indikator"]
        pilihan, skor = tentukan_pilihan(ind, info["informasi"], info["basis"])
        info["pilihan"], info["skor_pilihan"] = pilihan, skor
        if pilihan and skor < 0.6:
            keyakinan_rendah.append((ind.kode, ind.nama, info["informasi"], skor))
        if pilihan:
            if info.get("tautan"):
                tertaut += 1
            elif ada_bukti(info["bukti"]):
                perlu_bukti_manual.append((ind.kode, ind.nama))

    if opsi.dry_run:
        cetak(f"  [dry-run] akan {'memperbarui' if existing else 'membuat'} "
              f"'{nama}' ({opd.kode}, status={opsi.status}), "
              f"{len(hasil_cocok)}/{len(indikator_sid)} indikator cocok, "
              f"{len(tak_cocok)} baris tak cocok")
        return HasilImpor(berkas=path.name, nama_inovasi=nama, status="pratinjau",
                          keyakinan_rendah=keyakinan_rendah, tak_cocok=tak_cocok, tertaut=tertaut,
                          perlu_bukti_manual=perlu_bukti_manual)

    if existing is not None:
        for kolom, nilai in data_inovasi.items():
            setattr(existing, kolom, nilai)
        inv, aksi = existing, "diperbarui"
    else:
        inv = Inovasi(
            periode_id=periode.id, opd_id=opd.id,
            dibuat_oleh_id=pengguna.id if pengguna else None,
            diverifikasi_oleh_id=pengguna.id if pengguna and opsi.status == k.TERVERIFIKASI else None,
            **data_inovasi)
        db.add(inv)
        aksi = "dibuat"
    await db.flush()

    nilai_ada = {n.indikator_id: n for n in (await db.execute(
        select(NilaiSID).where(NilaiSID.inovasi_id == inv.id))).scalars()}
    for info in hasil_cocok.values():
        ind = info["indikator"]
        n = nilai_ada.get(ind.id)
        if n is None:
            n = NilaiSID(inovasi_id=inv.id, indikator_id=ind.id)
            db.add(n)
        n.pilihan = info["pilihan"]
        n.basis_ukur = info["basis"]
        n.diperbarui_oleh_id = pengguna.id if pengguna else None
        if info.get("tautan"):
            n.tautan = info["tautan"][0][:500]
        n.catatan = catatan_nilai(info)

    catat(db, pengguna, f"impor PDF ({aksi})", inv.id, f"{path.name} -> {nama}")
    await db.commit()

    cetak(f"  {aksi.capitalize()}: '{nama}' ({opd.kode}) -- "
          f"{len(hasil_cocok)}/{len(indikator_sid)} indikator terisi, "
          f"{tertaut} dengan tautan bukti dukung otomatis")
    return HasilImpor(berkas=path.name, nama_inovasi=nama, status=aksi,
                      keyakinan_rendah=keyakinan_rendah, tak_cocok=tak_cocok,
                      tertaut=tertaut, perlu_bukti_manual=perlu_bukti_manual)


async def impor_berkas(
    db: AsyncSession, berkas_pdf: Sequence[Path], *, periode: Periode, indikator_sid: Sequence[Indikator],
    pengguna: Pengguna | None, opd_cadangan: OPD | None, opsi: OpsiImpor,
    cetak: Callable[[str], None], cetak_galat: Callable[[str], None],
) -> list[HasilImpor]:
    """Impor beberapa PDF berurutan. Satu berkas yang gagal tidak menghentikan yang lain."""
    opd_aktif = list((await db.execute(select(OPD).where(OPD.aktif.is_(True)).order_by(OPD.id))).scalars())
    # ``rollback()`` mengedaluwarsakan SEMUA objek yang masih terikat ke sesi, dan membaca atribut yang
    # kedaluwarsa di sesi async gagal (MissingGreenlet). Data rujukan yang dipakai berkas berikutnya
    # dilepas dari sesi dulu: atributnya sudah terisi dan tidak ada yang perlu dimuat ulang.
    for objek in (periode, pengguna, opd_cadangan, *indikator_sid, *opd_aktif):
        if objek is not None and objek in db:
            db.expunge(objek)
    hasil_semua: list[HasilImpor] = []
    for path in berkas_pdf:
        cetak(f"\n--- {path.name} ---")
        try:
            hasil = await proses_satu_berkas(
                db, path, periode, indikator_sid, pengguna, opd_aktif, opd_cadangan, opsi, cetak)
        except GalatImpor:
            raise
        except Exception as e:  # noqa: BLE001 -- satu berkas gagal tidak menghentikan yang lain
            await db.rollback()
            hasil = HasilImpor(berkas=path.name, status="gagal", pesan=str(e))
            cetak_galat(f"  Gagal: {e}")
        hasil_semua.append(hasil)
    return hasil_semua
