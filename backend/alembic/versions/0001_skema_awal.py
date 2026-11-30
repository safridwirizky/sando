"""Skema awal SANDO (PostgreSQL).

Ditulis tangan agar cocok persis dengan ``app/models.py``: semua nama batasan dan indeks mengikuti
``NAMING_CONVENTION`` dan diberi ``op.f(...)`` supaya konvensi tidak diterapkan dua kali. Sesudah
migrasi ini, ``alembic revision --autogenerate`` harus menghasilkan perubahan kosong (diuji di
``tests/test_migrasi.py``). Migrasi sengaja tidak mengimpor ``app.*``: nilai bawaan ditulis
langsung supaya riwayat skema tidak ikut berubah bila konstanta aplikasi berubah.

Revision ID: 0001
Revises:
Create Date: 2026-11-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ------------------------------------------------------------------ pembantu kolom

def _id() -> sa.Column:
    """Identity "BY DEFAULT": id boleh diisi eksplisit (dipakai skrip migrasi data dari Django)."""
    return sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False)


def _teks(nama: str, panjang: int) -> sa.Column:
    return sa.Column(nama, sa.String(panjang), server_default="", nullable=False)


def _teks_panjang(nama: str) -> sa.Column:
    return sa.Column(nama, sa.Text(), server_default="", nullable=False)


def _benar(nama: str) -> sa.Column:
    return sa.Column(nama, sa.Boolean(), server_default=sa.text("true"), nullable=False)


def _salah(nama: str) -> sa.Column:
    return sa.Column(nama, sa.Boolean(), server_default=sa.text("false"), nullable=False)


def _waktu(nama: str) -> sa.Column:
    return sa.Column(nama, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _pilihan(nama: str, bawaan: str) -> sa.Column:
    return sa.Column(nama, sa.String(25), server_default=bawaan, nullable=False)


def _kunci_asing(nama: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(nama, sa.BigInteger(), nullable=nullable)


def _fk(tabel: str, kolom: str, tujuan: str, ondelete: str) -> sa.ForeignKeyConstraint:
    acuan = tujuan.split(".")[0]
    return sa.ForeignKeyConstraint(
        [kolom], [tujuan], name=op.f(f"fk_{tabel}_{kolom}_{acuan}"), ondelete=ondelete)


def _indeks(tabel: str, kolom: str) -> None:
    op.create_index(op.f(f"ix_{tabel}_{kolom}"), tabel, [kolom], unique=False)


# ------------------------------------------------------------------ naik

def upgrade() -> None:
    op.create_table(
        "opd",
        _id(),
        sa.Column("kode", sa.String(20), nullable=False),
        sa.Column("nama", sa.String(150), nullable=False),
        _teks("singkatan", 40),
        # ID perangkat daerah di Esa Office (klaim perangkat_daerah.id); kosong = belum dipetakan.
        _teks("esa_id", 100),
        _benar("aktif"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opd")),
        sa.UniqueConstraint("kode", name=op.f("uq_opd_kode")),
    )
    op.create_index("uq_opd_esa_id", "opd", ["esa_id"], unique=True,
                    postgresql_where=sa.text("esa_id <> ''"))

    op.create_table(
        "pengguna",
        _id(),
        sa.Column("username", sa.String(150), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),          # NULL = tanpa sandi lokal
        _teks("nama", 200),
        _teks("email", 254),
        sa.Column("peran", sa.String(20), server_default="operator", nullable=False),
        _kunci_asing("opd_id", nullable=True),
        _teks("nip", 25),
        _teks("telepon", 25),
        _teks("identity_provider", 40),
        _teks("external_subject", 255),
        _benar("is_active"),
        _salah("is_staff"),
        _salah("is_superuser"),
        sa.Column("terakhir_masuk", sa.DateTime(timezone=True), nullable=True),
        _waktu("dibuat_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pengguna")),
        sa.UniqueConstraint("username", name=op.f("uq_pengguna_username")),
        _fk("pengguna", "opd_id", "opd.id", "RESTRICT"),
        sa.CheckConstraint("peran IN ('admin', 'verifikator', 'operator')", name=op.f("ck_pengguna_peran")),
    )
    _indeks("pengguna", "opd_id")
    op.create_index("uq_pengguna_identitas_eksternal", "pengguna", ["identity_provider", "external_subject"],
                    unique=True, postgresql_where=sa.text("external_subject <> ''"))

    op.create_table(
        "periode",
        _id(),
        sa.Column("tahun", sa.Integer(), nullable=False),
        sa.Column("window_buka", sa.Date(), nullable=True),
        sa.Column("window_tutup", sa.Date(), nullable=True),
        sa.Column("pembagi_minimal", sa.SmallInteger(), server_default=sa.text("14"), nullable=False),
        sa.Column("min_urusan_yandas", sa.SmallInteger(), server_default=sa.text("6"), nullable=False),
        _salah("aktif"),
        _teks_panjang("catatan"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_periode")),
        sa.UniqueConstraint("tahun", name=op.f("uq_periode_tahun")),
    )
    # Paling banyak satu periode aktif.
    op.create_index("uq_periode_aktif", "periode", ["aktif"], unique=True, postgresql_where=sa.text("aktif"))

    op.create_table(
        "indikator",
        _id(),
        _kunci_asing("periode_id"),
        sa.Column("aspek", sa.String(3), nullable=False),
        sa.Column("nomor", sa.SmallInteger(), nullable=False),
        _teks("sub", 2),
        sa.Column("variabel", sa.String(60), nullable=False),
        sa.Column("nama", sa.String(200), nullable=False),
        sa.Column("bobot", sa.Numeric(4, 2), nullable=False),
        _salah("wajib"),
        sa.Column("parameter_1", sa.String(250), nullable=False),
        sa.Column("parameter_2", sa.String(250), nullable=False),
        sa.Column("parameter_3", sa.String(250), nullable=False),
        _teks_panjang("panduan"),
        _benar("aktif"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indikator")),
        sa.UniqueConstraint("periode_id", "nomor", "sub", name=op.f("uq_indikator_periode_id_nomor_sub")),
        _fk("indikator", "periode_id", "periode.id", "CASCADE"),
        sa.CheckConstraint("aspek IN ('spd', 'sid')", name=op.f("ck_indikator_aspek")),
    )

    op.create_table(
        "nilai_spd",
        _id(),
        _kunci_asing("periode_id"),
        _kunci_asing("indikator_id"),
        sa.Column("pilihan", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        _teks_panjang("keterangan"),
        _teks("tautan", 500),
        _kunci_asing("diperbarui_oleh_id", nullable=True),
        _waktu("diperbarui_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nilai_spd")),
        sa.UniqueConstraint("periode_id", "indikator_id", name=op.f("uq_nilai_spd_periode_id_indikator_id")),
        _fk("nilai_spd", "periode_id", "periode.id", "CASCADE"),
        _fk("nilai_spd", "indikator_id", "indikator.id", "CASCADE"),
        _fk("nilai_spd", "diperbarui_oleh_id", "pengguna.id", "SET NULL"),
        sa.CheckConstraint("pilihan BETWEEN 0 AND 3", name=op.f("ck_nilai_spd_pilihan")),
    )
    _indeks("nilai_spd", "indikator_id")
    _indeks("nilai_spd", "diperbarui_oleh_id")

    op.create_table(
        "berkas_spd",
        _id(),
        _kunci_asing("nilai_id"),
        sa.Column("berkas", sa.String(500), nullable=False),                # kunci objek penyimpanan
        _teks("nama_asli", 255),
        _kunci_asing("diunggah_oleh_id", nullable=True),
        _waktu("diunggah_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_berkas_spd")),
        _fk("berkas_spd", "nilai_id", "nilai_spd.id", "CASCADE"),
        _fk("berkas_spd", "diunggah_oleh_id", "pengguna.id", "SET NULL"),
    )
    _indeks("berkas_spd", "nilai_id")
    _indeks("berkas_spd", "diunggah_oleh_id")

    op.create_table(
        "inovasi",
        _id(),
        _kunci_asing("periode_id"),
        _kunci_asing("opd_id"),
        sa.Column("nama", sa.String(250), nullable=False),
        _pilihan("tahapan", "inisiatif"),
        _pilihan("inisiator", "perangkat_daerah"),
        _teks("nama_inisiator", 200),
        _pilihan("klasifikasi", "perangkat_daerah"),
        _pilihan("jenis", "non_digital"),
        _pilihan("bentuk", "pelayanan_publik"),
        _teks("urusan", 100),
        sa.Column("lintang", sa.Numeric(9, 6), nullable=True),
        sa.Column("bujur", sa.Numeric(9, 6), nullable=True),
        _teks("asta_cita", 2),
        _teks("pkpn_klaster", 20),
        _teks("pkpn_program", 200),
        sa.Column("mulai_uji_coba", sa.Date(), nullable=True),
        sa.Column("mulai_penerapan", sa.Date(), nullable=True),
        sa.Column("pengembangan_terbaru", sa.Date(), nullable=True),
        _teks_panjang("rancang_bangun"),
        _teks_panjang("tujuan"),
        _teks_panjang("manfaat"),
        _teks_panjang("hasil"),
        sa.Column("anggaran", sa.Numeric(15, 2), nullable=True),
        _teks("sumber_anggaran", 100),
        _teks("pic_nama", 120),
        _teks("pic_kontak", 60),
        _teks_panjang("catatan_internal"),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        _teks_panjang("catatan_verifikasi"),
        _kunci_asing("diverifikasi_oleh_id", nullable=True),
        sa.Column("diverifikasi_pada", sa.DateTime(timezone=True), nullable=True),
        sa.Column("diajukan_pada", sa.DateTime(timezone=True), nullable=True),
        _kunci_asing("dibuat_oleh_id", nullable=True),
        _waktu("dibuat_pada"),
        _waktu("diperbarui_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inovasi")),
        _fk("inovasi", "periode_id", "periode.id", "RESTRICT"),
        _fk("inovasi", "opd_id", "opd.id", "RESTRICT"),
        _fk("inovasi", "diverifikasi_oleh_id", "pengguna.id", "SET NULL"),
        _fk("inovasi", "dibuat_oleh_id", "pengguna.id", "SET NULL"),
        sa.CheckConstraint("status IN ('draft', 'diajukan', 'revisi', 'terverifikasi')",
                           name=op.f("ck_inovasi_status")),
    )
    op.create_index("ix_inovasi_periode_opd_status", "inovasi", ["periode_id", "opd_id", "status"], unique=False)
    _indeks("inovasi", "opd_id")
    _indeks("inovasi", "diverifikasi_oleh_id")
    _indeks("inovasi", "dibuat_oleh_id")

    op.create_table(
        "nilai_sid",
        _id(),
        _kunci_asing("inovasi_id"),
        _kunci_asing("indikator_id"),
        sa.Column("pilihan", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        _teks("basis_ukur", 2),
        _teks_panjang("catatan"),
        _teks("tautan", 500),
        _teks("nomor_dokumen", 150),
        sa.Column("tanggal_dokumen", sa.Date(), nullable=True),
        sa.Column("verifikasi", sa.String(15), server_default="menunggu", nullable=False),
        _teks_panjang("catatan_verifikator"),
        _kunci_asing("diverifikasi_oleh_id", nullable=True),
        # Cuplikan bukti saat verifikasi diputuskan (id berkas, tautan, pilihan).
        sa.Column("verifikasi_bukti_berkas", postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        _teks("verifikasi_bukti_tautan", 500),
        sa.Column("verifikasi_bukti_pilihan", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        _kunci_asing("diperbarui_oleh_id", nullable=True),
        _waktu("diperbarui_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nilai_sid")),
        sa.UniqueConstraint("inovasi_id", "indikator_id", name=op.f("uq_nilai_sid_inovasi_id_indikator_id")),
        _fk("nilai_sid", "inovasi_id", "inovasi.id", "CASCADE"),
        _fk("nilai_sid", "indikator_id", "indikator.id", "CASCADE"),
        _fk("nilai_sid", "diverifikasi_oleh_id", "pengguna.id", "SET NULL"),
        _fk("nilai_sid", "diperbarui_oleh_id", "pengguna.id", "SET NULL"),
        sa.CheckConstraint("pilihan BETWEEN 0 AND 3", name=op.f("ck_nilai_sid_pilihan")),
        sa.CheckConstraint("verifikasi IN ('menunggu', 'diterima', 'ditolak')",
                           name=op.f("ck_nilai_sid_verifikasi")),
    )
    _indeks("nilai_sid", "indikator_id")
    _indeks("nilai_sid", "diverifikasi_oleh_id")
    _indeks("nilai_sid", "diperbarui_oleh_id")

    op.create_table(
        "berkas_sid",
        _id(),
        _kunci_asing("nilai_id"),
        sa.Column("berkas", sa.String(500), nullable=False),                # kunci objek penyimpanan
        _teks("nama_asli", 255),
        _kunci_asing("diunggah_oleh_id", nullable=True),
        _waktu("diunggah_pada"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_berkas_sid")),
        _fk("berkas_sid", "nilai_id", "nilai_sid.id", "CASCADE"),
        _fk("berkas_sid", "diunggah_oleh_id", "pengguna.id", "SET NULL"),
    )
    _indeks("berkas_sid", "nilai_id")
    _indeks("berkas_sid", "diunggah_oleh_id")

    op.create_table(
        "log_aktivitas",
        _id(),
        _kunci_asing("pengguna_id", nullable=True),
        sa.Column("aksi", sa.String(60), nullable=False),
        _teks("objek", 120),
        _teks_panjang("ringkasan"),
        _waktu("waktu"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_log_aktivitas")),
        _fk("log_aktivitas", "pengguna_id", "pengguna.id", "SET NULL"),
    )
    _indeks("log_aktivitas", "pengguna_id")
    _indeks("log_aktivitas", "waktu")

    op.create_table(
        "tiket_masuk",
        _id(),
        sa.Column("sidik", sa.String(64), nullable=False),                  # SHA-256 tiket; tiketnya tak disimpan
        _kunci_asing("pengguna_id"),
        sa.Column("tantangan", sa.String(43), nullable=False),              # SHA-256 verifier milik browser
        sa.Column("kedaluwarsa", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tiket_masuk")),
        sa.UniqueConstraint("sidik", name=op.f("uq_tiket_masuk_sidik")),
        _fk("tiket_masuk", "pengguna_id", "pengguna.id", "CASCADE"),
    )
    _indeks("tiket_masuk", "pengguna_id")
    _indeks("tiket_masuk", "kedaluwarsa")


# ------------------------------------------------------------------ turun

def downgrade() -> None:
    # Urutan terbalik dari upgrade; indeks ikut terhapus bersama tabelnya.
    for tabel in ("tiket_masuk", "log_aktivitas", "berkas_sid", "nilai_sid", "inovasi", "berkas_spd",
                  "nilai_spd", "indikator", "periode", "pengguna", "opd"):
        op.drop_table(tabel)
