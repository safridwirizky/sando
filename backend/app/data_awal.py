"""Data awal yang murni (tanpa basis data): daftar OPD Rote Ndao dan baris katalog indikator IGA.

Dipisah dari ``seed.py`` supaya bentuk dan isinya bisa diuji tanpa SQLAlchemy/PostgreSQL.
"""
from decimal import Decimal
from typing import Any

from . import iga
from . import konstanta as k

SANDI_OPERATOR_BAWAAN = "admin123"

# SOTK Rote Ndao. (kode, nama)
DAFTAR_OPD: list[tuple[str, str]] = [
    ("SETWAN", "Sekretariat DPRD"),
    ("INSPEKTORAT", "Inspektorat"),
    ("DISDIK", "Dinas Pendidikan"),
    ("DISPORA", "Dinas Kepemudaan dan Olahraga"),
    ("DINKES", "Dinas Kesehatan"),
    ("DUKCAPIL", "Dinas Kependudukan dan Pencatatan Sipil"),
    ("DISNAKERTRANS", "Dinas Transmigrasi dan Tenaga Kerja"),
    ("DINSOS", "Dinas Sosial"),
    ("DPMD", "Dinas Pemberdayaan Masyarakat dan Desa"),
    ("DP3AP2KB", "Dinas Pemberdayaan Perempuan dan Perlindungan Anak, "
                 "Pengendalian Penduduk dan Keluarga Berencana"),
    ("DISPUSIP", "Dinas Perpustakaan dan Kearsipan"),
    ("SATPOLPP", "Satuan Polisi Pamong Praja"),
    ("BAGPEMKESRA", "Bagian Pemerintahan dan Kesejahteraan Rakyat"),
    ("BAGHUKUM", "Bagian Hukum"),
    ("BPBD", "Badan Penanggulangan Bencana Daerah"),
    ("KESBANGPOL", "Badan Kesatuan Bangsa dan Politik"),
    ("KECROTEBARAT", "Kecamatan Rote Barat"),
    ("KECROTEBARATDAYA", "Kecamatan Rote Barat Daya"),
    ("KECROTEBARATLAUT", "Kecamatan Rote Barat Laut"),
    ("KECLOBALAIN", "Kecamatan Lobalain"),
    ("KECROTETENGAH", "Kecamatan Rote Tengah"),
    ("KECPANTAIBARU", "Kecamatan Pantai Baru"),
    ("KECROTETIMUR", "Kecamatan Rote Timur"),
    ("KECROTESELATAN", "Kecamatan Rote Selatan"),
    ("KECLANDULEKO", "Kecamatan Landu Leko"),
    ("KECNDAONUSE", "Kecamatan Ndao Nuse"),
    ("KECLOAHOLU", "Kecamatan Loaholu"),
    ("DISPERKIMLH", "Dinas Perumahan, Kawasan Permukiman dan Lingkungan Hidup"),
    ("DPUPR", "Dinas Pekerjaan Umum dan Penataan Ruang"),
    ("DPMPTSP", "Dinas Penanaman Modal dan Pelayanan Terpadu Satu Pintu"),
    ("DISHUB", "Dinas Perhubungan"),
    ("DISBUDPAR", "Dinas Kebudayaan dan Pariwisata"),
    ("DISKOMINFO", "Dinas Komunikasi, Informatika, Statistik dan Persandian"),
    ("DISKOPUKMPERINDAG", "Dinas Koperasi, Usaha Kecil dan Menengah, "
                          "Perindustrian dan Perdagangan"),
    ("DISKAN", "Dinas Perikanan"),
    ("DISTANPANGAN", "Dinas Pertanian dan Ketahanan Pangan"),
    ("DISNAK", "Dinas Peternakan"),
    ("BAPPERIDA", "Badan Perencanaan Pembangunan, Riset dan Inovasi Daerah"),
    ("BAGEKBANG", "Bagian Perekonomian dan Administrasi Pembangunan"),
    ("BAGPBJ", "Bagian Pengadaan Barang/Jasa"),
    ("BKPSDM", "Badan Kepegawaian dan Pengembangan Sumber Daya Manusia Daerah"),
    ("BKAD", "Badan Keuangan dan Aset Daerah"),
    ("BAPENDA", "Badan Pendapatan Daerah"),
    ("BAGORGANISASI", "Bagian Organisasi"),
    ("BAGUMUM", "Bagian Umum"),
    ("RSUD", "Rumah Sakit Umum Daerah"),
]

# Kolom indikator yang disegarkan dari katalog ``iga`` saat dimuat ulang. ``panduan`` sengaja
# tidak termasuk: isinya diubah operator sistem, bukan bagian dari katalog.
KOLOM_KATALOG = ("aspek", "variabel", "nama", "bobot", "wajib", "aktif",
                 "parameter_1", "parameter_2", "parameter_3")


def baris_katalog(periode_id: int) -> list[dict[str, Any]]:
    """Seluruh baris katalog indikator (SPD lalu SID) untuk satu periode, siap di-INSERT."""
    baris: list[dict[str, Any]] = []
    for aspek, daftar in ((k.SPD, iga.SPD), (k.SID, iga.SID)):
        for nomor, sub, variabel, nama, bobot, wajib, parameter in daftar:
            baris.append(dict(
                periode_id=periode_id, aspek=aspek, nomor=nomor, sub=sub, variabel=variabel, nama=nama,
                bobot=Decimal(bobot), wajib=wajib, aktif=True, panduan="",
                parameter_1=parameter[0], parameter_2=parameter[1], parameter_3=parameter[2]))
    return baris
