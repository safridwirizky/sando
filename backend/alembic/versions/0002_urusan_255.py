"""Lebarkan kolom inovasi.urusan dari 100 menjadi 255 karakter.

Isian "urusan" pada data asli (laporan IGA/BSKDN dan basis data Django) berupa daftar urusan dipisah koma
dan ada yang lebih dari 100 karakter. SQLite tidak menegakkan lebar ``varchar`` sehingga versi Django tak
pernah bermasalah; PostgreSQL menolak teks yang lebih panjang dari kolomnya, jadi pemindahan data dari
Django berhenti pada baris-baris itu. Revisi ini untuk basis data yang sudah dibangun dari 0001; basis
data baru melewatinya begitu saja dan langsung berlebar 255.

Turun ke 0001 mengecilkan kolom kembali dan GAGAL (tanpa mengubah apa pun, DDL PostgreSQL bertransaksi)
bila sudah ada urusan yang lebih panjang dari 100 karakter: data tidak dipotong diam-diam.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("inovasi", "urusan", existing_type=sa.String(100), type_=sa.String(255),
                    existing_nullable=False)


def downgrade() -> None:
    op.alter_column("inovasi", "urusan", existing_type=sa.String(255), type_=sa.String(100),
                    existing_nullable=False)
