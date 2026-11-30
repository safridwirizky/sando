"""Katalog indikator dan mesin skor terhadap angka yang disebut sendiri oleh Pedoman Umum IGA 2026.

Murni (tanpa basis data): ``pytest tests/test_skor.py``.
"""
from decimal import Decimal

import pytest

from app import iga

MAKS_SPD = sum(iga.skor_baris(b[4], 3) for b in iga.SPD)
MAKS_SID = sum(iga.skor_baris(b[4], 3) for b in iga.SID)


def test_struktur_katalog():
    nomor_spd = sorted({b[0] for b in iga.SPD})
    assert len(nomor_spd) == 15, nomor_spd
    assert len(iga.SPD) == 20
    assert len(iga.SID) == 20
    assert [b[0] for b in iga.SID] == list(range(16, 36))
    assert len({b[2] for b in iga.SPD}) == 3
    assert len({b[2] for b in iga.SID}) == 5
    assert all(len(b[6]) == 3 for b in iga.SPD + iga.SID)


def test_skor_maksimum_angka_resmi():
    assert MAKS_SPD == iga.MAKS_SPD
    assert MAKS_SID == iga.MAKS_SID_INDIKATOR
    assert iga.skor_jumlah_inovasi(200, 6) == iga.MAKS_JUMLAH_INOVASI
    assert MAKS_SPD + MAKS_SID + iga.MAKS_JUMLAH_INOVASI == iga.MAKS_TOTAL
    assert (MAKS_SPD, MAKS_SID, iga.MAKS_JUMLAH_INOVASI, iga.MAKS_TOTAL) == (63, 111, 76, 250)


def test_proporsi_aspek():
    assert round(MAKS_SPD / iga.MAKS_TOTAL * 100, 2) == Decimal("25.20")
    assert round(MAKS_SID / iga.MAKS_TOTAL * 100, 2) == Decimal("44.40")
    assert round(iga.MAKS_JUMLAH_INOVASI / iga.MAKS_TOTAL * 100, 2) == Decimal("30.40")


def test_indikator_wajib():
    wajib_spd = [f"{b[0]}{b[1]}" for b in iga.SPD if b[5]]
    wajib_sid = [b[3] for b in iga.SID if b[5]]
    assert len({f.rstrip("ab") for f in wajib_spd}) == 10
    assert len(wajib_sid) == 5
    assert set(wajib_sid) == {
        "Regulasi Inovasi Daerah", "Ketersediaan dan peran SDM terhadap inovasi daerah",
        "Kecepatan penciptaan inovasi", "Kemanfaatan inovasi", "Video inovasi daerah"}


def test_nilai_sempurna():
    sempurna = iga.hitung_indeks(MAKS_SPD, [MAKS_SID] * 200, 6)
    assert sempurna["indeks"] == Decimal("100.00")
    assert sempurna["kategori"] == "Sangat Inovatif"


def test_aturan_enam_dari_enam_urusan_yandas():
    cukup = iga.hitung_indeks(40, [70] * 20, 6)
    kurang = iga.hitung_indeks(40, [70] * 20, 5)
    assert cukup["skor_jumlah_inovasi"] > 0
    assert kurang["skor_jumlah_inovasi"] == 0
    selisih = cukup["indeks"] - kurang["indeks"]
    assert selisih > 3, f"selisih {selisih}"


def test_pembagi_maks_14_n():
    delapan = iga.hitung_indeks(40, [80] * 8, 6)
    empat_belas = iga.hitung_indeks(40, [80] * 14, 6)
    assert delapan["pembagi"] == 14
    assert iga.hitung_indeks(40, [80] * 15, 6)["pembagi"] == 15
    assert delapan["kursi_kosong"] == 6
    assert empat_belas["indeks"] > delapan["indeks"]


def test_nilai_tambah_satu_inovasi():
    naik_ke_9 = iga.potensi_tambahan(40, [80] * 8, 6, 80)
    naik_ke_21 = iga.potensi_tambahan(40, [80] * 20, 6, 80)
    assert naik_ke_9 > 0
    assert naik_ke_9 > naik_ke_21, f"{naik_ke_9} vs {naik_ke_21}"


def test_perangkat_daerah_skor_maksimum():
    maks_jml_pd = iga.skor_jumlah_inovasi_pd(200)
    assert maks_jml_pd == iga.MAKS_JUMLAH_INOVASI_PD
    assert iga.BATAS_INOVASI_PD == 5
    assert iga.BOBOT_JUMLAH_INOVASI_PD == Decimal("8")
    assert MAKS_SID + maks_jml_pd == iga.MAKS_TOTAL_PD
    assert iga.MAKS_TOTAL_PD == 151


def test_perangkat_daerah_tanpa_spd_dan_tanpa_syarat_yandas():
    sempurna_pd = iga.hitung_indeks_pd([MAKS_SID] * 5)
    assert sempurna_pd["indeks"] == Decimal("100.00")
    assert sempurna_pd["skor_spd"] is None
    assert sempurna_pd["mode"] == "perangkat_daerah"
    assert iga.hitung_indeks_pd([70])["skor_jumlah_inovasi"] > 0


def test_perangkat_daerah_pembagi_maks_3_n():
    dua_pd = iga.hitung_indeks_pd([80, 80])
    tiga_pd = iga.hitung_indeks_pd([80, 80, 80])
    assert dua_pd["pembagi"] == 3
    assert iga.hitung_indeks_pd([80, 80, 80, 80])["pembagi"] == 4
    assert dua_pd["kursi_kosong"] == 1
    assert tiga_pd["indeks"] > dua_pd["indeks"]


def test_perangkat_daerah_skor_jumlah_inovasi_berhenti_di_5():
    assert iga.hitung_indeks_pd([50] * 5)["skor_jumlah_inovasi"] == Decimal("40")
    assert iga.hitung_indeks_pd([50] * 6)["skor_jumlah_inovasi"] == Decimal("40")


@pytest.mark.parametrize("skor, kategori", [
    ("65.01", "Sangat Inovatif"), ("65.00", "Inovatif"), ("40.00", "Kurang Inovatif"),
    ("0", "Tidak Dapat Dinilai"),
])
def test_ambang_kategori(skor, kategori):
    assert iga.kategori(skor) == kategori


@pytest.mark.parametrize("skor, klasifikasi", [
    (0, "danger"), (65, "danger"), ("65.5", "warning"), (66, "warning"), (84, "warning"),
    ("84.5", "hijau"), (85, "hijau"), (111, "hijau"),
])
def test_klasifikasi_kematangan_per_inovasi(skor, klasifikasi):
    assert iga.klasifikasi_kematangan(skor) == klasifikasi
