"""IID kabupaten berdampingan dengan IIPD, dan bendera ``pengguna.is_admin_opd``.

Juknis IIPD (migrasi 0003) menggantikan SPD tingkat daerah dengan SPD per Perangkat Daerah. Ternyata
yang dikehendaki adalah DUA indeks sekaligus: IID Kabupaten Rote Ndao (untuk admin/verifikator, dengan 15
indikator Satuan Pemerintah Daerah) dan IIPD tiap Perangkat Daerah (untuk operator, dengan 6 indikator
Satuan Perangkat Daerah). Migrasi ini menyatukannya:

* ``indikator.aspek`` mendapat kode ketiga ``spd_pd`` (Satuan *Perangkat* Daerah, 6 indikator IIPD). Kode
  ``spd`` kembali berarti Satuan *Pemerintah* Daerah (15 indikator IID), seperti sebelum 0003. Enam
  indikator ``spd`` bernomor kurang dari 101 (yang dimuat ``indikator-muat`` sesudah 0003) berpindah ke
  ``spd_pd``; lima belas indikator yang diarsipkan 0003 (nomor 101 ke atas, nonaktif) dikembalikan ke
  nomor semula dan diaktifkan lagi, lengkap dengan nilai dan berkasnya (``nilai_spd.opd_id`` kosong).
* ``nilai_spd`` mendapat indeks unik parsial untuk baris tingkat kabupaten (``opd_id`` kosong): UNIQUE biasa
  menganggap NULL berbeda-beda, sehingga satu indikator bisa terisi ganda.
* ``periode.pembagi_minimal`` dan ``periode.min_urusan_yandas`` (dihapus 0003) kembali. Nilainya diisi
  menurut tahun periode (tabel prognosis Bab XIV Surat BSKDN: 2026 -> 12 dan 5, 2027 -> 14 dan 6, dst.) dan
  kini benar-benar dipakai menghitung IID. IIPD tidak memakainya (pembagi tetap MAKS(2, n)).
* ``pengguna.is_admin_opd`` baru: hanya operator ber-bendera ini yang boleh membuka dan mengisi Satuan
  Perangkat Daerah OPD-nya. Akun operator yang sudah ada dan memakai kata sandi lokal (tanpa identitas Esa
  Office) -- akun resmi OPD -- diberi ``true``; akun yang ditautkan ke Esa Office tetap ``false`` dan
  diatur admin.

Migrasi ini tidak memuat teks indikator dan tidak mengimpor ``app.*``: jalankan sesudahnya
``python -m app.cli indikator-muat`` untuk menyegarkan teks katalog (termasuk redaksi SIPD nomor 10 dan 15).

Turun ke 0003 mengembalikan keadaan 0003: indikator ``spd`` (15 butir IID) diarsipkan lagi (nomor 101 ke
atas, nonaktif), ``spd_pd`` kembali bernama ``spd``, dan kolom baru dibuang. Nilai SPD tidak ikut terhapus.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GESER_SPD_LAMA = 100        # nomor arsip indikator SPD pemda (0003) = nomor aslinya + ini

# (kondisi tahun, pembagi minimal, minimal urusan yandas) -- prognosis 2025-2029, tahun di luarnya
# memakai tahun terdekat (sama dengan ``iga.PARAMETER_IID_TAHUNAN`` dan ``iga.parameter_iid``).
PARAMETER_IID = (
    ("tahun <= 2025", 10, 3),
    ("tahun = 2026", 12, 5),
    ("tahun = 2027", 14, 6),
    ("tahun = 2028", 16, 6),
    ("tahun >= 2029", 18, 6),
)


def upgrade() -> None:
    # ---- indikator: kode aspek ketiga 'spd_pd'
    op.drop_constraint(op.f("ck_indikator_aspek"), "indikator", type_="check")
    op.alter_column("indikator", "aspek", existing_type=sa.String(3), type_=sa.String(8),
                    existing_nullable=False)
    op.create_check_constraint(op.f("ck_indikator_aspek"), "indikator", "aspek IN ('spd', 'spd_pd', 'sid')")
    # Urutan penting: enam indikator perangkat daerah pergi dulu, baru lima belas indikator pemda kembali ke
    # nomor 1-15, supaya kunci unik (periode, aspek, nomor, sub) tidak pernah bentrok.
    op.execute(f"UPDATE indikator SET aspek = 'spd_pd' WHERE aspek = 'spd' AND nomor <= {GESER_SPD_LAMA}")
    op.execute(f"UPDATE indikator SET nomor = nomor - {GESER_SPD_LAMA}, aktif = true "
               f"WHERE aspek = 'spd' AND nomor > {GESER_SPD_LAMA}")

    # ---- nilai_spd: satu baris per indikator untuk tingkat kabupaten
    op.create_index("uq_nilai_spd_kabupaten", "nilai_spd", ["periode_id", "indikator_id"], unique=True,
                    postgresql_where=sa.text("opd_id IS NULL"))

    # ---- periode: parameter IID tahun penilaian
    op.add_column("periode", sa.Column("pembagi_minimal", sa.SmallInteger(), server_default=sa.text("14"),
                                       nullable=False))
    op.add_column("periode", sa.Column("min_urusan_yandas", sa.SmallInteger(), server_default=sa.text("6"),
                                       nullable=False))
    for kondisi, pembagi, urusan in PARAMETER_IID:
        op.execute(f"UPDATE periode SET pembagi_minimal = {pembagi}, min_urusan_yandas = {urusan} "
                   f"WHERE {kondisi}")

    # ---- pengguna: admin OPD
    op.add_column("pengguna", sa.Column("is_admin_opd", sa.Boolean(), server_default=sa.text("false"),
                                        nullable=False))
    op.execute("UPDATE pengguna SET is_admin_opd = true WHERE peran = 'operator' AND external_subject = ''")


def downgrade() -> None:
    op.drop_column("pengguna", "is_admin_opd")

    op.drop_column("periode", "min_urusan_yandas")
    op.drop_column("periode", "pembagi_minimal")

    op.drop_index("uq_nilai_spd_kabupaten", table_name="nilai_spd")

    # Kembali ke keadaan 0003: SPD pemda diarsipkan (nomor 101 ke atas, nonaktif), 'spd_pd' kembali 'spd'.
    op.execute(f"UPDATE indikator SET nomor = nomor + {GESER_SPD_LAMA}, aktif = false WHERE aspek = 'spd'")
    op.execute("UPDATE indikator SET aspek = 'spd' WHERE aspek = 'spd_pd'")
    op.drop_constraint(op.f("ck_indikator_aspek"), "indikator", type_="check")
    op.alter_column("indikator", "aspek", existing_type=sa.String(8), type_=sa.String(3),
                    existing_nullable=False)
    op.create_check_constraint(op.f("ck_indikator_aspek"), "indikator", "aspek IN ('spd', 'sid')")
