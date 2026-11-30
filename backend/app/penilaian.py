"""Aturan skor, kelayakan, dan proyeksi indeks inovasi -- fungsi murni.

Semua fungsi bekerja pada objek yang SUDAH dimuat lengkap (``inovasi.nilai`` dengan
``daftar_berkas`` di tiap nilai) dan pada daftar indikator SID aktif milik periodenya,
yang dimuat sekali untuk banyak inovasi (lihat ``layanan.indikator_sid_aktif``). Tidak
ada akses basis data di sini, sehingga aturannya bisa diuji tanpa PostgreSQL dan tidak
bisa memicu N+1 query.

Aturan dasarnya (tidak berubah dari versi Django):

* Parameter terpilih baru menyumbang skor bila ada bukti dukung: berkas terunggah, atau
  tautan (dipakai saat berkas lebih dari 1 MB). Klaim tanpa bukti bernilai nol.
* Keputusan verifikator (diterima/ditolak) hanya berlaku selama berkas, tautan, dan
  pilihan masih persis sama dengan yang diperiksa; kalau berubah, kembali "menunggu".
* Skor terverifikasi hanya menghitung baris yang masih berstatus "diterima".
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Sequence

from . import iga
from . import konstanta as k

BATAS_AWAL = date(2025, 1, 1)
BATAS_AKHIR = date(2026, 12, 31)
MIN_KATA_RANCANG_BANGUN = 300
NOL = Decimal("0")


def ada_bukti(nilai: Any) -> bool:
    """Berkas terunggah atau tautan. ``nilai.daftar_berkas`` harus sudah dimuat."""
    return bool(nilai.daftar_berkas) or bool(nilai.tautan)


def skor_nilai(nilai: Any, bobot: Decimal) -> Decimal:
    """Skor satu baris indikator (NilaiSPD atau NilaiSID)."""
    if not ada_bukti(nilai):
        return NOL
    return iga.skor_baris(bobot, nilai.pilihan)


def verifikasi_efektif(nilai: Any) -> str:
    """Status diterima/ditolak cuma berlaku selama bukti yang diperiksa verifikator (set
    berkas, tautan, dan pilihan persis saat itu) belum berubah. Begitu berkas ditambah atau
    dihapus, tautan diedit, atau pilihan diganti, baris ini otomatis kembali "menunggu"."""
    if nilai.verifikasi == k.MENUNGGU:
        return k.MENUNGGU
    cocok = (
        sorted(b.id for b in nilai.daftar_berkas) == sorted(nilai.verifikasi_bukti_berkas or [])
        and nilai.tautan == nilai.verifikasi_bukti_tautan
        and nilai.pilihan == nilai.verifikasi_bukti_pilihan
    )
    return nilai.verifikasi if cocok else k.MENUNGGU


def skor_inovasi(inovasi: Any, indikator_sid: Sequence[Any], *, hanya_terverifikasi: bool) -> Decimal:
    """Skor SID satu inovasi atas indikator SID aktif periodenya (maksimum 111)."""
    per_indikator = {n.indikator_id: n for n in inovasi.nilai}
    total = NOL
    for ind in indikator_sid:
        n = per_indikator.get(ind.id)
        if n is None or not n.pilihan:
            continue
        if hanya_terverifikasi and verifikasi_efektif(n) != k.DITERIMA:
            continue
        total += skor_nilai(n, ind.bobot)
    return total


def wajib_belum_terisi(inovasi: Any, indikator_sid: Sequence[Any]) -> list[Any]:
    """Indikator mandatori yang masih kosong."""
    pilihan = {n.indikator_id: n.pilihan for n in inovasi.nilai}
    return [ind for ind in indikator_sid if ind.wajib and not pilihan.get(ind.id)]


def masalah_kelayakan(inovasi: Any) -> list[str]:
    """Syarat umur inovasi dan panjang rancang bangun, Lampiran I butir IV.B."""
    pesan: list[str] = []
    mulai, kembang = inovasi.mulai_penerapan, inovasi.pengembangan_terbaru
    if not mulai:
        pesan.append("Waktu penerapan awal belum diisi.")
    elif mulai > BATAS_AKHIR:
        pesan.append("Penerapan setelah 31 Desember 2026, belum bisa dilaporkan tahun ini.")
    elif mulai < BATAS_AWAL and not kembang:
        pesan.append("Penerapan sebelum 2025. Isi waktu pengembangan terbaru, "
                     "atau inovasi ini tidak memenuhi syarat.")
    elif kembang and not (BATAS_AWAL <= kembang <= BATAS_AKHIR):
        pesan.append("Pengembangan terbaru di luar rentang 2025 sampai 2026.")

    kata = len((inovasi.rancang_bangun or "").split())
    if kata < MIN_KATA_RANCANG_BANGUN:
        pesan.append(f"Rancang bangun baru {kata} kata, minimal {MIN_KATA_RANCANG_BANGUN}.")
    return pesan


def persen(skor: Decimal) -> int:
    return round(skor / iga.MAKS_SID_INDIKATOR * 100)


@dataclass(frozen=True)
class HasilNilai:
    """Seluruh angka turunan satu inovasi, dihitung sekali."""
    skor_klaim: Decimal
    skor_terverifikasi: Decimal
    persen_klaim: int
    persen_terverifikasi: int
    klasifikasi_kematangan: str
    wajib_belum_terisi: list[Any]
    masalah_kelayakan: list[str]
    layak: bool


def nilai_inovasi(inovasi: Any, indikator_sid: Sequence[Any]) -> HasilNilai:
    klaim = skor_inovasi(inovasi, indikator_sid, hanya_terverifikasi=False)
    terverifikasi = skor_inovasi(inovasi, indikator_sid, hanya_terverifikasi=True)
    kosong = wajib_belum_terisi(inovasi, indikator_sid)
    masalah = masalah_kelayakan(inovasi)
    return HasilNilai(
        skor_klaim=klaim,
        skor_terverifikasi=terverifikasi,
        persen_klaim=persen(klaim),
        persen_terverifikasi=persen(terverifikasi),
        klasifikasi_kematangan=iga.klasifikasi_kematangan(klaim),
        wajib_belum_terisi=kosong,
        masalah_kelayakan=masalah,
        layak=not masalah and not kosong,
    )


# ------------------------------------------------------------------ proyeksi

def urusan_yandas_terisi(daftar_inovasi: Sequence[Any]) -> list[str]:
    dipakai = {i.urusan.strip().lower() for i in daftar_inovasi if i.urusan}
    return [u for u in iga.URUSAN_YANDAS if u.lower() in dipakai]


def proyeksi(pasangan: Sequence[tuple[Any, HasilNilai]], *, terverifikasi: bool,
             bisa_verifikasi: bool, skor_spd: Decimal | None) -> dict:
    """Proyeksi indeks. Bila ``terverifikasi``, hanya nilai yang sudah disetujui verifikator
    dan inovasi yang lolos syarat kelayakan yang dihitung.

    Admin/Verifikator melihat proyeksi penuh Lampiran I -- termasuk SPD daerah (``skor_spd``
    wajib diisi) dan syarat sebaran urusan wajib pelayanan dasar -- atas seluruh inovasi
    yang terlihat baginya. Operator OPD memakai rumus khusus Perangkat Daerah: tanpa SPD dan
    tanpa syarat urusan wajib pelayanan dasar, dan hanya inovasi tahap Penerapan yang dihitung
    (lihat ``iga.hitung_indeks_pd``).
    """
    dipakai = [(i, h) for i, h in pasangan if h.layak] if terverifikasi else list(pasangan)

    def skor_dari(daftar: Sequence[tuple[Any, HasilNilai]]) -> list[Decimal]:
        return [h.skor_terverifikasi if terverifikasi else h.skor_klaim for _, h in daftar]

    if bisa_verifikasi:
        terisi = urusan_yandas_terisi([i for i, _ in dipakai])
        hasil = iga.hitung_indeks(skor_spd if skor_spd is not None else NOL, skor_dari(dipakai), len(terisi))
        hasil["skor_spd_maks"] = iga.MAKS_SPD
        hasil["yandas_terisi"] = terisi
        hasil["yandas_kosong"] = [u for u in iga.URUSAN_YANDAS if u not in terisi]
    else:
        dipakai_pd = [(i, h) for i, h in dipakai if i.tahapan == k.PENERAPAN]
        hasil = iga.hitung_indeks_pd(skor_dari(dipakai_pd))
        hasil["skor_spd_maks"] = None
        hasil["yandas_terisi"] = []
        hasil["yandas_kosong"] = []
    return hasil


def rata_satu_desimal(total: Decimal, jumlah: int) -> Decimal:
    return round(total / (jumlah or 1), 1)
