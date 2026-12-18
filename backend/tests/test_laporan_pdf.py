"""Pembacaan dan pencocokan "Laporan Inovasi Daerah" PDF (app/laporan_pdf.py) -- bagian murni.

Tanpa basis data dan tanpa berkas PDF: tabel PDF diwakili objek palsu yang bentuknya sama dengan
yang dipakai pdfplumber (``pages``, ``find_tables()``, ``extract()``, ``rows[].cells``,
``hyperlinks``). Jalankan: ``pytest tests/test_laporan_pdf.py``.
"""
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app import iga
from app import konstanta as k
from app.data_awal import DAFTAR_OPD
from app.laporan_pdf import (
    HasilImpor, LEBAR, OpsiImpor, _angka, _kata_signifikan, _mirip, _mirip_kata, _norm, _peta,
    catatan_nilai, cetak_ringkasan, cocokkan_baris, cocokkan_opd, extract_baris_indikator,
    koordinat_wajar, kumpulkan_berkas, parse_anggaran, parse_header, parse_koordinat,
    parse_no_registrasi, parse_tanggal, peta_bentuk, rakit_data_inovasi, tentukan_pilihan,
    PETA_JENIS, PETA_TAHAPAN,
)

BACKEND = Path(__file__).resolve().parent.parent


# ============================================================ pembantu

@pytest.fixture(scope="module")
def opd_aktif():
    return [NS(id=i + 1, kode=kode, nama=nama, singkatan=kode) for i, (kode, nama) in enumerate(DAFTAR_OPD)]


@pytest.fixture(scope="module")
def indikator_sid():
    """20 indikator SIPD (nomor 1-20) bertipe objek biasa: yang dipakai pengurai hanya atributnya."""
    return [NS(id=100 + i, nomor=n, sub=s, nama=nama, parameter_1=p[0], parameter_2=p[1], parameter_3=p[2])
            for i, (n, s, _v, nama, _b, _w, p, _panduan) in enumerate(iga.SID)]


def ind(indikator_sid, nomor):
    return next(i for i in indikator_sid if i.nomor == nomor)


# ============================================================ teks

def test_norm():
    assert _norm("  Dinas  Kesehatan. ") == "dinas kesehatan"
    assert _norm("≥ 3 – 4") == ">= 3 - 4"
    assert _norm(None) == "" and _norm("") == ""


def test_mirip_dan_kata_penting():
    assert _mirip("Dinas Kesehatan", "dinas  kesehatan.") == 1.0
    assert _mirip("", "x") == 0.0 and _mirip("x", "") == 0.0
    assert _kata_signifikan("Dinas dan Rote Ndao untuk Pangan") == {"dinas", "pangan"}
    # ekor boilerplate fungsi penunjang tidak ikut dihitung
    assert "sesuai" not in _kata_signifikan("Keuangan, Fungsi Penunjang lainnya sesuai dengan ketentuan")
    assert _mirip_kata("pangan, pertanian", "Dinas Pertanian dan Ketahanan Pangan") == 1.0
    assert _mirip_kata("", "Dinas Pertanian") == 0.0


def test_angka_membuang_notasi_tahun_mundur():
    assert _angka("dalam 3 tahun (T-2, T-1, T-0) sebanyak 2,5 kali") == {"3", "2,5"}
    assert _angka(None) == set()


# ============================================================ tentukan_pilihan

def test_pilihan_dari_angka_unik(indikator_sid):
    """"2" hanya ada pada parameter 2; "3" ada di ketiganya sehingga tidak membedakan apa-apa."""
    assert tentukan_pilihan(ind(indikator_sid, 5), "2 kali dalam 3 tahun") == (2, 1.0)


def test_pilihan_dari_kemiripan_teks(indikator_sid):
    i1 = ind(indikator_sid, 1)
    assert tentukan_pilihan(i1, "Peraturan Daerah")[0] == 3
    assert tentukan_pilihan(i1, "Peraturan Kepala Daerah") == (2, 1.0)


@pytest.mark.parametrize("informasi", ["", "-", "  ", "12", "1.500", None])
def test_pilihan_kosong_untuk_isian_yang_tak_bermakna(indikator_sid, informasi):
    assert tentukan_pilihan(ind(indikator_sid, 1), informasi) == (0, 0.0)


def test_pilihan_nol_bila_tak_mirip_sama_sekali(indikator_sid):
    pilihan, skor = tentukan_pilihan(ind(indikator_sid, 1), "xyz qqq")
    assert pilihan == 0 and skor < 0.3


@pytest.mark.parametrize("basis", sorted(iga.PARAMETER_KEMANFAATAN))
@pytest.mark.parametrize("indeks", [0, 1, 2])
def test_pilihan_kemanfaatan_memakai_parameter_basisnya(indikator_sid, basis, indeks):
    """Indikator 18 (Kemanfaatan inovasi) punya enam kumpulan parameter menurut basis ukur; teks yang sama
    dengan parameter ke-``indeks`` basis itu harus kembali sebagai pilihan ke-``indeks``+1."""
    teks = iga.PARAMETER_KEMANFAATAN[basis][indeks]
    assert tentukan_pilihan(ind(indikator_sid, k.NOMOR_KEMANFAATAN), teks, basis)[0] == indeks + 1


# ============================================================ header

HEADER = """\
Laporan Inovasi Daerah  Nomor Registrasi: IND-2024.0017
1.1 Nama Inovasi Sistem Pelaporan Cerdas
1.2 Dibuat Oleh Budi Santoso (INSPEKTORAT_Budi)
1.3 Tahapan Inovasi Implementasi
1.4 Inisiator Inovasi Daerah OPD
1.5 Nama Inisiator Inspektorat
1.6 Jenis Inovasi Digital
1.7 Klasifikasi Inovasi Inovasi Perangkat Daerah
1.7 Bentuk Inovasi Daerah Inovasi Pelayanan Publik
1.8 Asta Cita Membangun dari desa dan dari bawah untuk pemerataan ekonomi dan pemberantasan kemiskinan
1.9 Urusan Inovasi Daerah Pengawasan
1.10 Rancang Bangun dan Pokok Perubahan Yang Dilakukan Aplikasi berbasis web
1.11 Tujuan Inovasi Daerah Mempercepat pelaporan
1.12 Manfaat Yang Diperoleh Laporan lebih cepat
1.13 Hasil Inovasi Waktu pelaporan turun 50%
1.14 Waktu Uji Coba Inovasi Daerah 01-02-2024
1.15 Waktu Implementasi 15/03/2024
1.16 Anggaran Rp 12.500.000,00
1.17 Profil Bisnis -
1.18 Dokumen HAKI -
1.19 Penghargaan -
1.20 Koordinat -10.7712, 123.0345
1.21 Kematangan Tinggi
2. INDIKATOR INOVASI DAERAH
"""


def test_parse_header_memisahkan_nilai_tiap_label():
    h = parse_header(HEADER)
    assert h["nama"] == "Sistem Pelaporan Cerdas"
    assert h["dibuat_oleh"] == "Budi Santoso (INSPEKTORAT_Budi)"
    assert h["klasifikasi"] == "Inovasi Perangkat Daerah" and h["bentuk"] == "Inovasi Pelayanan Publik"
    assert h["koordinat"] == "-10.7712, 123.0345" and h["kematangan"] == "Tinggi"
    assert h["_akhir"].startswith("DAERAH")
    assert parse_header("tidak ada label sama sekali") == {}


def test_parse_header_label_yang_hilang_tidak_menggeser_nilai_lain():
    h = parse_header("1.1 Nama Inovasi A\n1.3 Tahapan Inovasi Uji Coba\n")
    assert h == {"nama": "A", "tahapan": "Uji Coba"}


def test_nomor_registrasi():
    assert parse_no_registrasi(HEADER) == "IND-2024.0017"
    assert parse_no_registrasi("Nomor Registrasi:") == ""
    assert parse_no_registrasi("tidak ada") == ""


@pytest.mark.parametrize("teks,hasil", [
    ("31-12-2024", date(2024, 12, 31)), ("31/12/2024", date(2024, 12, 31)), ("2024-12-31", date(2024, 12, 31)),
    ("  01-02-2024 ", date(2024, 2, 1)), ("32-13-2024", None), ("-", None), ("", None), (None, None), ("kemarin", None),
])
def test_parse_tanggal(teks, hasil):
    assert parse_tanggal(teks) == hasil


@pytest.mark.parametrize("teks,hasil", [
    ("Rp 12.500.000", Decimal(12500000)), ("12500000", Decimal(12500000)), ("Rp. 5.000.000,-", Decimal(5000000)),
    # sen di belakang pemisah desimal bukan rupiah (dulu ikut menjadi digit: x100)
    ("Rp 12.500.000,00", Decimal(12500000)), ("Rp 12.500.000,5", Decimal(12500000)), ("12.500", Decimal(12500)),
    ("https://contoh.go.id/dpa.pdf", None), ("www.contoh.go.id/dpa", None), ("1" * 14, None), ("-", None),
    ("", None), (None, None), ("tidak ada", None),
])
def test_parse_anggaran(teks, hasil):
    assert parse_anggaran(teks) == hasil


def test_parse_anggaran_batas_tiga_belas_digit_muat_di_kolom():
    assert parse_anggaran("9" * 13) == Decimal("9" * 13)        # Numeric(15, 2): 13 digit di depan koma


@pytest.mark.parametrize("teks,hasil", [
    ("-10.7712, 123.0345", (Decimal("-10.7712"), Decimal("123.0345"))),
    ("-10.7;123", (Decimal("-10.7"), Decimal("123"))),
    ("", (None, None)), ("-", (None, None)), ("-10.7 123", (None, None)), ("abc, def", (None, None)),
    ("1,2,3", (None, None)),
])
def test_parse_koordinat(teks, hasil):
    assert parse_koordinat(teks) == hasil


@pytest.mark.parametrize("teks,wajar", [
    ("-10.7712, 123.0345", True), ("90, 180", True), ("-90, -180", True),
    ("90.1, 10", False), ("10, 180.1", False), ("-95, 10", False), ("1e400, 5", False),
    ("NaN, 5", False), ("5, Infinity", False), ("", False),
])
def test_koordinat_wajar(teks, wajar):
    assert koordinat_wajar(*parse_koordinat(teks)) is wajar


@pytest.mark.parametrize("teks,hasil", [
    ("Inovasi Tata Kelola Pemerintahan Daerah", "tata_kelola"), ("Inovasi Pelayanan Publik", "pelayanan_publik"),
    ("Inovasi Daerah Lainnya", "lainnya"), ("", "lainnya"), ("apa saja", "lainnya"),
])
def test_peta_bentuk(teks, hasil):
    assert peta_bentuk(teks) == hasil


def test_peta_nilai_kosong_memakai_default_bukan_butir_pertama():
    """"" adalah substring semua kunci: tanpa penjagaan, nilai kosong dipetakan ke butir pertama peta."""
    assert _peta("", PETA_TAHAPAN, "penerapan") == "penerapan"
    assert _peta("   ", PETA_JENIS, "non_digital") == "non_digital"
    assert _peta("Implementasi", PETA_TAHAPAN, "x") == "penerapan"
    assert _peta("Uji Coba", PETA_TAHAPAN, "x") == "uji_coba"
    assert _peta("Non Digital", PETA_JENIS) == "non_digital" and _peta("Digital", PETA_JENIS) == "digital"
    assert _peta("tak dikenal", PETA_JENIS, "bawaan") == "bawaan"


# ============================================================ rakit_data_inovasi

def rakit(h, **kw):
    return rakit_data_inovasi(h, **{"nama_berkas": "laporan.pdf", "no_registrasi": "", "catatan_opd": "uji",
                                    "status": "terverifikasi", **kw})


def test_rakit_data_inovasi_dari_header_lengkap():
    d = rakit(parse_header(HEADER), no_registrasi=parse_no_registrasi(HEADER),
              catatan_opd="kode OPD persis 'INSPEKTORAT'")
    assert d["nama"] == "Sistem Pelaporan Cerdas" and d["status"] == "terverifikasi"
    assert (d["tahapan"], d["inisiator"], d["jenis"], d["klasifikasi"], d["bentuk"]) == (
        "penerapan", "perangkat_daerah", "digital", "perangkat_daerah", "pelayanan_publik")
    assert d["asta_cita"] == "5" and d["urusan"] == "Pengawasan" and d["nama_inisiator"] == "Inspektorat"
    assert d["mulai_uji_coba"] == date(2024, 2, 1) and d["mulai_penerapan"] == date(2024, 3, 15)
    assert d["anggaran"] == Decimal(12500000)
    assert (d["lintang"], d["bujur"]) == (Decimal("-10.7712"), Decimal("123.0345"))
    assert d["pic_nama"] == "Budi Santoso (INSPEKTORAT_Budi)"
    assert d["rancang_bangun"] == "Aplikasi berbasis web" and d["hasil"] == "Waktu pelaporan turun 50%"
    cat = d["catatan_internal"]
    assert "laporan.pdf" in cat and "IND-2024.0017" in cat and "Tinggi" in cat and "kode OPD persis" in cat


def test_rakit_data_inovasi_dari_header_kosong_memakai_default():
    d = rakit({})
    assert (d["nama"], d["tahapan"], d["inisiator"], d["jenis"], d["klasifikasi"], d["bentuk"]) == (
        "", "penerapan", "perangkat_daerah", "non_digital", "perangkat_daerah", "lainnya")
    assert d["lintang"] is None and d["bujur"] is None and d["anggaran"] is None and d["asta_cita"] == ""
    assert d["mulai_uji_coba"] is None and d["mulai_penerapan"] is None
    assert "No. Registrasi" not in d["catatan_internal"]


def test_rakit_data_inovasi_memotong_teks_sesuai_lebar_kolom():
    d = rakit({"nama": "n" * 400, "nama_inisiator": "i" * 400, "urusan": "u" * 400, "dibuat_oleh": "p" * 400})
    assert len(d["nama"]) == LEBAR["nama"] == 250
    assert len(d["nama_inisiator"]) == LEBAR["nama_inisiator"] == 200
    assert len(d["urusan"]) == LEBAR["urusan"] == 255
    assert len(d["pic_nama"]) == LEBAR["pic_nama"] == 120


@pytest.mark.parametrize("koordinat", ["-95, 10", "10, 200", "NaN, 5", "1e400, 5", "tidak ada"])
def test_rakit_data_inovasi_membuang_koordinat_tak_wajar(koordinat):
    d = rakit({"koordinat": koordinat})
    assert d["lintang"] is None and d["bujur"] is None


def test_rakit_data_inovasi_hanya_berisi_kolom_inovasi():
    """Kunci hasilnya dipakai sebagai argumen ``Inovasi(**data)``: harus kolom yang memang ada."""
    kolom_inovasi = {
        "nama", "tahapan", "inisiator", "nama_inisiator", "klasifikasi", "jenis", "bentuk", "urusan", "lintang",
        "bujur", "asta_cita", "mulai_uji_coba", "mulai_penerapan", "rancang_bangun", "tujuan", "manfaat",
        "hasil", "anggaran", "pic_nama", "catatan_internal", "status"}
    assert set(rakit({})) == kolom_inovasi


# ============================================================ cocokkan_opd

def kode_opd(opd_aktif, *argumen, cadangan=None):
    opd, catatan = cocokkan_opd(opd_aktif, *argumen, cadangan)
    return (opd.kode if opd else None), catatan


def test_opd_dari_kode_persis(opd_aktif):
    assert kode_opd(opd_aktif, "INSPEKTORAT", "", "") == ("INSPEKTORAT", "kode OPD persis 'INSPEKTORAT'")
    assert kode_opd(opd_aktif, "dpmptsp", "", "")[0] == "DPMPTSP"


def test_opd_dari_nama_inisiator(opd_aktif):
    kode, catatan = kode_opd(opd_aktif, "Dinas Kesehatan", "", "")
    assert kode == "DINKES" and "keyakinan 100%" in catatan
    assert kode_opd(opd_aktif, "Bagian Hukum", "", "")[0] == "BAGHUKUM"


def test_opd_dari_urusan_bila_inisiatornya_orang(opd_aktif):
    kode, catatan = kode_opd(opd_aktif, "Yohanes Boro", "Pekerjaan Umum dan Penataan Ruang", "")
    assert kode == "DPUPR" and "cocok persis dengan urusan" in catatan


def test_opd_dari_urusan_berbasis_kata(opd_aktif):
    kode, catatan = kode_opd(opd_aktif, "Ani", "Komunikasi dan Informatika", "")
    assert kode == "DISKOMINFO" and "BUKAN dari nama inisiator" in catatan and "PERIKSA" not in catatan


def test_opd_dari_tag_akun_pembuat(opd_aktif):
    kode, catatan = kode_opd(opd_aktif, "Budi Santoso", "", "Budi (KESBANGPOL_Inge)")
    assert kode == "KESBANGPOL" and "tag akun pembuat" in catatan


def test_opd_dari_alias_tag_lama(opd_aktif):
    assert kode_opd(opd_aktif, "Ani", "", "Ani (Bapelitbang_Ani)")[0] == "BAPPERIDA"


def test_opd_urusan_dan_tag_bertentangan_dilaporkan(opd_aktif):
    """Urusan menang, tetapi dugaan konflik dengan tag akun ditulis supaya diperiksa manual."""
    kode, catatan = kode_opd(opd_aktif, "Ani", "Komunikasi dan Informatika", "Ani (INSPEKTORAT_Yessi)")
    assert kode == "DISKOMINFO"
    assert "PERIKSA" in catatan and "INSPEKTORAT" in catatan and "--opd" in catatan


def test_opd_tidak_ditemukan_memakai_cadangan(opd_aktif):
    cadangan = opd_aktif[3]
    opd, catatan = cocokkan_opd(opd_aktif, "zzzz", "qqqq", "", cadangan)
    assert opd is cadangan and "tidak cocok OPD manapun" in catatan
    assert cocokkan_opd(opd_aktif, "zzzz", "qqqq", "", None)[0] is None


def test_opd_daftar_kosong_tidak_menjatuhkan(opd_aktif):
    opd, catatan = cocokkan_opd([], "x", "y", "", None)
    assert opd is None and "tidak cocok" in catatan


@pytest.mark.parametrize("nama_inisiator", [".", "...", " . ", "-"])
def test_opd_nama_inisiator_tanda_baca_tidak_cocok_ke_singkatan_kosong(opd_aktif, nama_inisiator):
    """Setelah dinormalisasi "." menjadi "": tidak boleh dianggap persis sama dengan singkatan yang kosong."""
    daftar = [*opd_aktif, NS(id=999, kode="ZZZ", nama="Zzz", singkatan="")]
    assert cocokkan_opd(daftar, nama_inisiator, "", "", None)[0] is None


# ============================================================ tabel indikator

class BarisPalsu:
    def __init__(self, sel):
        self.cells = sel


class TabelPalsu:
    def __init__(self, isi, bbox_bukti):
        self._isi = isi
        self.rows = [BarisPalsu([None, None, None, b] if b else [None]) for b in bbox_bukti]

    def extract(self):
        return self._isi


class HalamanPalsu:
    def __init__(self, tabel, hyperlinks=()):
        self._tabel = tabel
        self.hyperlinks = None if hyperlinks is None else list(hyperlinks)   # pdfplumber bisa memberi None

    def find_tables(self):
        return self._tabel


class PdfPalsu:
    def __init__(self, *halaman):
        self.pages = list(halaman)


def tautan(uri, top, bottom, x0=305):
    return {"uri": uri, "top": top, "bottom": bottom, "x0": x0}


def bbox(baris):
    return (300, 100 * baris, 400, 100 * baris + 90)


def test_extract_baris_indikator_menyambung_baris_lanjutan_dan_mengumpulkan_tautan():
    tabel = TabelPalsu(
        [["No.", "Indikator SID", "Informasi", "Bukti Dukung"],
         ["16", "Regulasi Inovasi\nDaerah", "Peraturan Daerah", "Perda 5/2024"],
         ["", " lanjutan", "", "tambahan"],                                   # lanjutan lintas baris/halaman
         ["17", "Ketersediaan SDM", "1-10 SDM", "Tidak Tersedia"],
         ["Profil 1.1", "", "", ""],                                          # "tabel" satu kolom yang keliru
         [None, None, None, None]],                                           # baris kosong
        [bbox(0), bbox(1), bbox(2), bbox(3), bbox(4), bbox(5)])
    halaman = HalamanPalsu([tabel], [
        tautan("https://x/a.pdf", 105, 115),
        tautan("https://x/a.pdf", 150, 160),            # anotasi kedua untuk dokumen yang sama: dedup
        tautan("https://x/b.pdf", 205, 215),            # jatuh di baris lanjutan -> ikut baris sebelumnya
        tautan("https://x/lain.pdf", 105, 115, x0=50),  # bukan di kolom Bukti Dukung: diabaikan
    ])
    hasil = extract_baris_indikator(PdfPalsu(halaman))
    assert hasil == [
        {"nama": "Regulasi Inovasi Daerah lanjutan", "informasi": "Peraturan Daerah",
         "bukti": "Perda 5/2024 tambahan", "tautan": ["https://x/a.pdf", "https://x/b.pdf"]},
        {"nama": "Ketersediaan SDM", "informasi": "1-10 SDM", "bukti": "Tidak Tersedia", "tautan": []},
    ]


def test_extract_baris_indikator_menyambung_lintas_halaman():
    h1 = HalamanPalsu([TabelPalsu([["16", "Regulasi", "Perda", "Dok"]], [bbox(0)])])
    h2 = HalamanPalsu([TabelPalsu([["", "Inovasi Daerah", "", ""], ["17", "SDM", "11-30 SDM", "-"]],
                                  [bbox(0), bbox(1)])])
    hasil = extract_baris_indikator(PdfPalsu(h1, h2))
    assert [b["nama"] for b in hasil] == ["Regulasi Inovasi Daerah", "SDM"]


def test_extract_baris_indikator_baris_lanjutan_tanpa_induk_dibuang():
    h = HalamanPalsu([TabelPalsu([["", "sisa", "", ""]], [bbox(0)])])
    assert extract_baris_indikator(PdfPalsu(h)) == []


def test_extract_baris_indikator_tanpa_sel_bukti_atau_kolom_kurang():
    tabel = TabelPalsu([["16", "Regulasi", "Perda"]], [None])           # hanya 3 kolom, sel bukti tak ada
    hasil = extract_baris_indikator(PdfPalsu(HalamanPalsu([tabel], [tautan("https://x/a.pdf", 5, 6)])))
    assert hasil == [{"nama": "Regulasi", "informasi": "Perda", "bukti": "", "tautan": []}]


def test_extract_baris_indikator_halaman_tanpa_tautan_atau_tabel():
    assert extract_baris_indikator(PdfPalsu(HalamanPalsu([], None))) == []
    # tabel ada tetapi ``hyperlinks`` None: tetap terbaca, tanpa tautan
    tabel = TabelPalsu([["16", "Regulasi", "Perda", "Dok"]], [bbox(0)])
    assert extract_baris_indikator(PdfPalsu(HalamanPalsu([tabel], None))) == [
        {"nama": "Regulasi", "informasi": "Perda", "bukti": "Dok", "tautan": []}]
    assert extract_baris_indikator(PdfPalsu()) == []


# ============================================================ cocokkan_baris

def baris(nama, informasi="", bukti="", tautan=()):
    return {"nama": nama, "informasi": informasi, "bukti": bukti, "tautan": list(tautan)}


def test_cocokkan_baris_menurut_nama_indikator(indikator_sid):
    i1 = ind(indikator_sid, 1)
    hasil, tak_cocok = cocokkan_baris(
        [baris(i1.nama, "Peraturan Daerah", "Perda 5/2024", ["https://x/a.pdf"]),
         baris("Sesuatu yang sama sekali lain")], indikator_sid)
    assert list(hasil) == [i1.id]
    entri = hasil[i1.id]
    assert entri["indikator"] is i1 and entri["skor_nama"] == 1.0 and entri["basis"] == ""
    assert entri["informasi"] == "Peraturan Daerah" and entri["tautan"] == ["https://x/a.pdf"]
    assert len(tak_cocok) == 1 and tak_cocok[0][0]["nama"] == "Sesuatu yang sama sekali lain"
    assert tak_cocok[0][1] < 0.55 and tak_cocok[0][2]                      # skor, nama indikator terdekat


def test_cocokkan_baris_tahan_beda_huruf_besar_dan_titik(indikator_sid):
    i1 = ind(indikator_sid, 1)
    hasil, tak_cocok = cocokkan_baris([baris(i1.nama.upper() + ".")], indikator_sid)
    assert i1.id in hasil and not tak_cocok


def test_cocokkan_baris_kemanfaatan_mengambil_basis_yang_terisi(indikator_sid):
    i18 = ind(indikator_sid, k.NOMOR_KEMANFAATAN)
    hasil, tak_cocok = cocokkan_baris([
        baris("Daftar penerima manfaat inovasi", "-", "Tidak Tersedia"),
        baris("Laporan keuangan tahunan", "Cakupan 30%", "Laporan 2023", ["https://x/k.pdf"]),
        baris("Laporan belanja inovasi", "-", "-"),
    ], indikator_sid)
    assert not tak_cocok
    assert list(hasil) == [i18.id]
    assert hasil[i18.id]["basis"] == "d" and hasil[i18.id]["informasi"] == "Cakupan 30%"
    assert hasil[i18.id]["tautan"] == ["https://x/k.pdf"] and hasil[i18.id]["skor_nama"] == 1.0


def test_cocokkan_baris_kemanfaatan_tanpa_yang_terisi_memakai_yang_pertama(indikator_sid):
    i18 = ind(indikator_sid, k.NOMOR_KEMANFAATAN)
    hasil, _ = cocokkan_baris([baris("Laporan belanja inovasi", "-", "-"),
                               baris("Laporan keuangan tahunan", "-", "-")], indikator_sid)
    assert hasil[i18.id]["basis"] == "c"


def test_cocokkan_baris_tanpa_indikator_kemanfaatan_atau_tanpa_baris(indikator_sid):
    tanpa_kemanfaatan = [i for i in indikator_sid if i.nomor != k.NOMOR_KEMANFAATAN]
    hasil, tak_cocok = cocokkan_baris([baris("Daftar penerima manfaat", "x", "y")], tanpa_kemanfaatan)
    assert hasil == {} and tak_cocok == []
    assert cocokkan_baris([], indikator_sid) == ({}, [])


# ============================================================ catatan, ringkasan, berkas

def info(**kw):
    return {"skor_pilihan": 0.8, "informasi": "Peraturan Daerah", "bukti": "Perda 5/2024", "tautan": [], **kw}


def test_catatan_nilai_dengan_tautan():
    c = catatan_nilai(info(tautan=["https://x/a.pdf"]))
    assert c.startswith("[Impor otomatis, keyakinan pilihan 80%]") and "“Peraturan Daerah”" in c
    assert "tautan terlampir otomatis" in c and "tautan lain" not in c


def test_catatan_nilai_tautan_lebih_dari_satu():
    c = catatan_nilai(info(tautan=["https://x/a.pdf", "https://x/b.pdf", "https://x/c.pdf"]))
    assert "tautan lain" in c and "https://x/b.pdf, https://x/c.pdf" in c


def test_catatan_nilai_bukti_tanpa_tautan_perlu_diunggah():
    assert "PERLU diunggah ulang" in catatan_nilai(info())


@pytest.mark.parametrize("bukti", ["Tidak Tersedia", "tidak tersedia ", ""])
def test_catatan_nilai_tanpa_bukti_tidak_menyebut_bukti(bukti):
    c = catatan_nilai(info(bukti=bukti))
    assert "Bukti dukung" not in c and "PERLU" not in c


def test_kumpulkan_berkas(tmp_path):
    (tmp_path / "b.pdf").write_bytes(b"%PDF")
    (tmp_path / "a.pdf").write_bytes(b"%PDF")
    (tmp_path / "catatan.txt").write_text("x")
    (tmp_path / "Besar.PDF").write_bytes(b"%PDF")
    peringatan: list[str] = []
    hasil = kumpulkan_berkas(
        [str(tmp_path), str(tmp_path / "Besar.PDF"), str(tmp_path / "catatan.txt"), str(tmp_path / "tidak-ada.pdf")],
        peringatan.append)
    assert hasil == [tmp_path / "a.pdf", tmp_path / "b.pdf", tmp_path / "Besar.PDF"]   # folder terurut, lalu berkas
    assert len(peringatan) == 2 and "catatan.txt" in peringatan[0] and "tidak-ada.pdf" in peringatan[1]


def test_opsi_impor_bawaan():
    o = OpsiImpor()
    assert (o.status, o.perbarui, o.dry_run) == ("terverifikasi", False, False)


def teks_ringkasan(hasil, dry_run=False):
    keluar: list[str] = []
    cetak_ringkasan(hasil, dry_run, keluar.append)
    return "\n".join(keluar)


def contoh_hasil():
    return [
        HasilImpor(berkas="a.pdf", nama_inovasi="Inovasi A", status="dibuat",
                   keyakinan_rendah=[("16", "Regulasi", "teks sumber", 0.45)],
                   tak_cocok=[({"nama": "Baris aneh"}, 0.4, "Regulasi Inovasi Daerah")],
                   tertaut=2, perlu_bukti_manual=[("17", "SDM")]),
        HasilImpor(berkas="b.pdf", status="gagal", pesan="OPD tidak dapat ditentukan"),
        HasilImpor(berkas="c.pdf", nama_inovasi="Inovasi C", status="dilewati", pesan="sudah ada"),
    ]


def test_cetak_ringkasan_memuat_semua_bagian():
    t = teks_ringkasan(contoh_hasil())
    for potongan in ("RINGKASAN", "dibuat: 1", "gagal: 1", "dilewati: 1", "- a.pdf (Inovasi A)",
                     "- b.pdf () -- OPD tidak dapat ditentukan", "1 indikator terisi dengan keyakinan rendah",
                     "[a.pdf] 16 Regulasi: “teks sumber” (keyakinan 45%)",
                     "1 baris tabel tidak berhasil dicocokkan", "[a.pdf] 'Baris aneh' (paling mirip: "
                     "'Regulasi Inovasi Daerah', 40%)", "2 indikator tertaut otomatis",
                     "1 indikator tersimpan dengan pilihan terisi", "[a.pdf] 17 SDM"):
        assert potongan in t, potongan


def test_cetak_ringkasan_dry_run_menyebut_pratinjau():
    hasil = [HasilImpor(berkas="a.pdf", nama_inovasi="A", status="pratinjau", perlu_bukti_manual=[("17", "SDM")])]
    t = teks_ringkasan(hasil, dry_run=True)
    assert "pratinjau: 1" in t and "1 indikator pratinjau dengan pilihan terisi" in t


def test_cetak_ringkasan_tanpa_hasil():
    assert teks_ringkasan([]).strip().endswith("RINGKASAN")


# ============================================================ batas modul

@pytest.mark.parametrize("modul", ["app.laporan_pdf", "app.data_awal", "app.cli"])
def test_modul_murni_tidak_mengimpor_orm_saat_dimuat(modul):
    """Pemisahan ini yang membuat parser, data awal, dan pengurai CLI bisa diuji tanpa SQLAlchemy/FastAPI:
    jangan sampai ada yang mengimpor ``app.models`` di tingkat modul."""
    kode = (f"import sys; sys.path.insert(0, {str(BACKEND)!r}); import {modul}; "
            "bad = [m for m in ('sqlalchemy', 'fastapi', 'asyncpg', 'app.models') if m in sys.modules]; "
            "assert not bad, bad")
    hasil = subprocess.run([sys.executable, "-I", "-c", kode], capture_output=True, text=True, timeout=60)
    assert hasil.returncode == 0, hasil.stderr


def test_kata_signifikan_dan_mirip_kata_konsisten_dengan_nama_opd(opd_aktif):
    """Setiap nama OPD harus mencocokkan dirinya sendiri sepenuhnya (dasar langkah "urusan")."""
    for opd in opd_aktif:
        assert _mirip_kata(opd.nama, opd.nama) == 1.0, opd.nama
