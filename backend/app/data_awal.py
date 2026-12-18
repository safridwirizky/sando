"""Data awal yang murni (tanpa basis data): daftar OPD Rote Ndao dan baris katalog indikator IID dan IIPD.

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

# Kolom indikator yang SELALU disegarkan dari katalog ``iga`` saat dimuat ulang. Kunci konflik
# (periode, aspek, nomor, sub) tidak ikut, dan ``panduan`` juga tidak: isinya boleh diubah operator
# sistem (``indikator-panduan``), jadi katalog hanya mengisinya bila masih kosong (lihat
# ``seed.muat_indikator``).
KOLOM_KATALOG = ("variabel", "nama", "bobot", "wajib", "aktif",
                 "parameter_0", "parameter_1", "parameter_2", "parameter_3", "parameter_4")


def baris_katalog(periode_id: int) -> list[dict[str, Any]]:
    """Seluruh baris katalog indikator untuk satu periode, siap di-INSERT: SPD pemda (aspek ``spd``, IID
    kabupaten), SPD perangkat daerah (``spd_pd``, IIPD), lalu SIPD/SID (``sid``).

    SPD perangkat daerah punya lima uraian skor (0-4: ``parameter_0..4``); SPD pemda dan SIPD tiga parameter
    (1-3: ``parameter_1..3``)."""
    baris: list[dict[str, Any]] = []
    for nomor, sub, variabel, nama, bobot, wajib, parameter in iga.SPD:
        baris.append(dict(
            periode_id=periode_id, aspek=k.SPD, nomor=nomor, sub=sub, variabel=variabel, nama=nama,
            bobot=Decimal(bobot), wajib=wajib, aktif=True, panduan="",
            parameter_0="", parameter_1=parameter[0], parameter_2=parameter[1], parameter_3=parameter[2],
            parameter_4=""))
    for nomor, sub, variabel, nama, bobot, wajib, uraian, panduan in iga.SPD_PD:
        baris.append(dict(
            periode_id=periode_id, aspek=k.SPD_PD, nomor=nomor, sub=sub, variabel=variabel, nama=nama,
            bobot=Decimal(bobot), wajib=wajib, aktif=True, panduan=panduan,
            parameter_0=uraian[0], parameter_1=uraian[1], parameter_2=uraian[2], parameter_3=uraian[3],
            parameter_4=uraian[4]))
    for nomor, sub, variabel, nama, bobot, wajib, parameter, panduan in iga.SID:
        baris.append(dict(
            periode_id=periode_id, aspek=k.SID, nomor=nomor, sub=sub, variabel=variabel, nama=nama,
            bobot=Decimal(bobot), wajib=wajib, aktif=True, panduan=panduan,
            parameter_0="", parameter_1=parameter[0], parameter_2=parameter[1], parameter_3=parameter[2],
            parameter_4=""))
    return baris
