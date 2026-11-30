"""Konstanta domain tanpa ketergantungan ke ORM atau FastAPI.

Dipakai bersama oleh model, penilaian, router, dan CLI. Pilihan berpasangan
(kode, label) mengikuti ``choices`` pada model Django sebelumnya, sehingga label
yang tampil di CSV dan Word tetap sama.
"""

# --- peran pengguna
ADMIN, VERIFIKATOR, OPERATOR = "admin", "verifikator", "operator"
PERAN = (
    (ADMIN, "Administrator"),
    (VERIFIKATOR, "Verifikator"),
    (OPERATOR, "Operator OPD"),
)

# --- aspek indikator
SPD, SID = "spd", "sid"
ASPEK = (
    (SPD, "Satuan Pemerintah Daerah"),
    (SID, "Satuan Inovasi Daerah"),
)

# --- status inovasi
DRAFT, DIAJUKAN, REVISI, TERVERIFIKASI = "draft", "diajukan", "revisi", "terverifikasi"
STATUS = (
    (DRAFT, "Draft"),
    (DIAJUKAN, "Menunggu verifikasi"),
    (REVISI, "Perlu revisi"),
    (TERVERIFIKASI, "Terverifikasi"),
)

INISIATIF, UJI_COBA, PENERAPAN = "inisiatif", "uji_coba", "penerapan"
TAHAPAN = (
    (INISIATIF, "Inisiatif"),
    (UJI_COBA, "Uji Coba"),
    (PENERAPAN, "Penerapan"),
)
JENIS = (
    ("digital", "Digital"),
    ("non_digital", "Non-Digital"),
)
BENTUK = (
    ("tata_kelola", "Inovasi Tata Kelola Pemerintahan Daerah"),
    ("pelayanan_publik", "Inovasi Pelayanan Publik"),
    ("lainnya", "Inovasi Daerah Lainnya"),
)
INISIATOR = (
    ("kepala_daerah", "Kepala Daerah"),
    ("dprd", "Anggota DPRD"),
    ("asn", "ASN"),
    ("perangkat_daerah", "Perangkat Daerah"),
    ("masyarakat", "Masyarakat"),
)
KLASIFIKASI = (
    ("perangkat_daerah", "Inovasi Perangkat Daerah"),
    ("desa", "Inovasi Desa"),
    ("masyarakat", "Inovasi Masyarakat"),
)
ASTA_CITA = tuple((str(i), f"Asta Cita {i}") for i in range(1, 9))
PKPN = (
    ("pangan", "Kedaulatan Pangan"),
    ("energi", "Kemandirian Energi dan Air"),
    ("pendidikan", "Pendidikan"),
    ("kesehatan", "Kesehatan"),
    ("hilirisasi", "Hilirisasi dan Industrialisasi"),
    ("infrastruktur", "Infrastruktur Perumahan dan Ketahanan Bencana"),
    ("desa", "Ekonomi Kerakyatan dan Desa"),
    ("kemiskinan", "Penurunan Kemiskinan"),
    ("non_pkpn", "Non PKPN"),
)

# --- keputusan verifikasi per indikator
MENUNGGU, DITERIMA, DITOLAK = "menunggu", "diterima", "ditolak"
VERIFIKASI = (
    (MENUNGGU, "Menunggu"),
    (DITERIMA, "Diterima"),
    (DITOLAK, "Ditolak"),
)

# --- indikator Kemanfaatan Inovasi (nomor 33) punya basis ukur sendiri
NOMOR_KEMANFAATAN = 33


def label(pilihan: tuple[tuple[str, str], ...], nilai: str) -> str:
    """Label sebuah kode; kode yang tak dikenal dikembalikan apa adanya
    (setara ``get_FOO_display()`` pada Django)."""
    return dict(pilihan).get(nilai, nilai)


def peran_istimewa(peran: str) -> bool:
    """Peran yang boleh memverifikasi dan mengelola data seluruh daerah."""
    return peran in (ADMIN, VERIFIKATOR)
