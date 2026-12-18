"""Katalog indikator dan mesin skor terhadap angka yang disebut sendiri oleh dua juknis:

* IID Kabupaten -- juknis IID Kemendagri 2026 (Surat BSKDN 400.10.11/1887/BSKDN): 15 indikator SPD pemda,
  20 indikator SIPD/SID, Jumlah Inovasi MIN(n, 200) x 0,38, pembagi MAKS(12, n) pada 2026;
* IIPD -- juknis IIPD Rote Ndao 2026, diadaptasi dari IID: 6 indikator SPD per Perangkat Daerah,
  20 indikator SIPD yang sama, Jumlah Inovasi 7,6 per inovasi (maksimum 10), pembagi MAKS(2, n).

Murni (tanpa basis data): ``pytest tests/test_skor.py``.
"""
from datetime import date
from decimal import Decimal

import pytest

from app import iga
from app import konstanta as k

D = Decimal

MAKS_SPD = sum(iga.skor_baris(b[4], 3) for b in iga.SPD)
MAKS_SID = sum(iga.skor_baris(b[4], 3) for b in iga.SID)


# ====================================================================== katalog

def test_struktur_katalog_spd_pemda():
    """15 indikator Satuan Pemerintah Daerah (20 baris dengan sub a/b), nilai 0-3, seperti Pedoman IID."""
    assert sorted({b[0] for b in iga.SPD}) == list(range(1, 16))
    assert len(iga.SPD) == 20
    assert len({b[2] for b in iga.SPD}) == 3
    assert all(len(b[6]) == 3 and all(p.strip() for p in b[6]) for b in iga.SPD)


def test_struktur_katalog_spd_perangkat_daerah():
    assert [b[0] for b in iga.SPD_PD] == [1, 2, 3, 4, 5, 6]
    assert all(b[1] == "" for b in iga.SPD_PD)
    assert {b[2] for b in iga.SPD_PD} == {iga.VARIABEL_SPD_PD}
    assert all(D(b[4]) == 1 and not b[5] for b in iga.SPD_PD)            # bobot 1; tidak ada yang mandatori
    for b in iga.SPD_PD:
        uraian, data_dukung = b[6], b[7]
        assert len(uraian) == 5 and all(u.strip() for u in uraian), b[3]    # uraian skor 0, 1, 2, 3, 4
        assert len(set(uraian)) == 5, b[3]
        assert data_dukung.strip(), b[3]


def test_struktur_katalog_sipd():
    assert [b[0] for b in iga.SID] == list(range(1, 21))
    assert [int(b[4]) for b in iga.SID] == [3, 2, 2, 2, 1, 2, 1, 1, 1, 1, 1, 1, 2, 1, 2, 3, 2, 3, 2, 4]
    assert len({b[2] for b in iga.SID}) == 5
    assert all(len(b[6]) == 3 and all(p.strip() for p in b[6]) for b in iga.SID)
    assert all(b[7].strip() for b in iga.SID)                                # panduan bukti dukung terisi


def test_nomor_sipd_mengikuti_pedoman_iga_dengan_selisih_15():
    """SIPD 1-20 sama dengan SID 16-35 pada Pedoman IGA (urutan, bobot, dan parameter yang sama)."""
    assert iga.SELISIH_NOMOR_SID == 15
    assert iga.SID[17][0] + iga.SELISIH_NOMOR_SID == 33          # Kemanfaatan inovasi: nomor 33 Pedoman IGA
    assert iga.SID[17][3] == "Kemanfaatan inovasi" and iga.SID[17][0] == k.NOMOR_KEMANFAATAN
    assert iga.SID[19][3] == "Video inovasi daerah" and iga.SID[19][0] + iga.SELISIH_NOMOR_SID == 35


def test_redaksi_sipd_10_dan_15_mengikuti_juknis_iid():
    """Penomoran SIPD boleh 1-20, tetapi teks indikator 10 dan 15 mengikuti redaksi juknis IID Kemendagri."""
    sosialisasi = iga.SID[9]
    assert sosialisasi[0] == 10 and sosialisasi[3] == "Sosialisasi Inovasi Daerah"
    assert sosialisasi[6] == (
        "Foto kegiatan yang berlatar belakang spanduk kegiatan inovasi",
        "Konten melalui media sosial atau pemberitaan yang dikeluarkan oleh pemda",
        "Media berita (bukan milik pemerintah daerah)")
    terintegrasi = iga.SID[14]
    assert terintegrasi[0] == 15 and terintegrasi[3] == "Layanan Terintegrasi" and int(terintegrasi[4]) == 2
    assert all(p.startswith("Digital: ") and " Nondigital: " in p for p in terintegrasi[6])
    assert all(len(p) <= 250 for b in iga.SID for p in b[6])             # lebar kolom indikator.parameter_*


def test_angka_resmi_iid():
    assert MAKS_SPD == iga.MAKS_SPD == 63
    assert MAKS_SID == iga.MAKS_SID_INDIKATOR == 111
    assert iga.skor_jumlah_inovasi(200, 6, min_urusan=6) == iga.MAKS_JUMLAH_INOVASI == 76
    assert MAKS_SPD + MAKS_SID + iga.MAKS_JUMLAH_INOVASI == iga.MAKS_TOTAL == 250
    assert (iga.BOBOT_JUMLAH_INOVASI, iga.BATAS_INOVASI) == (D("0.38"), 200)


def test_proporsi_aspek_iid():
    assert round(MAKS_SPD / iga.MAKS_TOTAL * 100, 2) == Decimal("25.20")
    assert round(MAKS_SID / iga.MAKS_TOTAL * 100, 2) == Decimal("44.40")
    assert round(iga.MAKS_JUMLAH_INOVASI / iga.MAKS_TOTAL * 100, 2) == Decimal("30.40")


def test_angka_resmi_iipd():
    assert iga.MAKS_NILAI_SPD_PD == 24 == iga.JUMLAH_INDIKATOR_SPD_PD * iga.MAKS_PILIHAN_SPD_PD
    assert (iga.BOBOT_JUMLAH_INOVASI_PD, iga.BATAS_INOVASI_PD, iga.MAKS_JUMLAH_INOVASI_PD) == (D("7.6"), 10, 76)
    assert iga.PEMBAGI_MINIMAL_PD == 2
    assert iga.MAKS_SIPD == 187 == iga.MAKS_SID_INDIKATOR + iga.MAKS_JUMLAH_INOVASI_PD
    assert (iga.BOBOT_SPD, iga.BOBOT_SIPD) == (D("0.252"), D("0.748"))
    assert iga.BOBOT_SPD + iga.BOBOT_SIPD == 1


def test_indikator_wajib():
    """IID: 10 nomor SPD pemda dan 5 SIPD wajib. IIPD: 5 SIPD yang sama tetap mandatori, SPD tidak ada."""
    wajib_spd = {b[0] for b in iga.SPD if b[5]}
    assert len(wajib_spd) == 10
    assert [b[0] for b in iga.SID if b[5]] == [1, 2, 17, 18, 20]
    assert {b[3] for b in iga.SID if b[5]} == {
        "Regulasi Inovasi Daerah", "Ketersediaan dan peran SDM terhadap inovasi",
        "Kecepatan penciptaan inovasi", "Kemanfaatan inovasi", "Video inovasi daerah"}
    assert not any(b[5] for b in iga.SPD_PD)


def test_ekstensi_bukti():
    assert iga.EKSTENSI_SPD == ["pdf"]
    assert iga.EKSTENSI_SPD_PD == ["pdf", "jpg", "jpeg", "png"]
    assert iga.INDIKATOR_SID_VIDEO == [20] and "mp4" in iga.ekstensi_sid_diizinkan(20)
    assert iga.ekstensi_sid_diizinkan(20) == iga.EKSTENSI_SID_VIDEO
    assert iga.ekstensi_sid_diizinkan(4) == iga.EKSTENSI_SID_GAMBAR
    assert iga.ekstensi_sid_diizinkan(1) == iga.EKSTENSI_SID_DEFAULT == ["pdf"]


def test_pilihan_maksimum_tiap_aspek():
    assert iga.maks_pilihan(k.SPD) == 3                  # Satuan Pemerintah Daerah (IID)
    assert iga.maks_pilihan(k.SPD_PD) == 4               # Satuan Perangkat Daerah (IIPD)
    assert iga.maks_pilihan(k.SID) == 3


def test_skor_baris_menurut_aspek():
    assert iga.skor_baris(1, 4, iga.MAKS_PILIHAN_SPD_PD) == 4
    assert iga.skor_baris(1, 9, iga.MAKS_PILIHAN_SPD_PD) == 4          # lewat batas: dijepit
    assert iga.skor_baris(3, 3) == 9
    assert iga.skor_baris(3, 5) == 9                                  # SIPD dan SPD pemda dijepit pada 3
    assert iga.skor_baris(4, 0) == 0 and iga.skor_baris(4, None) == 0 and iga.skor_baris(2, -1) == 0


# ====================================================================== pembulatan

@pytest.mark.parametrize("nilai, hasil", [
    ("0.125", "0.13"), ("2.675", "2.68"), ("0.124", "0.12"), ("53.715", "53.72"), (D("1.005"), "1.01"),
    (0, "0.00"), (7.6, "7.60"),
])
def test_pembulatan_setengah_ke_atas(nilai, hasil):
    assert iga.bulatkan(nilai) == D(hasil)


# ====================================================================== IID kabupaten

def test_iid_nilai_sempurna():
    sempurna = iga.hitung_indeks(MAKS_SPD, [MAKS_SID] * 200, 6)
    assert sempurna["indeks"] == D("100.00")
    assert sempurna["kategori"] == "Sangat Inovatif"
    assert sempurna["skor_total"] == iga.MAKS_TOTAL == sempurna["skor_total_maks"]


def test_iid_aturan_urusan_wajib_pelayanan_dasar():
    """Skor Jumlah Inovasi (76 poin) hanya diberikan bila urusan wajib pelayanan dasar yang dicakup inovasi
    mencapai batas minimal tahunnya."""
    cukup = iga.hitung_indeks(40, [70] * 20, 6)
    kurang = iga.hitung_indeks(40, [70] * 20, 5)
    assert cukup["skor_jumlah_inovasi"] > 0 and cukup["yandas_kurang"] == 0
    assert kurang["skor_jumlah_inovasi"] == 0 and kurang["yandas_kurang"] == 1
    assert cukup["indeks"] - kurang["indeks"] > 3


def test_iid_pembagi_maks_pembagi_minimal_n():
    delapan = iga.hitung_indeks(40, [80] * 8, 6)
    empat_belas = iga.hitung_indeks(40, [80] * 14, 6)
    assert delapan["pembagi"] == delapan["pembagi_minimal"] == 14
    assert iga.hitung_indeks(40, [80] * 15, 6)["pembagi"] == 15
    assert delapan["kursi_kosong"] == 6
    assert empat_belas["indeks"] > delapan["indeks"]


def test_iid_2026_pembagi_12_dan_minimal_5_urusan():
    """Parameter tahun 2026 menurut tabel prognosis juknis IID: pembagi MAKS(12, n), minimal 5 urusan wajib."""
    pembagi, urusan = iga.parameter_iid(2026)
    assert (pembagi, urusan) == (12, 5)
    h = iga.hitung_indeks(40, [80] * 8, 5, pembagi_minimal=pembagi, min_urusan=urusan)
    # rata = 640 / 12 = 53,33; Jumlah Inovasi = 8 x 0,38 = 3,04; (40 + 53,33 + 3,04) / 250 = 38,55
    assert h["pembagi"] == 12 and h["kursi_kosong"] == 4 and h["yandas_minimal"] == 5
    assert h["rata_kematangan"] == D("53.33") and h["skor_jumlah_inovasi"] == D("3.04")
    assert h["indeks"] == D("38.55") and h["kategori"] == "Kurang Inovatif"
    assert iga.hitung_indeks(40, [80] * 8, 4, pembagi_minimal=12, min_urusan=5)["skor_jumlah_inovasi"] == 0


def test_iid_jumlah_inovasi_bobot_038_batas_200():
    assert iga.skor_jumlah_inovasi(0, 6) == 0 and iga.skor_jumlah_inovasi(-4, 6) == 0
    assert iga.skor_jumlah_inovasi(100, 6) == D("38")
    assert iga.skor_jumlah_inovasi(250, 6) == D("76")
    assert iga.skor_jumlah_inovasi(100, 5) == 0                              # default minimal 6 urusan
    assert iga.skor_jumlah_inovasi(100, 5, min_urusan=5) == D("38")


@pytest.mark.parametrize("tahun, pembagi, urusan", [
    (2020, 10, 3), (2025, 10, 3), (2026, 12, 5), (2027, 14, 6), (2028, 16, 6), (2029, 18, 6), (2035, 18, 6),
])
def test_parameter_iid_menurut_tahun(tahun, pembagi, urusan):
    assert iga.parameter_iid(tahun) == (pembagi, urusan)


def test_parameter_bawaan_sama_dengan_tahun_2027():
    assert (iga.PEMBAGI_MINIMAL, iga.MIN_URUSAN_YANDAS) == iga.parameter_iid(2027) == (14, 6)


@pytest.mark.parametrize("tahun, awal, akhir", [
    (2026, date(2024, 1, 1), date(2025, 12, 31)),
    (2027, date(2025, 1, 1), date(2026, 12, 31)),
])
def test_jendela_penerapan_iid_dua_tahun_terakhir(tahun, awal, akhir):
    assert iga.jendela_penerapan(tahun) == (awal, akhir)


def test_iid_nilai_tambah_satu_inovasi():
    naik_ke_9 = iga.potensi_tambahan(40, [80] * 8, 6, 80)
    naik_ke_21 = iga.potensi_tambahan(40, [80] * 20, 6, 80)
    assert naik_ke_9 > 0
    assert naik_ke_9 > naik_ke_21, f"{naik_ke_9} vs {naik_ke_21}"


@pytest.mark.parametrize("skor, kategori", [
    ("65.01", "Sangat Inovatif"), ("65.005", "Sangat Inovatif"), ("65.004", "Inovatif"), ("65.00", "Inovatif"),
    ("40.01", "Inovatif"), ("40.00", "Kurang Inovatif"), ("0.01", "Kurang Inovatif"),
    ("0.004", "Tidak Dapat Dinilai"), ("0", "Tidak Dapat Dinilai"),
])
def test_ambang_kategori_iid(skor, kategori):
    assert iga.kategori(skor) == kategori


# ====================================================================== komponen IIPD

@pytest.mark.parametrize("jumlah, skor", [
    (0, "0"), (24, "100"), (12, "50"), (6, "25"), (18, "75"), (-3, "0"), (30, "100"),
])
def test_skor_spd_jumlah_dibagi_24_kali_100(jumlah, skor):
    assert iga.skor_spd_pd(jumlah) == D(skor)


def test_skor_spd_satu_poin():
    assert iga.bulatkan(iga.skor_spd_pd(1)) == D("4.17")


@pytest.mark.parametrize("n, skor", [(-2, "0"), (0, "0"), (1, "7.6"), (5, "38"), (10, "76"), (11, "76"), (200, "76")])
def test_skor_jumlah_inovasi_7_koma_6_per_inovasi_maksimum_10(n, skor):
    assert iga.skor_jumlah_inovasi_pd(n) == D(skor)


# ====================================================================== IIPD

def test_iipd_sempurna():
    hasil = iga.hitung_iipd(24, [111] * 10)
    assert hasil["indeks"] == D("100.00") and hasil["kategori"] == "Sangat Inovatif"
    assert hasil["skor_spd"] == 100 and hasil["skor_sipd"] == 100
    assert hasil["skor_sipd_mentah"] == 187 == hasil["skor_sipd_maks"]
    assert (hasil["bobot_spd"], hasil["bobot_sipd"]) == (D("25.2"), D("74.8"))
    assert hasil["kontribusi_spd"] == D("25.20") and hasil["kontribusi_sipd"] == D("74.80")


def test_iipd_kosong_belum_berkembang():
    hasil = iga.hitung_iipd(0, [])
    assert hasil["indeks"] == D("0.00") and hasil["kategori"] == "Belum Berkembang"
    assert hasil["jumlah_inovasi"] == 0 and hasil["sisa_batas_inovasi"] == 10
    assert hasil["rata_skor_sipd"] == 0 and hasil["skor_jumlah_inovasi"] == 0
    assert hasil["pembagi"] == 2 and hasil["kursi_kosong"] == 2


def test_iipd_hitungan_tangan():
    """SPD 12/24 = 50; tiga inovasi berskor 100, 80, 60 -> jumlah 240 / MAKS(2, 3) = 80, Jumlah Inovasi
    3 x 7,6 = 22,8, SIPD mentah 102,8 dari 187 = 54,97; IIPD = 50 x 25,2% + 54,97 x 74,8% = 12,60 + 41,12 = 53,72."""
    h = iga.hitung_iipd(12, [100, 80, 60])
    assert h["jumlah_inovasi"] == h["jumlah_inovasi_dihitung"] == 3 and h["sisa_batas_inovasi"] == 7
    assert h["pembagi"] == 3 and h["kursi_kosong"] == 0
    assert h["nilai_spd"] == 12 and h["nilai_spd_maks"] == 24 and h["skor_spd"] == D("50.00")
    assert h["rata_skor_sipd"] == D("80.00") and h["skor_jumlah_inovasi"] == D("22.80")
    assert h["skor_sipd_mentah"] == D("102.80") and h["skor_sipd"] == D("54.97")
    assert h["kontribusi_spd"] == D("12.60") and h["kontribusi_sipd"] == D("41.12")
    assert h["indeks"] == D("53.72") and h["kategori"] == "Cukup Inovatif"


def test_iipd_pembagi_minimal_2_inovasi_tahap_penerapan():
    """Pembagi MAKS(2, n): satu inovasi berskor penuh dibagi 2 (bukan MAKS(12, n) seperti IID 2026), jadi
    inovasi tunggal tidak otomatis mendongkrak rata-rata skor indikator."""
    h = iga.hitung_iipd(24, [111])
    assert h["pembagi"] == h["pembagi_minimal"] == 2 and h["kursi_kosong"] == 1
    assert h["rata_skor_sipd"] == D("55.50") and h["skor_jumlah_inovasi"] == D("7.60")
    assert h["skor_sipd_mentah"] == D("63.10") and h["skor_sipd"] == D("33.74")
    assert h["indeks"] == D("50.44") and h["kategori"] == "Cukup Inovatif"


def test_iipd_dua_inovasi_tidak_ada_kursi_kosong_dan_pembagi_n_sesudahnya():
    assert iga.hitung_iipd(0, [100, 100])["pembagi"] == 2
    assert iga.hitung_iipd(0, [100, 100])["rata_skor_sipd"] == D("100.00")
    assert iga.hitung_iipd(0, [100] * 4)["pembagi"] == 4
    assert iga.hitung_iipd(0, [100] * 4)["rata_skor_sipd"] == D("100.00")      # dibagi n bila n >= 2


def test_iipd_hanya_spd_dan_hanya_inovasi():
    hanya_spd = iga.hitung_iipd(24, [])
    assert hanya_spd["indeks"] == D("25.20") and hanya_spd["kategori"] == "Kurang Inovatif"
    hanya_inovasi = iga.hitung_iipd(0, [111] * 10)
    assert hanya_inovasi["indeks"] == D("74.80") and hanya_inovasi["kategori"] == "Inovatif"


def test_iipd_batas_10_inovasi_pada_jumlah_inovasi():
    sepuluh = iga.hitung_iipd(24, [111] * 10)
    dua_belas = iga.hitung_iipd(24, [111] * 12)
    assert dua_belas["jumlah_inovasi"] == 12 and dua_belas["jumlah_inovasi_dihitung"] == 10
    assert dua_belas["sisa_batas_inovasi"] == 0 and dua_belas["skor_jumlah_inovasi"] == 76
    assert dua_belas["indeks"] == sepuluh["indeks"] == D("100.00")


def test_iipd_inovasi_lemah_menurunkan_rata_rata():
    """Konsekuensi rata-rata: sesudah 10 inovasi, inovasi tambahan berskor rendah tidak menambah skor
    Jumlah Inovasi tetapi menurunkan rata-rata skor indikatornya."""
    sepuluh = iga.hitung_iipd(24, [111] * 10)["indeks"]
    sebelas = iga.hitung_iipd(24, [111] * 10 + [0])["indeks"]
    assert sebelas < sepuluh


def test_iipd_nilai_spd_dijepit_pada_0_sampai_24():
    assert iga.hitung_iipd(99, [])["nilai_spd"] == 24 and iga.hitung_iipd(99, [])["skor_spd"] == 100
    assert iga.hitung_iipd(-5, [])["nilai_spd"] == 0


def test_iipd_urutan_inovasi_tidak_berpengaruh_dan_bisa_float_atau_desimal():
    a = iga.hitung_iipd(7, [50, 80.5, D("20.25")])
    b = iga.hitung_iipd(D(7), [D("20.25"), 50, 80.5])
    assert a == b


@pytest.mark.parametrize("nilai, kategori", [
    ("0", "Belum Berkembang"), ("20", "Belum Berkembang"), ("20.004", "Belum Berkembang"),
    ("20.005", "Kurang Inovatif"), ("20.01", "Kurang Inovatif"), ("40", "Kurang Inovatif"),
    ("40.01", "Cukup Inovatif"), ("60", "Cukup Inovatif"), ("60.01", "Inovatif"), ("80", "Inovatif"),
    ("80.01", "Sangat Inovatif"), ("100", "Sangat Inovatif"),
])
def test_ambang_kategori_iipd(nilai, kategori):
    assert iga.kategori_iipd(nilai) == kategori


def test_lima_kategori_iipd_berurutan():
    assert iga.DAFTAR_KATEGORI_IIPD == ["Belum Berkembang", "Kurang Inovatif", "Cukup Inovatif", "Inovatif",
                                        "Sangat Inovatif"]
    assert [batas for batas, _ in iga.KATEGORI_IIPD] == [20, 40, 60, 80, 100]


def test_kategori_iid_berbeda_dari_iipd():
    """Dua tangga kategori berbeda: IID tiga tingkat (+ Tidak Dapat Dinilai), IIPD lima tingkat."""
    assert iga.DAFTAR_KATEGORI_IID == ["Sangat Inovatif", "Inovatif", "Kurang Inovatif", "Tidak Dapat Dinilai"]
    assert iga.kategori("50") == "Inovatif" and iga.kategori_iipd("50") == "Cukup Inovatif"


@pytest.mark.parametrize("skor, klasifikasi", [
    (0, "danger"), (65, "danger"), ("65.5", "warning"), (66, "warning"), (84, "warning"),
    ("84.5", "hijau"), (85, "hijau"), (111, "hijau"),
])
def test_klasifikasi_kematangan_per_inovasi(skor, klasifikasi):
    assert iga.klasifikasi_kematangan(skor) == klasifikasi
