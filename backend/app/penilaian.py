"""Aturan skor, kelayakan, dan indeks (IID kabupaten dan IIPD per Perangkat Daerah) -- fungsi murni.

Semua fungsi bekerja pada objek yang SUDAH dimuat lengkap (``inovasi.nilai`` dan nilai SPD dengan
``daftar_berkas`` di tiap nilai) dan pada daftar indikator aktif milik periodenya, yang dimuat sekali
untuk banyak inovasi (lihat ``layanan.indikator_sid_aktif``, ``layanan.indikator_spd_aktif`` dan
``layanan.indikator_spd_pd_aktif``). Tidak ada akses basis data di sini, sehingga aturannya bisa diuji
tanpa PostgreSQL dan tidak bisa memicu N+1 query.

Aturan dasarnya (juknis IID Bab IX-XI dan juknis IIPD):

* Parameter/nilai terpilih baru menyumbang skor bila ada bukti dukung: berkas terunggah, atau tautan
  (dipakai saat berkas lebih dari 1 MB). Klaim tanpa bukti bernilai nol.
* Keputusan verifikator (diterima/ditolak) hanya berlaku selama berkas, tautan, dan pilihan masih
  persis sama dengan yang diperiksa; kalau berubah, kembali "menunggu".
* Skor terverifikasi hanya menghitung baris yang masih berstatus "diterima".
* Hanya inovasi tahap Penerapan yang dinilai (IID dan IIPD sama); Inisiatif dan Uji Coba cukup didata.
* Kelayakan inovasi: rancang bangun minimal 300 kata dan seluruh indikator mandatori SIPD terisi (berlaku
  untuk IID dan IIPD). Syarat umur inovasi (jendela waktu penerapan) hanya berlaku untuk IID.
* IIPD dihitung per Perangkat Daerah/Unit Pelaksana (``proyeksi_iipd``, rumus di ``iga.hitung_iipd``);
  IID dihitung untuk seluruh kabupaten (``proyeksi_iid``, rumus di ``iga.hitung_indeks``).
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Sequence

from . import iga
from . import konstanta as k

MIN_KATA_RANCANG_BANGUN = 300
NOL = Decimal("0")

_BULAN = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
          "Oktober", "November", "Desember")


def tanggal_indonesia(tanggal: date) -> str:
    return f"{tanggal.day} {_BULAN[tanggal.month - 1]} {tanggal.year}"


def rentang_jendela(tahun: int) -> str:
    """Jendela umur inovasi IID tahun ``tahun`` sebagai teks, mis. '1 Januari 2024 s.d. 31 Desember 2025'."""
    awal, akhir = iga.jendela_penerapan(tahun)
    return f"{tanggal_indonesia(awal)} s.d. {tanggal_indonesia(akhir)}"


def ada_bukti(nilai: Any) -> bool:
    """Berkas terunggah atau tautan. ``nilai.daftar_berkas`` harus sudah dimuat."""
    return bool(nilai.daftar_berkas) or bool(nilai.tautan)


def skor_nilai(nilai: Any, bobot: Decimal, maks: int = iga.MAKS_PILIHAN) -> Decimal:
    """Skor satu baris indikator (NilaiSPD atau NilaiSID). ``maks`` = pilihan tertinggi aspeknya:
    3 untuk SPD pemda dan SIPD (bawaan), 4 untuk SPD perangkat daerah."""
    if not ada_bukti(nilai):
        return NOL
    return iga.skor_baris(bobot, nilai.pilihan, maks)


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


# ------------------------------------------------------------------ SPD pemerintah daerah (IID)

def skor_spd_pemda(nilai_spd: Sequence[Any], indikator_spd: Sequence[Any]) -> Decimal:
    """Skor SPD IID kabupaten: jumlah bobot x nilai (0-3) atas 15 indikator SPD aktif (maksimum 63).

    ``nilai_spd`` = baris NilaiSPD tingkat kabupaten pada periodenya (``opd_id`` kosong). Baris tanpa
    bukti bernilai 0. Isian ini dikerjakan verifikator/admin sendiri, jadi tidak ada keputusan
    "diterima/ditolak" yang perlu ditunggu: klaim dan terverifikasi memakai angka yang sama."""
    per_indikator = {n.indikator_id: n for n in nilai_spd}
    total = NOL
    for ind in indikator_spd:
        n = per_indikator.get(ind.id)
        if n is None or not n.pilihan:
            continue
        total += skor_nilai(n, ind.bobot)
    return total


# ------------------------------------------------------------------ SPD perangkat daerah (IIPD)

def jumlah_nilai_spd_pd(nilai_spd: Sequence[Any], indikator_spd_pd: Sequence[Any], *,
                        hanya_terverifikasi: bool) -> Decimal:
    """Jumlah nilai indikator SPD perangkat daerah aktif satu PD (maksimum 24 untuk 6 indikator).

    ``nilai_spd`` = baris NilaiSPD milik PD itu pada periodenya (boleh berisi baris indikator lain
    yang tidak aktif; diabaikan). Baris tanpa bukti bernilai 0; dengan ``hanya_terverifikasi`` hanya
    baris yang masih berstatus "diterima" yang dihitung."""
    per_indikator = {n.indikator_id: n for n in nilai_spd}
    total = NOL
    for ind in indikator_spd_pd:
        n = per_indikator.get(ind.id)
        if n is None or not n.pilihan:
            continue
        if hanya_terverifikasi and verifikasi_efektif(n) != k.DITERIMA:
            continue
        total += skor_nilai(n, ind.bobot, iga.MAKS_PILIHAN_SPD_PD)
    return total


# ------------------------------------------------------------------ SIPD (per inovasi)

def skor_inovasi(inovasi: Any, indikator_sid: Sequence[Any], *, hanya_terverifikasi: bool) -> Decimal:
    """Skor SIPD satu inovasi atas 20 indikator aktif periodenya (maksimum 111)."""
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
    """Indikator mandatori SIPD yang masih kosong."""
    pilihan = {n.indikator_id: n.pilihan for n in inovasi.nilai}
    return [ind for ind in indikator_sid if ind.wajib and not pilihan.get(ind.id)]


def masalah_kelayakan(inovasi: Any) -> list[str]:
    """Syarat kelayakan yang berlaku untuk IID dan IIPD: rancang bangun minimal 300 kata. (Indikator
    mandatori diperiksa terpisah oleh ``wajib_belum_terisi``; syarat umur hanya untuk IID, lihat
    ``masalah_umur``.)"""
    kata = len((inovasi.rancang_bangun or "").split())
    if kata < MIN_KATA_RANCANG_BANGUN:
        return [f"Rancang bangun baru {kata} kata, minimal {MIN_KATA_RANCANG_BANGUN}."]
    return []


def masalah_umur(inovasi: Any, tahun: int) -> list[str]:
    """Syarat umur inovasi untuk IID tahun ``tahun``: penerapan awal atau pengembangan terbaru harus jatuh
    pada ``iga.jendela_penerapan(tahun)`` (inovasi berumur paling lama 2 tahun). IIPD tidak memakai syarat
    ini, jadi hasilnya tidak memengaruhi ``layak`` maupun skor IIPD."""
    awal, akhir = iga.jendela_penerapan(tahun)
    mulai, kembang = inovasi.mulai_penerapan, inovasi.pengembangan_terbaru
    if not mulai:
        return ["Waktu penerapan awal belum diisi."]
    if mulai > akhir:
        return [f"Penerapan setelah {tanggal_indonesia(akhir)}, belum bisa dinilai pada IID {tahun}."]
    if mulai < awal and not kembang:
        return [f"Penerapan sebelum {awal.year}. Isi waktu pengembangan terbaru, "
                f"atau inovasi ini tidak memenuhi syarat umur IID {tahun}."]
    if kembang and not (awal <= kembang <= akhir):
        return [f"Pengembangan terbaru di luar rentang {awal.year} sampai {akhir.year}."]
    return []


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
    masalah_kelayakan: list[str]   # syarat bersama IID dan IIPD (300 kata)
    layak: bool                    # lolos syarat bersama dan semua indikator mandatori terisi
    masalah_umur: list[str]        # syarat umur: khusus IID; kosong bila tahun periode tidak diberikan
    layak_iid: bool                # ``layak`` dan lolos syarat umur


def nilai_inovasi(inovasi: Any, indikator_sid: Sequence[Any], tahun: int | None = None) -> HasilNilai:
    """``tahun`` = tahun periode inovasi; dipakai untuk syarat umur IID. Tanpa ``tahun`` syarat umur
    dilewati (hasil IID tidak boleh dipercaya)."""
    klaim = skor_inovasi(inovasi, indikator_sid, hanya_terverifikasi=False)
    terverifikasi = skor_inovasi(inovasi, indikator_sid, hanya_terverifikasi=True)
    kosong = wajib_belum_terisi(inovasi, indikator_sid)
    masalah = masalah_kelayakan(inovasi)
    umur = masalah_umur(inovasi, tahun) if tahun is not None else []
    layak = not masalah and not kosong
    return HasilNilai(
        skor_klaim=klaim,
        skor_terverifikasi=terverifikasi,
        persen_klaim=persen(klaim),
        persen_terverifikasi=persen(terverifikasi),
        klasifikasi_kematangan=iga.klasifikasi_kematangan(klaim),
        wajib_belum_terisi=kosong,
        masalah_kelayakan=masalah,
        layak=layak,
        masalah_umur=umur,
        layak_iid=layak and not umur,
    )


# ------------------------------------------------------------------ proyeksi indeks

def urusan_yandas_terisi(daftar_inovasi: Sequence[Any]) -> list[str]:
    """Urusan wajib pelayanan dasar yang dicakup inovasi-inovasi ini (pencocokan nama tanpa peduli
    huruf besar/kecil dan spasi di tepi)."""
    dipakai = {i.urusan.strip().lower() for i in daftar_inovasi if i.urusan}
    return [u for u in iga.URUSAN_YANDAS if u.lower() in dipakai]


def proyeksi_iipd(pasangan: Sequence[tuple[Any, HasilNilai]], *, terverifikasi: bool,
                  jumlah_nilai_spd: Decimal) -> dict[str, Any]:
    """IIPD SATU Perangkat Daerah/Unit Pelaksana.

    ``pasangan`` = inovasi PD itu beserta hasil nilainya; ``jumlah_nilai_spd`` = jumlah nilai 6
    indikator SPD perangkat daerah (``jumlah_nilai_spd_pd``, sudah menurut klaim atau terverifikasi).

    Hanya inovasi pada tahap Penerapan yang masuk hitungan -- skor 20 indikatornya (dibagi MAKS(2, n))
    dan indikator Jumlah Inovasi; inovasi Inisiatif dan Uji Coba tidak dihitung (``bukan_penerapan``).
    Dengan ``terverifikasi``, hanya inovasi yang sudah dinyatakan terverifikasi oleh verifikator dan
    lolos syarat kelayakan yang dipakai, dan skornya hanya dari baris yang diterima; tanpa itu (klaim)
    semua inovasi yang sudah diisi OPD dihitung dengan skor klaimnya. Syarat umur tidak dipakai."""
    if terverifikasi:
        dipakai = [(i, h) for i, h in pasangan if h.layak and i.status == k.TERVERIFIKASI]
    else:
        dipakai = list(pasangan)
    penerapan = [(i, h) for i, h in dipakai if i.tahapan == k.PENERAPAN]
    skor = [h.skor_terverifikasi if terverifikasi else h.skor_klaim for _, h in penerapan]
    hasil = iga.hitung_iipd(jumlah_nilai_spd, skor)
    hasil["bukan_penerapan"] = len(dipakai) - len(penerapan)
    return hasil


def iipd_opd(pasangan: Sequence[tuple[Any, HasilNilai]], nilai_spd: Sequence[Any],
             indikator_spd_pd: Sequence[Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(IIPD klaim, IIPD terverifikasi) satu Perangkat Daerah dari inovasi dan baris SPD-nya."""
    klaim = proyeksi_iipd(pasangan, terverifikasi=False, jumlah_nilai_spd=jumlah_nilai_spd_pd(
        nilai_spd, indikator_spd_pd, hanya_terverifikasi=False))
    verifikasi = proyeksi_iipd(pasangan, terverifikasi=True, jumlah_nilai_spd=jumlah_nilai_spd_pd(
        nilai_spd, indikator_spd_pd, hanya_terverifikasi=True))
    return klaim, verifikasi


def proyeksi_iid(pasangan: Sequence[tuple[Any, HasilNilai]], *, terverifikasi: bool, skor_spd: Decimal,
                 pembagi_minimal: int = iga.PEMBAGI_MINIMAL, min_urusan: int = iga.MIN_URUSAN_YANDAS,
                 tahun: int | None = None) -> dict[str, Any]:
    """IID kabupaten dari seluruh inovasi yang terlihat.

    Sama dengan IIPD: hanya inovasi tahap Penerapan yang dinilai, dan dengan ``terverifikasi`` hanya
    inovasi berstatus terverifikasi yang lolos kelayakan (300 kata + mandatori) dengan skor dari baris
    yang diterima. Tambahan khusus IID: inovasi di luar jendela umur (``HasilNilai.masalah_umur``) tidak
    dihitung sama sekali, baik klaim maupun terverifikasi, dan urusan wajib pelayanan dasar yang dicakup
    inovasi-inovasi yang dihitung menentukan apakah indikator Jumlah Inovasi (76 poin) diberikan.

    ``pembagi_minimal`` dan ``min_urusan`` = parameter tahun penilaian yang tersimpan pada periode;
    ``tahun`` hanya dipakai untuk mencantumkan jendela umur pada hasil."""
    if terverifikasi:
        calon = [(i, h) for i, h in pasangan if h.layak and i.status == k.TERVERIFIKASI]
    else:
        calon = list(pasangan)
    penerapan = [(i, h) for i, h in calon if i.tahapan == k.PENERAPAN]
    dipakai = [(i, h) for i, h in penerapan if not h.masalah_umur]
    skor = [h.skor_terverifikasi if terverifikasi else h.skor_klaim for _, h in dipakai]
    terisi = urusan_yandas_terisi([i for i, _ in dipakai])
    hasil = iga.hitung_indeks(skor_spd, skor, len(terisi), pembagi_minimal=pembagi_minimal,
                              min_urusan=min_urusan)
    hasil["yandas_terisi"] = terisi
    hasil["yandas_kosong"] = [u for u in iga.URUSAN_YANDAS if u not in terisi]
    hasil["bukan_penerapan"] = len(calon) - len(penerapan)
    hasil["di_luar_jendela"] = len(penerapan) - len(dipakai)
    hasil["jendela_umur"] = rentang_jendela(tahun) if tahun is not None else None
    return hasil


def rata_satu_desimal(total: Decimal, jumlah: int) -> Decimal:
    return round(total / (jumlah or 1), 1)
