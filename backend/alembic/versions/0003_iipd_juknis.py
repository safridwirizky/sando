"""Skema Indeks Inovasi Perangkat Daerah (IIPD) menurut juknis Kabupaten Rote Ndao 2026.

Perubahan aturan dan akibatnya pada skema:

* SPD berganti dari 15 indikator tingkat daerah (nilai 0-3, satu isian untuk seluruh kabupaten) menjadi
  6 indikator ekosistem (nilai 0-4) yang dinilai untuk SETIAP Perangkat Daerah/Unit Pelaksana. ``nilai_spd``
  mendapat ``opd_id``, kolom keputusan verifikator (seperti ``nilai_sid``), dan batas nilai 0-4;
  ``indikator`` mendapat ``parameter_0`` dan ``parameter_4`` (uraian skor 0 dan 4).
* SIPD (SID) dinomori ulang mulai 1 (nomor 16-35 pada Pedoman IGA menjadi 1-20). Baris indikatornya
  diubah di tempat -- ``id`` tetap -- sehingga seluruh ``nilai_sid`` dan berkasnya ikut. Karena SPD dan
  SIPD kini sama-sama mulai dari 1, kunci unik indikator menjadi (periode, aspek, nomor, sub).
* ``periode.pembagi_minimal`` dan ``periode.min_urusan_yandas`` dihapus: juknis tidak mengenal pembagi
  minimal maupun syarat sebaran urusan wajib pelayanan dasar.

Data SPD lama TIDAK dihapus: 15 indikator tingkat daerah dinonaktifkan dan dinomori ulang mulai 101
(nilai dan berkasnya tetap di ``nilai_spd`` dengan ``opd_id`` kosong), dan aplikasi mengabaikannya.
Migrasi ini tidak memuat indikator SPD yang baru dan tidak menyegarkan teks indikator SIPD (migrasi
sengaja tidak mengimpor ``app.*``): jalankan ``python -m app.cli indikator-muat`` sesudahnya.

Turun ke 0002 mengembalikan skema lama dan indikator lama, tetapi MENGHAPUS nilai SPD per Perangkat
Daerah (tidak ada tempatnya di skema lama; berkas buktinya tertinggal di penyimpanan) dan mengembalikan
``pembagi_minimal``/``min_urusan_yandas`` ke nilai bawaan 14 dan 6.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GESER_SPD_LAMA = 100        # nomor indikator SPD lama + ini = nomor arsipnya
SELISIH_SID = 15            # nomor SIPD (1-20) + ini = nomor SID Pedoman IGA (16-35)


def upgrade() -> None:
    # ---- periode: aturan pembagi minimal dan urusan wajib pelayanan dasar tidak berlaku lagi
    op.drop_column("periode", "pembagi_minimal")
    op.drop_column("periode", "min_urusan_yandas")

    # ---- indikator: uraian skor 0 dan 4 (SPD), kunci unik per aspek, penomoran SIPD 1-20
    op.add_column("indikator", sa.Column("parameter_0", sa.String(250), server_default="", nullable=False))
    op.add_column("indikator", sa.Column("parameter_4", sa.String(250), server_default="", nullable=False))
    op.drop_constraint(op.f("uq_indikator_periode_id_nomor_sub"), "indikator", type_="unique")
    op.execute(f"UPDATE indikator SET nomor = nomor + {GESER_SPD_LAMA}, aktif = false WHERE aspek = 'spd'")
    op.execute(f"UPDATE indikator SET nomor = nomor - {SELISIH_SID} "
               "WHERE aspek = 'sid' AND nomor BETWEEN 16 AND 35")
    op.create_unique_constraint(
        op.f("uq_indikator_periode_id_aspek_nomor_sub"), "indikator", ["periode_id", "aspek", "nomor", "sub"])

    # ---- nilai_spd: per Perangkat Daerah/Unit, nilai 0-4, dan keputusan verifikator
    op.add_column("nilai_spd", sa.Column("opd_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(op.f("fk_nilai_spd_opd_id_opd"), "nilai_spd", "opd", ["opd_id"], ["id"],
                          ondelete="RESTRICT")
    op.create_index(op.f("ix_nilai_spd_opd_id"), "nilai_spd", ["opd_id"], unique=False)

    op.add_column("nilai_spd", sa.Column("verifikasi", sa.String(15), server_default="menunggu", nullable=False))
    op.add_column("nilai_spd", sa.Column("catatan_verifikator", sa.Text(), server_default="", nullable=False))
    op.add_column("nilai_spd", sa.Column("diverifikasi_oleh_id", sa.BigInteger(), nullable=True))
    op.add_column("nilai_spd", sa.Column(
        "verifikasi_bukti_berkas", postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column("nilai_spd", sa.Column("verifikasi_bukti_tautan", sa.String(500), server_default="",
                                         nullable=False))
    op.add_column("nilai_spd", sa.Column("verifikasi_bukti_pilihan", sa.SmallInteger(),
                                         server_default=sa.text("0"), nullable=False))
    op.create_foreign_key(op.f("fk_nilai_spd_diverifikasi_oleh_id_pengguna"), "nilai_spd", "pengguna",
                          ["diverifikasi_oleh_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_nilai_spd_diverifikasi_oleh_id"), "nilai_spd", ["diverifikasi_oleh_id"],
                    unique=False)

    op.drop_constraint(op.f("uq_nilai_spd_periode_id_indikator_id"), "nilai_spd", type_="unique")
    op.create_unique_constraint(op.f("uq_nilai_spd_periode_id_opd_id_indikator_id"), "nilai_spd",
                                ["periode_id", "opd_id", "indikator_id"])
    op.drop_constraint(op.f("ck_nilai_spd_pilihan"), "nilai_spd", type_="check")
    op.create_check_constraint(op.f("ck_nilai_spd_pilihan"), "nilai_spd", "pilihan BETWEEN 0 AND 4")
    op.create_check_constraint(op.f("ck_nilai_spd_verifikasi"), "nilai_spd",
                               "verifikasi IN ('menunggu', 'diterima', 'ditolak')")


def downgrade() -> None:
    # ---- nilai_spd: buang nilai per Perangkat Daerah (berkasnya ikut terhapus lewat CASCADE)
    op.execute("DELETE FROM nilai_spd WHERE opd_id IS NOT NULL")
    op.drop_constraint(op.f("ck_nilai_spd_verifikasi"), "nilai_spd", type_="check")
    op.drop_constraint(op.f("ck_nilai_spd_pilihan"), "nilai_spd", type_="check")
    op.create_check_constraint(op.f("ck_nilai_spd_pilihan"), "nilai_spd", "pilihan BETWEEN 0 AND 3")
    op.drop_constraint(op.f("uq_nilai_spd_periode_id_opd_id_indikator_id"), "nilai_spd", type_="unique")
    op.create_unique_constraint(op.f("uq_nilai_spd_periode_id_indikator_id"), "nilai_spd",
                                ["periode_id", "indikator_id"])
    op.drop_index(op.f("ix_nilai_spd_diverifikasi_oleh_id"), table_name="nilai_spd")
    op.drop_constraint(op.f("fk_nilai_spd_diverifikasi_oleh_id_pengguna"), "nilai_spd", type_="foreignkey")
    for kolom in ("verifikasi_bukti_pilihan", "verifikasi_bukti_tautan", "verifikasi_bukti_berkas",
                  "diverifikasi_oleh_id", "catatan_verifikator", "verifikasi"):
        op.drop_column("nilai_spd", kolom)
    op.drop_index(op.f("ix_nilai_spd_opd_id"), table_name="nilai_spd")
    op.drop_constraint(op.f("fk_nilai_spd_opd_id_opd"), "nilai_spd", type_="foreignkey")
    op.drop_column("nilai_spd", "opd_id")

    # ---- indikator: buang SPD baru, pulihkan SPD lama dan nomor SID 16-35
    op.execute(f"DELETE FROM indikator WHERE aspek = 'spd' AND nomor <= {GESER_SPD_LAMA}")
    op.drop_constraint(op.f("uq_indikator_periode_id_aspek_nomor_sub"), "indikator", type_="unique")
    op.execute(f"UPDATE indikator SET nomor = nomor - {GESER_SPD_LAMA}, aktif = true "
               f"WHERE aspek = 'spd' AND nomor > {GESER_SPD_LAMA}")
    op.execute(f"UPDATE indikator SET nomor = nomor + {SELISIH_SID} WHERE aspek = 'sid' AND nomor BETWEEN 1 AND 20")
    op.create_unique_constraint(
        op.f("uq_indikator_periode_id_nomor_sub"), "indikator", ["periode_id", "nomor", "sub"])
    op.drop_column("indikator", "parameter_4")
    op.drop_column("indikator", "parameter_0")

    # ---- periode
    op.add_column("periode", sa.Column("min_urusan_yandas", sa.SmallInteger(), server_default=sa.text("6"),
                                       nullable=False))
    op.add_column("periode", sa.Column("pembagi_minimal", sa.SmallInteger(), server_default=sa.text("14"),
                                       nullable=False))
