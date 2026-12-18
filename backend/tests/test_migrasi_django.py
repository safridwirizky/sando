"""Migrasi data Django -> SANDO (app/migrasi_django.py): semua bagian yang tidak butuh PostgreSQL.

Jalankan: ``pytest tests/test_migrasi_django.py``. Yang diuji di sini:

* pembacaan sumber -- SQLite sungguhan di folder sementara (skema Django asli, lama maupun baru) dan
  PostgreSQL lewat ``asyncpg`` tiruan;
* perubahan bentuk: jalur mulus, tiap kategori galat/peringatan/catatan, pemotongan, tipe asal SQLite
  versus PostgreSQL, dan bahwa laporan tidak pernah memuat hash kata sandi;
* alur ``muat`` (kosong dulu, urutan tabel, batch, setval, dry-run, rollback) terhadap sesi tiruan,
  juga lewat perintah CLI ``migrasi-django``.

Pemuatan ke PostgreSQL sungguhan ada di ``tests/test_migrasi_django_db.py``. Uji kecocokan dengan model ORM
di bawah dilewati bila SQLAlchemy tidak terpasang.
"""
import copy
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import types
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app import cli, iga
from app import konstanta as k
from app import migrasi_django as md
from app.django_hash import DjangoPBKDF2Hasher, buat_hash_django

BACKEND = Path(__file__).resolve().parent.parent
DB_BAWAAN = BACKEND / "db.sqlite3"

# ======================================================================= skema dan data Django

DDL_DJANGO = {
    "inovasi_opd": '''CREATE TABLE "inovasi_opd" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "kode" varchar(20) NOT NULL UNIQUE, "nama" varchar(150) NOT NULL, "singkatan" varchar(40) NOT NULL,
        "aktif" bool NOT NULL)''',
    "inovasi_user": '''CREATE TABLE "inovasi_user" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "password" varchar(128) NOT NULL, "last_login" datetime NULL, "is_superuser" bool NOT NULL,
        "username" varchar(150) NOT NULL UNIQUE, "first_name" varchar(150) NOT NULL,
        "last_name" varchar(150) NOT NULL, "email" varchar(254) NOT NULL, "is_staff" bool NOT NULL,
        "is_active" bool NOT NULL, "date_joined" datetime NOT NULL, "peran" varchar(20) NOT NULL,
        "nip" varchar(25) NOT NULL, "telepon" varchar(25) NOT NULL,
        "opd_id" bigint NULL REFERENCES "inovasi_opd" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_periode": '''CREATE TABLE "inovasi_periode" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "tahun" integer unsigned NOT NULL UNIQUE CHECK ("tahun" >= 0), "window_buka" date NULL,
        "window_tutup" date NULL, "min_urusan_yandas" smallint unsigned NOT NULL CHECK ("min_urusan_yandas" >= 0),
        "aktif" bool NOT NULL, "catatan" text NOT NULL,
        "pembagi_minimal" smallint unsigned NOT NULL CHECK ("pembagi_minimal" >= 0))''',
    "inovasi_indikator": '''CREATE TABLE "inovasi_indikator" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "aspek" varchar(3) NOT NULL, "nomor" smallint unsigned NOT NULL CHECK ("nomor" >= 0),
        "sub" varchar(2) NOT NULL, "variabel" varchar(60) NOT NULL, "nama" varchar(200) NOT NULL,
        "bobot" decimal NOT NULL, "wajib" bool NOT NULL, "parameter_1" varchar(250) NOT NULL,
        "parameter_2" varchar(250) NOT NULL, "parameter_3" varchar(250) NOT NULL, "panduan" text NOT NULL,
        "aktif" bool NOT NULL,
        "periode_id" bigint NOT NULL REFERENCES "inovasi_periode" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_nilaispd": '''CREATE TABLE "inovasi_nilaispd" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "pilihan" smallint unsigned NOT NULL CHECK ("pilihan" >= 0), "keterangan" text NOT NULL,
        "tautan" varchar(500) NOT NULL, "diperbarui_pada" datetime NOT NULL,
        "diperbarui_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "indikator_id" bigint NOT NULL REFERENCES "inovasi_indikator" ("id") DEFERRABLE INITIALLY DEFERRED,
        "periode_id" bigint NOT NULL REFERENCES "inovasi_periode" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_berkasspd": '''CREATE TABLE "inovasi_berkasspd" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "berkas" varchar(100) NOT NULL, "nama_asli" varchar(255) NOT NULL, "diunggah_pada" datetime NOT NULL,
        "diunggah_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "nilai_id" bigint NOT NULL REFERENCES "inovasi_nilaispd" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_inovasi": '''CREATE TABLE "inovasi_inovasi" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "nama" varchar(250) NOT NULL, "tahapan" varchar(20) NOT NULL, "inisiator" varchar(25) NOT NULL,
        "nama_inisiator" varchar(200) NOT NULL, "klasifikasi" varchar(20) NOT NULL, "jenis" varchar(15) NOT NULL,
        "bentuk" varchar(20) NOT NULL, "urusan" varchar(100) NOT NULL, "lintang" decimal NULL, "bujur" decimal NULL,
        "asta_cita" varchar(2) NOT NULL, "pkpn_klaster" varchar(20) NOT NULL, "pkpn_program" varchar(200) NOT NULL,
        "mulai_uji_coba" date NULL, "mulai_penerapan" date NULL, "pengembangan_terbaru" date NULL,
        "rancang_bangun" text NOT NULL, "tujuan" text NOT NULL, "manfaat" text NOT NULL, "hasil" text NOT NULL,
        "anggaran" decimal NULL, "sumber_anggaran" varchar(100) NOT NULL, "pic_nama" varchar(120) NOT NULL,
        "pic_kontak" varchar(60) NOT NULL, "catatan_internal" text NOT NULL, "status" varchar(20) NOT NULL,
        "catatan_verifikasi" text NOT NULL, "diverifikasi_pada" datetime NULL, "diajukan_pada" datetime NULL,
        "dibuat_pada" datetime NOT NULL, "diperbarui_pada" datetime NOT NULL,
        "dibuat_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "diverifikasi_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "opd_id" bigint NOT NULL REFERENCES "inovasi_opd" ("id") DEFERRABLE INITIALLY DEFERRED,
        "periode_id" bigint NOT NULL REFERENCES "inovasi_periode" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_nilaisid": '''CREATE TABLE "inovasi_nilaisid" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "pilihan" smallint unsigned NOT NULL CHECK ("pilihan" >= 0), "basis_ukur" varchar(2) NOT NULL,
        "catatan" text NOT NULL, "tautan" varchar(500) NOT NULL, "verifikasi" varchar(15) NOT NULL,
        "catatan_verifikator" text NOT NULL, "diperbarui_pada" datetime NOT NULL,
        "diperbarui_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "diverifikasi_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "indikator_id" bigint NOT NULL REFERENCES "inovasi_indikator" ("id") DEFERRABLE INITIALLY DEFERRED,
        "inovasi_id" bigint NOT NULL REFERENCES "inovasi_inovasi" ("id") DEFERRABLE INITIALLY DEFERRED,
        "verifikasi_bukti_berkas" text NOT NULL CHECK ((JSON_VALID("verifikasi_bukti_berkas")
            OR "verifikasi_bukti_berkas" IS NULL)),
        "verifikasi_bukti_pilihan" smallint unsigned NOT NULL CHECK ("verifikasi_bukti_pilihan" >= 0),
        "verifikasi_bukti_tautan" varchar(500) NOT NULL, "nomor_dokumen" varchar(150) NOT NULL,
        "tanggal_dokumen" date NULL)''',
    "inovasi_berkassid": '''CREATE TABLE "inovasi_berkassid" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "berkas" varchar(100) NOT NULL, "nama_asli" varchar(255) NOT NULL, "diunggah_pada" datetime NOT NULL,
        "diunggah_oleh_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED,
        "nilai_id" bigint NOT NULL REFERENCES "inovasi_nilaisid" ("id") DEFERRABLE INITIALLY DEFERRED)''',
    "inovasi_logaktivitas": '''CREATE TABLE "inovasi_logaktivitas" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT,
        "aksi" varchar(60) NOT NULL, "objek" varchar(120) NOT NULL, "ringkasan" text NOT NULL,
        "waktu" datetime NOT NULL,
        "pengguna_id" bigint NULL REFERENCES "inovasi_user" ("id") DEFERRABLE INITIALLY DEFERRED)''',
}
# Kolom Esa Office datang belakangan (migrasi Django 0006+): basis data lama tidak punya.
DDL_ESA = (
    '''ALTER TABLE "inovasi_opd" ADD COLUMN "esa_id" varchar(100) NOT NULL DEFAULT \'\'''',
    '''ALTER TABLE "inovasi_user" ADD COLUMN "identity_provider" varchar(40) NOT NULL DEFAULT \'\'''',
    '''ALTER TABLE "inovasi_user" ADD COLUMN "external_subject" varchar(255) NOT NULL DEFAULT \'\'''',
)

HASH_ADMIN = buat_hash_django("sandi-admin-lama", "garamadmin", 1000)
HASH_OPERATOR = buat_hash_django("sandi-operator-lama", "garamoperator", 1000)


def _pengguna(id: int, username: str, **lain: Any) -> dict[str, Any]:
    dasar: dict[str, Any] = dict(
        id=id, password=HASH_OPERATOR, last_login=None, is_superuser=0, username=username, first_name="",
        last_name="", email="", is_staff=0, is_active=1, date_joined="2025-01-02 00:00:00", peran="operator",
        nip="", telepon="", opd_id=None, identity_provider="", external_subject="")
    dasar.update(lain)
    return dasar


def _indikator(id: int, aspek: str, nomor: int, sub: str, bobot: Any, **lain: Any) -> dict[str, Any]:
    dasar: dict[str, Any] = dict(
        id=id, aspek=aspek, nomor=nomor, sub=sub, variabel=f"Variabel {nomor}", nama=f"Indikator {nomor}{sub}",
        bobot=bobot, wajib=1, parameter_1="Tidak ada", parameter_2="Ada", parameter_3="Ada dan terintegrasi",
        panduan="", aktif=1, periode_id=2)
    dasar.update(lain)
    return dasar


def _inovasi(id: int, opd_id: int, **lain: Any) -> dict[str, Any]:
    dasar: dict[str, Any] = dict(
        id=id, nama=f"Inovasi {id}", tahapan="penerapan", inisiator="perangkat_daerah", nama_inisiator="Dinas",
        klasifikasi="perangkat_daerah", jenis="digital", bentuk="pelayanan_publik", urusan="Kesehatan",
        lintang=None, bujur=None, asta_cita="", pkpn_klaster="", pkpn_program="", mulai_uji_coba=None,
        mulai_penerapan=None, pengembangan_terbaru=None, rancang_bangun="", tujuan="", manfaat="", hasil="",
        anggaran=None, sumber_anggaran="", pic_nama="", pic_kontak="", catatan_internal="", status="draft",
        catatan_verifikasi="", diverifikasi_pada=None, diajukan_pada=None, dibuat_pada="2026-05-01 01:00:00",
        diperbarui_pada="2026-05-01 01:00:00", dibuat_oleh_id=None, diverifikasi_oleh_id=None, opd_id=opd_id,
        periode_id=2)
    dasar.update(lain)
    return dasar


def _nilai_sid(id: int, inovasi_id: int, indikator_id: int, **lain: Any) -> dict[str, Any]:
    dasar: dict[str, Any] = dict(
        id=id, pilihan=0, basis_ukur="", catatan="", tautan="", verifikasi="menunggu", catatan_verifikator="",
        diperbarui_pada="2026-05-02 01:30:00", diperbarui_oleh_id=None, diverifikasi_oleh_id=None,
        indikator_id=indikator_id, inovasi_id=inovasi_id, verifikasi_bukti_berkas="[]",
        verifikasi_bukti_pilihan=0, verifikasi_bukti_tautan="", nomor_dokumen="", tanggal_dokumen=None)
    dasar.update(lain)
    return dasar


def data_contoh() -> dict[str, list[dict[str, Any]]]:
    """Satu basis data Django kecil yang konsisten, bertipe seperti yang dibaca dari SQLite (bool = 0/1,
    desimal = float, waktu/tanggal = teks). Id sengaja tidak berurutan."""
    return {
        "inovasi_opd": [
            dict(id=1, kode="DINKES", nama="Dinas Kesehatan", singkatan="DINKES", esa_id="opd-001", aktif=1),
            dict(id=2, kode="DISDIK", nama="Dinas Pendidikan", singkatan="DISDIK", esa_id="", aktif=1),
            dict(id=7, kode="BAPPEDA", nama="Badan Perencanaan", singkatan="BAPPEDA", esa_id="", aktif=0),
        ],
        "inovasi_user": [
            _pengguna(1, "admin", password=HASH_ADMIN, is_superuser=1, is_staff=1, peran="admin",
                      last_login="2026-06-01 03:04:05.678901", email="admin@contoh.id"),
            _pengguna(2, "dinkes", first_name="Budi", last_name="Santoso", opd_id=1, nip="198001012005011001",
                      telepon="08123456789"),
            _pengguna(3, "verifikator", password="!AbCdEfGhIjKl", peran="verifikator"),
            _pengguna(4, "pengguna-esa", password="", opd_id=2, identity_provider="esa-office",
                      external_subject="sub-4"),
            _pengguna(5, "nonaktif", opd_id=2, is_active=0),
        ],
        "inovasi_periode": [
            dict(id=1, tahun=2025, window_buka=None, window_tutup=None, min_urusan_yandas=6, aktif=0,
                 catatan="", pembagi_minimal=14),
            dict(id=2, tahun=2026, window_buka="2026-01-01", window_tutup="2026-12-31", min_urusan_yandas=6,
                 aktif=1, catatan="periode berjalan", pembagi_minimal=14),
        ],
        "inovasi_indikator": [
            _indikator(1, "spd", 1, "", 1.5),
            _indikator(2, "sid", 16, "", 2.0),
            _indikator(3, "sid", 33, "a", 0.67),
        ],
        "inovasi_nilaispd": [
            dict(id=1, pilihan=3, keterangan="sesuai", tautan="https://contoh.id/rpjmd",
                 diperbarui_pada="2026-05-01 02:00:00.123456", diperbarui_oleh_id=1, indikator_id=1, periode_id=2),
        ],
        "inovasi_berkasspd": [
            dict(id=1, berkas="spd/2026/tok1-rpjmd.pdf", nama_asli="rpjmd.pdf",
                 diunggah_pada="2026-05-01 02:05:00", diunggah_oleh_id=1, nilai_id=1),
        ],
        "inovasi_inovasi": [
            _inovasi(1, 1, nama="Layanan Cepat", lintang=-10.712345, bujur=123.123456, asta_cita="4",
                     anggaran=150000000.0, status="terverifikasi", mulai_uji_coba="2024-01-15",
                     mulai_penerapan="2024-06-01", dibuat_oleh_id=2, diverifikasi_oleh_id=3,
                     diajukan_pada="2026-05-02 01:00:00", diverifikasi_pada="2026-05-03 01:00:00",
                     tujuan="Mempercepat layanan"),
            _inovasi(2, 2),
        ],
        "inovasi_nilaisid": [
            _nilai_sid(1, 1, 2, pilihan=2, verifikasi="diterima", verifikasi_bukti_berkas="[1]",
                       verifikasi_bukti_pilihan=2, diperbarui_oleh_id=2, diverifikasi_oleh_id=3,
                       nomor_dokumen="No. 1/2024", tanggal_dokumen="2024-02-01"),
            _nilai_sid(2, 1, 3),
        ],
        "inovasi_berkassid": [
            dict(id=1, berkas="bukti/2026/DINKES/1/tok2-perbup.pdf", nama_asli="perbup.pdf",
                 diunggah_pada="2026-05-02 01:20:00", diunggah_oleh_id=2, nilai_id=1),
        ],
        "inovasi_logaktivitas": [
            dict(id=1, aksi="masuk", objek="admin", ringkasan="", waktu="2026-06-01 03:04:05", pengguna_id=1),
            dict(id=2, aksi="ubah", objek="inovasi#1", ringkasan="judul", waktu="2026-06-01 03:10:00",
                 pengguna_id=2),
            dict(id=3, aksi="sistem", objek="", ringkasan="", waktu="2026-06-01 04:00:00", pengguna_id=None),
        ],
    }


def bangun_sqlite(jalur: Path, data: dict[str, list[dict[str, Any]]], *, dengan_esa: bool = True) -> Path:
    """Tulis ``data`` ke SQLite berskema Django. ``dengan_esa=False``: skema sebelum kolom Esa Office."""
    jalur.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(jalur)
    try:
        for sql in DDL_DJANGO.values():
            con.execute(sql)
        if dengan_esa:
            for sql in DDL_ESA:
                con.execute(sql)
        for tabel, baris in data.items():
            ada = [r[1] for r in con.execute(f'PRAGMA table_info("{tabel}")')]
            for b in baris:
                isi = {c: v for c, v in b.items() if c in ada}
                con.execute(f'INSERT INTO "{tabel}" ({", ".join(isi)}) VALUES ({", ".join("?" * len(isi))})',
                            list(isi.values()))
        con.commit()
    finally:
        con.close()
    return jalur


def jadikan_tipe_pg(data: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Tipe yang dikembalikan asyncpg dari PostgreSQL: bool, Decimal, datetime beraturan zona, date, JSON terurai."""
    hasil: dict[str, list[dict[str, Any]]] = {}
    for spek in md.SPESIFIKASI:
        peta = {(kol.sumber or kol.nama): kol for kol in spek.kolom if not kol.hitung}
        baru = []
        for m in data[spek.sumber]:
            b = dict(m)
            for nama, kol in peta.items():
                v = b.get(nama)
                if v is None:
                    continue
                if kol.tipe == "bool":
                    b[nama] = bool(v)
                elif kol.tipe == "desimal":
                    b[nama] = Decimal(str(v))
                elif kol.tipe == "waktu":
                    b[nama] = datetime.fromisoformat(v).replace(tzinfo=timezone.utc)
                elif kol.tipe == "tanggal":
                    b[nama] = date.fromisoformat(v)
                elif kol.tipe == "daftar_int":
                    b[nama] = json.loads(v)
            baru.append(b)
        hasil[spek.sumber] = baru
    return hasil


def jalankan(mod: Any = None, *, potong: bool = False) -> md.Hasil:
    data = data_contoh()
    if mod is not None:
        mod(data)
    return md.ubah(data, potong=potong)


def pesan(hasil: md.Hasil, level: str = "galat") -> list[str]:
    return [m.pesan for m in hasil.laporan.masalah(level)]


def baris(hasil: md.Hasil, tabel: str, id: int) -> dict[str, Any]:
    return next(b for b in hasil.tabel[tabel] if b["id"] == id)


def teks_laporan(hasil: md.Hasil) -> str:
    keluar: list[str] = []
    md.cetak_laporan(hasil.laporan, keluar.append)
    return "\n".join(keluar)


# ======================================================================= jalur mulus

def test_data_contoh_sendiri_sah():
    hasil = jalankan()
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert hasil.laporan.masalah("peringatan") == []


def test_semua_baris_pindah_dengan_id_yang_sama():
    data = data_contoh()
    hasil = md.ubah(data)
    for spek in md.SPESIFIKASI:
        assert [b["id"] for b in hasil.tabel[spek.tujuan]] == [m["id"] for m in data[spek.sumber]], spek.tujuan
        assert hasil.laporan.sumber[spek.tujuan] == hasil.laporan.tujuan[spek.tujuan] == len(data[spek.sumber])


def test_tiap_baris_memuat_persis_kolom_tabel_tujuan():
    hasil = jalankan()
    for spek in md.SPESIFIKASI:
        nama_kolom = {kol.nama for kol in spek.kolom}
        for b in hasil.tabel[spek.tujuan]:
            assert set(b) == nama_kolom, (spek.tujuan, set(b) ^ nama_kolom)


def test_tipe_nilai_sesuai_tipe_kolom():
    """Tipe Python yang diminta asyncpg: Decimal untuk numeric, date (bukan datetime) untuk date,
    datetime beraturan zona untuk timestamptz, bool untuk boolean, list untuk JSONB."""
    hasil = jalankan()
    for spek in md.SPESIFIKASI:
        for b in hasil.tabel[spek.tujuan]:
            for kol in spek.kolom:
                v = b[kol.nama]
                if v is None:
                    assert kol.boleh_null, (spek.tujuan, kol.nama)
                elif kol.tipe == "int":
                    assert type(v) is int, (spek.tujuan, kol.nama)
                elif kol.tipe in ("str", "teks"):
                    assert type(v) is str, (spek.tujuan, kol.nama)
                elif kol.tipe == "bool":
                    assert type(v) is bool, (spek.tujuan, kol.nama)
                elif kol.tipe == "tanggal":
                    assert type(v) is date, (spek.tujuan, kol.nama)
                elif kol.tipe == "waktu":
                    assert type(v) is datetime and v.utcoffset() is not None, (spek.tujuan, kol.nama)
                elif kol.tipe == "desimal":
                    assert type(v) is Decimal and v.as_tuple().exponent == -kol.skala, (spek.tujuan, kol.nama)
                elif kol.tipe == "daftar_int":
                    assert type(v) is list and all(type(x) is int for x in v), (spek.tujuan, kol.nama)


def test_nilai_nilai_kunci_pindah_dengan_benar():
    hasil = jalankan()
    inovasi = baris(hasil, "inovasi", 1)
    assert inovasi["lintang"] == Decimal("-10.712345") and inovasi["bujur"] == Decimal("123.123456")
    assert inovasi["anggaran"] == Decimal("150000000.00")
    assert inovasi["mulai_uji_coba"] == date(2024, 1, 15) and inovasi["pengembangan_terbaru"] is None
    assert inovasi["diajukan_pada"] == datetime(2026, 5, 2, 1, 0, tzinfo=timezone.utc)
    assert baris(hasil, "inovasi", 2)["lintang"] is None and baris(hasil, "inovasi", 2)["anggaran"] is None
    assert baris(hasil, "nilai_spd", 1)["diperbarui_pada"] == datetime(2026, 5, 1, 2, 0, 0, 123456, tzinfo=timezone.utc)
    assert baris(hasil, "indikator", 2)["bobot"] == Decimal("2.00") and baris(hasil, "indikator", 3)["bobot"] == Decimal("0.67")
    assert baris(hasil, "indikator", 1)["wajib"] is True
    assert baris(hasil, "opd", 7)["aktif"] is False and baris(hasil, "opd", 1)["esa_id"] == "opd-001"
    assert baris(hasil, "periode", 2)["window_buka"] == date(2026, 1, 1) and baris(hasil, "periode", 1)["window_buka"] is None
    assert baris(hasil, "nilai_sid", 1)["verifikasi_bukti_berkas"] == [1]
    assert baris(hasil, "nilai_sid", 1)["tanggal_dokumen"] == date(2024, 2, 1)
    assert baris(hasil, "berkas_sid", 1)["berkas"] == "bukti/2026/DINKES/1/tok2-perbup.pdf"     # kunci berkas apa adanya
    assert baris(hasil, "log_aktivitas", 3)["pengguna_id"] is None


def test_pengguna_nama_gabungan_hash_dan_waktu():
    hasil = jalankan()
    admin, operator, verifikator, esa, nonaktif = (baris(hasil, "pengguna", i) for i in range(1, 6))
    assert operator["nama"] == "Budi Santoso" and admin["nama"] == ""
    assert admin["password_hash"] == HASH_ADMIN and operator["password_hash"] == HASH_OPERATOR
    assert verifikator["password_hash"] is None                  # "!..." = kata sandi tak dapat dipakai
    assert esa["password_hash"] is None                          # kosong
    assert (esa["identity_provider"], esa["external_subject"]) == ("esa-office", "sub-4")
    assert admin["terakhir_masuk"] == datetime(2026, 6, 1, 3, 4, 5, 678901, tzinfo=timezone.utc)
    assert operator["terakhir_masuk"] is None
    assert admin["dibuat_pada"] == datetime(2025, 1, 2, tzinfo=timezone.utc)
    assert (admin["is_superuser"], admin["is_staff"], nonaktif["is_active"]) == (True, True, False)
    assert operator["opd_id"] == 1 and verifikator["opd_id"] is None


def test_hash_pbkdf2_yang_dibawa_masih_bisa_dipakai_masuk():
    """Inti migrasi akun: kata sandi lama tetap berlaku (lalu diganti Argon2 saat login di aplikasi)."""
    hasil = jalankan()
    pemeriksa = DjangoPBKDF2Hasher()
    assert pemeriksa.verify("sandi-admin-lama", baris(hasil, "pengguna", 1)["password_hash"])
    assert pemeriksa.verify("sandi-operator-lama", baris(hasil, "pengguna", 2)["password_hash"])
    assert not pemeriksa.verify("salah", baris(hasil, "pengguna", 1)["password_hash"])


def test_ubah_tidak_mengubah_masukan():
    data = data_contoh()
    salinan = copy.deepcopy(data)
    md.ubah(data)
    md.ubah(data, potong=True)
    assert data == salinan


def test_tipe_asal_postgresql_dan_sqlite_menghasilkan_baris_yang_sama():
    data = data_contoh()
    assert md.ubah(jadikan_tipe_pg(data)).tabel == md.ubah(data).tabel


def test_skema_lama_tanpa_kolom_esa_memakai_nilai_bawaan():
    data = data_contoh()
    for b in data["inovasi_opd"]:
        del b["esa_id"]
    for b in data["inovasi_user"]:
        del b["identity_provider"], b["external_subject"]
    hasil = md.ubah(data)
    assert not hasil.laporan.ada_galat
    assert {b["esa_id"] for b in hasil.tabel["opd"]} == {""}
    assert {(b["identity_provider"], b["external_subject"]) for b in hasil.tabel["pengguna"]} == {("", "")}


def test_kolom_opsional_yang_hilang_diisi_bawaan_tetapi_kolom_wajib_tidak():
    def mod(d):
        for b in d["inovasi_periode"]:
            del b["catatan"], b["window_buka"]
        for b in d["inovasi_indikator"]:
            del b["panduan"], b["wajib"]
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert {(b["catatan"], b["window_buka"]) for b in hasil.tabel["periode"]} == {("", None)}
    assert {(b["panduan"], b["wajib"]) for b in hasil.tabel["indikator"]} == {("", False)}

    def tanpa_kode(d):
        for b in d["inovasi_opd"]:
            del b["kode"]
    assert "opd.kode: kosong padahal wajib diisi" in pesan(jalankan(tanpa_kode))


@pytest.mark.parametrize("mentah", [40000, -5, "banyak", None, 3.5])
def test_kolom_periode_warisan_diabaikan_walau_isinya_rusak(mentah):
    """``pembagi_minimal`` dan ``min_urusan_yandas`` di Django hanya informatif (bawaan 14 dan 6): parameter IID
    periode diturunkan dari tahunnya, dan isi sumbernya -- sah atau tidak -- tidak pernah menjadi galat."""
    hasil = jalankan(_set("inovasi_periode", 0, pembagi_minimal=mentah, min_urusan_yandas=mentah))
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert all(set(b) == {"id", "tahun", "window_buka", "window_tutup", "aktif", "catatan",
                          "pembagi_minimal", "min_urusan_yandas"} for b in hasil.tabel["periode"])
    assert hasil.tabel["periode"] == jalankan().tabel["periode"]


def test_parameter_iid_periode_diturunkan_dari_tahunnya():
    """Juknis IID: pembagi minimal dan minimal urusan wajib pelayanan dasar naik tiap tahun (2025: 10/3,
    2026: 12/5, 2027: 14/6, ...); tahun di luar tabel memakai tahun terdekat. Nilai Django (14/6) diabaikan."""
    def mod(d):
        d["inovasi_periode"].append(dict(id=3, tahun=2027, window_buka=None, window_tutup=None,
                                         min_urusan_yandas=6, aktif=0, catatan="", pembagi_minimal=14))
        d["inovasi_periode"].append(dict(id=4, tahun=2035, window_buka=None, window_tutup=None,
                                         min_urusan_yandas=1, aktif=0, catatan="", pembagi_minimal=1))
        d["inovasi_periode"].append(dict(id=5, tahun=2020, window_buka=None, window_tutup=None,
                                         min_urusan_yandas=99, aktif=0, catatan="", pembagi_minimal=99))
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    parameter = {b["tahun"]: (b["pembagi_minimal"], b["min_urusan_yandas"]) for b in hasil.tabel["periode"]}
    assert parameter == {2025: (10, 3), 2026: (12, 5), 2027: (14, 6), 2035: (18, 6), 2020: (10, 3)}
    assert all(parameter[t] == iga.parameter_iid(t) for t in parameter)


def test_operator_berkata_sandi_lokal_ditandai_admin_opd():
    """Akun operator resmi OPD (kata sandi lokal, tak tertaut Esa Office) = Admin OPD; akun tertaut Esa Office,
    admin, dan verifikator tidak: Admin OPD hanya relevan bagi operator dan diatur admin untuk akun SSO."""
    hasil = jalankan()
    assert {b["username"]: b["is_admin_opd"] for b in hasil.tabel["pengguna"]} == {
        "admin": False, "dinkes": True, "verifikator": False, "pengguna-esa": False, "nonaktif": True}


def test_operator_tertaut_esa_office_bukan_admin_opd_walau_punya_sandi_lokal():
    hasil = jalankan(_set("inovasi_user", 1, identity_provider="esa-office", external_subject="sub-2"))
    assert baris(hasil, "pengguna", 2)["is_admin_opd"] is False


def test_nilai_spd_warisan_tanpa_opd_dan_belum_diverifikasi():
    """Nilai SPD Pedoman IGA tingkat daerah ikut pindah, tetapi tanpa Perangkat Daerah dan berstatus
    'menunggu': kolom-kolom baru itu tidak ada di Django dan terisi nilai bawaannya."""
    def mod(d):
        d["inovasi_indikator"].append(_indikator(4, "spd", 2, "", 1.0))
        d["inovasi_nilaispd"].append(dict(
            id=2, pilihan=0, keterangan="", tautan="", diperbarui_pada="2026-05-01 02:00:00",
            diperbarui_oleh_id=None, indikator_id=4, periode_id=2))
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    satu, dua = baris(hasil, "nilai_spd", 1), baris(hasil, "nilai_spd", 2)
    assert (satu["pilihan"], satu["keterangan"], satu["tautan"]) == (3, "sesuai", "https://contoh.id/rpjmd")
    for b in (satu, dua):
        assert b["opd_id"] is None
        assert (b["verifikasi"], b["catatan_verifikator"], b["diverifikasi_oleh_id"]) == (k.MENUNGGU, "", None)
        assert (b["verifikasi_bukti_berkas"], b["verifikasi_bukti_tautan"], b["verifikasi_bukti_pilihan"]) \
            == ([], "", 0)
    assert satu["verifikasi_bukti_berkas"] is not dua["verifikasi_bukti_berkas"]      # bawaan disalin per baris
    assert baris(hasil, "berkas_spd", 1)["nilai_id"] == 1                              # berkas buktinya ikut


def test_penomoran_indikator_mengikuti_juknis_iipd():
    hasil = jalankan()
    assert not hasil.laporan.ada_galat, pesan(hasil)
    spd, sid16, sid33a = (baris(hasil, "indikator", i) for i in (1, 2, 3))
    assert (spd["aspek"], spd["nomor"], spd["aktif"]) == ("spd", 1, True)          # SPD pemda: nomor dan status tetap
    assert (sid16["nomor"], sid16["sub"], sid16["aktif"]) == (1, "", True)
    assert (sid33a["nomor"], sid33a["sub"]) == (33 - iga.SELISIH_NOMOR_SID, "a")
    assert {b["aspek"] for b in hasil.tabel["indikator"]} == {"spd", "sid"}        # spd_pd belum ada di Django
    catatan = [p for p in pesan(hasil, "info") if "Satuan Perangkat Daerah" in p]
    assert len(catatan) == 1 and "`indikator-muat`" in catatan[0]


def test_tanpa_indikator_tak_ada_catatan_tentang_satuan_perangkat_daerah():
    assert not [p for p in pesan(md.ubah({}), "info") if "Satuan Perangkat Daerah" in p]


@pytest.mark.parametrize("lama,baru", [(16, 1), (17, 2), (33, 18), (35, 20)])
def test_nomor_sid_pedoman_iga_16_sampai_35_menjadi_1_sampai_20(lama, baru):
    hasil = jalankan(_set("inovasi_indikator", 1, nomor=lama))
    assert baris(hasil, "indikator", 2)["nomor"] == baru
    assert hasil.laporan.masalah("peringatan") == []


@pytest.mark.parametrize("nomor", [1, 15, 36, 99])
def test_nomor_sid_di_luar_16_sampai_35_dibiarkan_dengan_peringatan(nomor):
    hasil = jalankan(_set("inovasi_indikator", 1, nomor=nomor))
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert baris(hasil, "indikator", 2)["nomor"] == nomor
    assert any("nomor SID di luar 16-35" in p for p in pesan(hasil, "peringatan"))


def test_indikator_spd_pemda_tetap_bernomor_1_sampai_15_dan_statusnya_dibawa():
    """Berbeda dengan SID, SPD pemda tidak dinomori ulang dan tidak diarsipkan: ia tetap dinilai (IID)."""
    def mod(d):
        d["inovasi_indikator"][0]["aktif"] = 0
        d["inovasi_indikator"].append(_indikator(4, "spd", 15, "", 1.0, aktif=1))
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert hasil.laporan.masalah("peringatan") == []
    assert [(b["nomor"], b["aktif"]) for b in hasil.tabel["indikator"] if b["aspek"] == "spd"] \
        == [(1, False), (15, True)]


def test_indikator_sid_nonaktif_tetap_nonaktif_sesudah_penomoran_ulang():
    hasil = jalankan(_set("inovasi_indikator", 1, aktif=0))
    assert (baris(hasil, "indikator", 2)["nomor"], baris(hasil, "indikator", 2)["aktif"]) == (1, False)


def test_tabel_kosong_tak_apa_apa():
    hasil = md.ubah({})
    assert not hasil.laporan.ada_galat
    assert all(hasil.tabel[nama] == [] for nama in md.URUTAN)


# ======================================================================= galat yang memblokir

def _set(tabel: str, indeks: int, **nilai: Any):
    def mod(d):
        d[tabel][indeks].update(nilai)
    return mod


def _salin_baris(tabel: str, indeks: int, **nilai: Any):
    def mod(d):
        baru = dict(d[tabel][indeks])
        baru.update(nilai)
        d[tabel].append(baru)
    return mod


def _hapus_kolom(tabel: str, kolom: str):
    def mod(d):
        for b in d[tabel]:
            b.pop(kolom, None)
    return mod


GALAT = [
    ("opd-kode-null", _set("inovasi_opd", 0, kode=None), "opd.kode: kosong padahal wajib diisi"),
    ("opd-kode-kosong", _set("inovasi_opd", 0, kode=""), "opd: kode kosong"),
    ("opd-kode-kembar", _set("inovasi_opd", 1, kode="DINKES"), "opd: (kode) kembar"),
    ("opd-esa-id-kembar", _set("inovasi_opd", 1, esa_id="opd-001"), "opd: (esa_id) kembar"),
    ("opd-id-nol", _set("inovasi_opd", 0, id=0), "opd.id: di luar rentang"),
    ("opd-id-negatif", _set("inovasi_opd", 0, id=-3), "opd.id: di luar rentang"),
    ("opd-id-pecahan", _set("inovasi_opd", 0, id=2.5), "opd.id: bukan bilangan bulat"),
    ("opd-id-teks", _set("inovasi_opd", 0, id="abc"), "opd.id: bukan bilangan bulat"),
    ("opd-aktif-bukan-boolean", _set("inovasi_opd", 0, aktif="mungkin"), "opd.aktif: bukan boolean"),
    ("opd-aktif-angka-2", _set("inovasi_opd", 0, aktif=2), "opd.aktif: bukan boolean"),
    ("opd-nama-terlalu-panjang", _set("inovasi_opd", 0, nama="x" * 151), "opd.nama: teks lebih panjang dari 150"),
    ("pengguna-peran-asing", _set("inovasi_user", 1, peran="superadmin"), "pengguna.peran: nilai tak dikenal"),
    ("pengguna-username-null", _set("inovasi_user", 1, username=None), "pengguna.username: kosong padahal"),
    ("pengguna-username-kosong", _set("inovasi_user", 1, username=""), "pengguna: username kosong"),
    ("pengguna-username-kembar", _set("inovasi_user", 1, username="admin"), "pengguna: (username) kembar"),
    ("pengguna-identitas-kembar",
     _set("inovasi_user", 1, identity_provider="esa-office", external_subject="sub-4"),
     "pengguna: (identity_provider, external_subject) kembar"),
    ("pengguna-opd-tak-ada", _set("inovasi_user", 1, opd_id=99), "pengguna.opd_id: merujuk opd yang tak ada"),
    ("pengguna-waktu-rusak", _set("inovasi_user", 1, date_joined="kemarin"), "pengguna.dibuat_pada: bukan tanggal-waktu"),
    ("pengguna-waktu-null", _set("inovasi_user", 1, date_joined=None), "pengguna.dibuat_pada: kosong padahal"),
    ("pengguna-nama-gabungan-terlalu-panjang", _set("inovasi_user", 1, first_name="A" * 150, last_name="B" * 150),
     "pengguna.nama: teks lebih panjang dari 200"),
    ("periode-dua-aktif", _set("inovasi_periode", 0, aktif=1), "periode: lebih dari satu periode aktif"),
    ("periode-tahun-kembar", _set("inovasi_periode", 0, tahun=2026), "periode: (tahun) kembar"),
    ("periode-tahun-nol", _set("inovasi_periode", 0, tahun=0), "periode.tahun: di luar rentang"),
    ("periode-tanggal-rusak", _set("inovasi_periode", 1, window_buka="bukan-tanggal"),
     "periode.window_buka: bukan tanggal"),
    ("indikator-aspek-asing", _set("inovasi_indikator", 0, aspek="xyz"), "indikator.aspek: nilai tak dikenal"),
    ("indikator-kunci-kembar", _salin_baris("inovasi_indikator", 0, id=9),
     "indikator: (periode_id, aspek, nomor, sub) kembar"),
    ("indikator-sid-kembar-sesudah-penomoran-ulang", _salin_baris("inovasi_indikator", 1, id=9),
     "indikator: (periode_id, aspek, nomor, sub) kembar"),
    ("indikator-nomor-bentrok-dengan-hasil-penomoran-ulang",         # SID 16 -> 1, bentrok dengan SID 1 yang tak diubah
     _salin_baris("inovasi_indikator", 1, id=9, nomor=1), "indikator: (periode_id, aspek, nomor, sub) kembar"),
    ("indikator-nomor-terlalu-besar", _set("inovasi_indikator", 0, nomor=40000), "indikator.nomor: di luar rentang"),
    ("indikator-bobot-100", _set("inovasi_indikator", 0, bobot=100), "indikator.bobot: di luar rentang kolom"),
    ("indikator-bobot-bukan-angka", _set("inovasi_indikator", 0, bobot="banyak"), "indikator.bobot: bukan angka"),
    ("indikator-bobot-nan", _set("inovasi_indikator", 0, bobot=float("nan")), "indikator.bobot: bukan angka terhingga"),
    ("indikator-periode-tak-ada", _set("inovasi_indikator", 0, periode_id=9), "indikator.periode_id: merujuk periode"),
    ("indikator-nomor-nol", _set("inovasi_indikator", 0, nomor=0), "indikator.nomor: di luar rentang"),
    ("nilai-spd-pilihan-4", _set("inovasi_nilaispd", 0, pilihan=4), "nilai_spd.pilihan: di luar rentang 0..3"),
    ("nilai-spd-pilihan-negatif", _set("inovasi_nilaispd", 0, pilihan=-1), "nilai_spd.pilihan: di luar rentang 0..3"),
    ("nilai-spd-indikator-tak-ada", _set("inovasi_nilaispd", 0, indikator_id=99),
     "nilai_spd.indikator_id: merujuk indikator"),
    ("berkas-spd-nilai-tak-ada", _set("inovasi_berkasspd", 0, nilai_id=99), "berkas_spd.nilai_id: merujuk nilai_spd"),
    ("berkas-spd-berkas-null", _set("inovasi_berkasspd", 0, berkas=None), "berkas_spd.berkas: kosong padahal"),
    ("inovasi-status-asing", _set("inovasi_inovasi", 0, status="selesai"), "inovasi.status: nilai tak dikenal"),
    ("inovasi-opd-tak-ada", _set("inovasi_inovasi", 0, opd_id=99), "inovasi.opd_id: merujuk opd"),
    ("inovasi-lintang-di-luar-kolom", _set("inovasi_inovasi", 0, lintang=1000.0), "inovasi.lintang: di luar rentang kolom"),
    ("inovasi-bujur-bukan-angka", _set("inovasi_inovasi", 0, bujur="timur"), "inovasi.bujur: bukan angka"),
    ("inovasi-anggaran-terlalu-besar", _set("inovasi_inovasi", 0, anggaran=1e13), "inovasi.anggaran: di luar rentang kolom"),
    ("inovasi-tanggal-rusak", _set("inovasi_inovasi", 0, mulai_penerapan="31/12/2024"), "inovasi.mulai_penerapan: bukan tanggal"),
    ("inovasi-urusan-terlalu-panjang", _set("inovasi_inovasi", 0, urusan="u" * 256), "inovasi.urusan: teks lebih panjang dari 255"),
    ("nilai-sid-verifikasi-asing", _set("inovasi_nilaisid", 0, verifikasi="mungkin"), "nilai_sid.verifikasi: nilai tak dikenal"),
    ("nilai-sid-pilihan-4", _set("inovasi_nilaisid", 0, pilihan=4), "nilai_sid.pilihan: di luar rentang 0..3"),
    ("nilai-sid-inovasi-tak-ada", _set("inovasi_nilaisid", 0, inovasi_id=99), "nilai_sid.inovasi_id: merujuk inovasi"),
    ("nilai-sid-kembar", _salin_baris("inovasi_nilaisid", 0, id=3), "nilai_sid: (inovasi_id, indikator_id) kembar"),
    ("berkas-sid-nilai-tak-ada", _set("inovasi_berkassid", 0, nilai_id=99), "berkas_sid.nilai_id: merujuk nilai_sid"),
    ("log-aksi-null", _set("inovasi_logaktivitas", 0, aksi=None), "log_aktivitas.aksi: kosong padahal"),
    ("log-waktu-rusak", _set("inovasi_logaktivitas", 0, waktu="nanti"), "log_aktivitas.waktu: bukan tanggal-waktu"),
    ("format-lama-nilai-spd", _set("inovasi_nilaispd", 0, berkas="bukti.pdf"), "inovasi_nilaispd masih berformat lama"),
    ("format-lama-nilai-sid", _set("inovasi_nilaisid", 0, berkas="bukti.pdf"), "inovasi_nilaisid masih berformat lama"),
]


@pytest.mark.parametrize("mod,potongan", [pytest.param(m, p, id=i) for i, m, p in GALAT])
def test_galat_terdeteksi_dan_memblokir_pemuatan(mod, potongan):
    hasil = jalankan(mod)
    assert hasil.laporan.ada_galat
    assert any(potongan in p for p in pesan(hasil)), pesan(hasil)


def test_data_sah_tidak_menghasilkan_galat_palsu():
    """Pasangan dari tabel di atas: kasus yang MIRIP galat tetapi sah tidak boleh ditolak."""
    def mod(d):
        d["inovasi_opd"][1]["esa_id"] = ""                     # esa_id kosong boleh kembar
        d["inovasi_opd"][2]["esa_id"] = ""
        d["inovasi_user"][3]["external_subject"] = ""          # identitas kosong boleh kembar
        d["inovasi_user"][4]["identity_provider"] = "esa-office"
        d["inovasi_nilaispd"][0]["pilihan"] = 3                # batas atas SPD pemda (IID: 0-3)
        d["inovasi_nilaisid"][0]["pilihan"] = 3                # batas atas
        d["inovasi_inovasi"][0]["lintang"] = 90.0
        d["inovasi_inovasi"][0]["bujur"] = -180.0
        d["inovasi_inovasi"][0]["anggaran"] = 9999999999999.99
        d["inovasi_indikator"][0]["bobot"] = 99.99
        d["inovasi_opd"][0]["nama"] = "x" * 150
        d["inovasi_inovasi"][0]["urusan"] = "u" * 255
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert baris(hasil, "inovasi", 1)["anggaran"] == Decimal("9999999999999.99")


def test_galat_pada_satu_baris_tidak_menimbulkan_galat_susulan_pada_anaknya():
    """OPD#1 gagal diubah; pengguna dan inovasi yang merujuknya tidak ikut dilaporkan 'merujuk opd yang tak ada'."""
    hasil = jalankan(_set("inovasi_opd", 0, kode=None))
    galat = pesan(hasil)
    assert galat == ["opd.kode: kosong padahal wajib diisi"]
    assert [b["id"] for b in hasil.tabel["opd"]] == [2, 7]                 # barisnya tidak ikut
    assert [b["id"] for b in hasil.tabel["pengguna"]] == [1, 2, 3, 4, 5]    # anak-anaknya tetap diubah


def test_baris_yang_gagal_tidak_masuk_hasil():
    hasil = jalankan(_set("inovasi_user", 1, first_name="A" * 150, last_name="B" * 150))
    assert [b["id"] for b in hasil.tabel["pengguna"]] == [1, 3, 4, 5]
    assert hasil.laporan.sumber["pengguna"] == 5 and hasil.laporan.tujuan["pengguna"] == 4


def test_galat_dikelompokkan_dengan_contoh_baris():
    def mod(d):
        d["inovasi_opd"][0]["nama"] = "x" * 151
        d["inovasi_opd"][1]["nama"] = "y" * 151
    hasil = jalankan(mod)
    [m] = hasil.laporan.masalah("galat")
    assert m.jumlah == 2 and m.contoh == ["opd#1", "opd#2"]


# ======================================================================= pemotongan

def test_potong_memotong_teks_dan_menandainya_peringatan():
    panjang = "abcdefghij" * 20                                    # 200 karakter
    hasil = jalankan(_set("inovasi_opd", 0, nama=panjang), potong=True)
    assert not hasil.laporan.ada_galat
    assert baris(hasil, "opd", 1)["nama"] == panjang[:150]
    assert "opd.nama: teks dipotong menjadi 150 karakter" in pesan(hasil, "peringatan")


def test_potong_nama_gabungan_pengguna():
    hasil = jalankan(_set("inovasi_user", 1, first_name="A" * 150, last_name="B" * 150), potong=True)
    assert not hasil.laporan.ada_galat
    nama = baris(hasil, "pengguna", 2)["nama"]
    assert len(nama) == 200 and nama == ("A" * 150 + " " + "B" * 150)[:200]


def test_potong_tidak_mengubah_teks_yang_muat():
    hasil = jalankan(potong=True)
    assert hasil.tabel == jalankan().tabel and hasil.laporan.masalah("peringatan") == []


def test_potong_tidak_menyelamatkan_galat_jenis_lain():
    hasil = jalankan(_set("inovasi_nilaispd", 0, pilihan=9), potong=True)
    assert hasil.laporan.ada_galat


def test_potong_tidak_pernah_memotong_hash_kata_sandi():
    """Hash PBKDF2 yang terlalu panjang dianggap rusak (tanpa kata sandi), tidak dipotong menjadi hash palsu."""
    panjang = f"pbkdf2_sha256$1000$garam${'a' * 300}"
    hasil = jalankan(_set("inovasi_user", 1, password=panjang), potong=True)
    assert baris(hasil, "pengguna", 2)["password_hash"] is None
    assert any("hash PBKDF2 rusak" in p for p in pesan(hasil, "peringatan"))


# ======================================================================= pembersihan dan konversi

def test_karakter_nul_dibuang_karena_postgresql_menolaknya():
    def mod(d):
        d["inovasi_inovasi"][0]["tujuan"] = "a\x00b"             # kolom Text
        d["inovasi_inovasi"][0]["nama"] = "n\x00ama"             # kolom String
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat
    assert baris(hasil, "inovasi", 1)["tujuan"] == "ab" and baris(hasil, "inovasi", 1)["nama"] == "nama"
    info = pesan(hasil, "info")
    assert any("inovasi.tujuan: karakter NUL dibuang" in p for p in info)
    assert any("inovasi.nama: karakter NUL dibuang" in p for p in info)


@pytest.mark.parametrize("mentah,hasil", [
    (1, True), (0, False), (True, True), (False, False), ("1", True), ("0", False), ("t", True), ("f", False),
    ("True", True), ("false", False), (" yes ", True),
])
def test_boolean_dari_berbagai_penyimpanan(mentah, hasil):
    assert baris(jalankan(_set("inovasi_opd", 0, aktif=mentah)), "opd", 1)["aktif"] is hasil


@pytest.mark.parametrize("mentah,diharapkan", [
    ("2026-05-01 02:00:00", datetime(2026, 5, 1, 2, tzinfo=timezone.utc)),
    ("2026-05-01T02:00:00", datetime(2026, 5, 1, 2, tzinfo=timezone.utc)),
    ("2026-05-01 02:00:00.5", datetime(2026, 5, 1, 2, 0, 0, 500000, tzinfo=timezone.utc)),
    ("2026-05-01 10:00:00+08:00", datetime(2026, 5, 1, 2, tzinfo=timezone.utc)),
    (datetime(2026, 5, 1, 2), datetime(2026, 5, 1, 2, tzinfo=timezone.utc)),                 # naif dianggap UTC
    (datetime(2026, 5, 1, 10, tzinfo=timezone(timedelta(hours=8))), datetime(2026, 5, 1, 2, tzinfo=timezone.utc)),
])
def test_waktu_naif_dianggap_utc_dan_yang_beraturan_zona_dipertahankan(mentah, diharapkan):
    waktu = baris(jalankan(_set("inovasi_logaktivitas", 0, waktu=mentah)), "log_aktivitas", 1)["waktu"]
    assert waktu == diharapkan and waktu.utcoffset() is not None


@pytest.mark.parametrize("mentah,diharapkan", [
    ("2026-05-01", date(2026, 5, 1)), ("2026-05-01 00:00:00", date(2026, 5, 1)),
    (date(2026, 5, 1), date(2026, 5, 1)), (datetime(2026, 5, 1, 23, 59), date(2026, 5, 1)),
])
def test_tanggal_dari_berbagai_penyimpanan(mentah, diharapkan):
    tanggal = baris(jalankan(_set("inovasi_periode", 1, window_buka=mentah)), "periode", 2)["window_buka"]
    assert type(tanggal) is date and tanggal == diharapkan


@pytest.mark.parametrize("mentah,diharapkan", [
    (1.5, Decimal("1.50")), (2, Decimal("2.00")), ("0.675", Decimal("0.68")), (Decimal("0.665"), Decimal("0.67")),
    (0.1 + 0.2, Decimal("0.30")), (99.994, Decimal("99.99")), ("  3.5 ", Decimal("3.50")), (1e-3, Decimal("0.00")),
])
def test_desimal_dibulatkan_ke_skala_kolom(mentah, diharapkan):
    assert baris(jalankan(_set("inovasi_indikator", 0, bobot=mentah)), "indikator", 1)["bobot"] == diharapkan


def test_koordinat_dibulatkan_ke_enam_digit_dan_anggaran_ke_sen():
    hasil = jalankan(_set("inovasi_inovasi", 0, lintang=-10.12345678, bujur="107.1234565", anggaran="1500000.005"))
    inovasi = baris(hasil, "inovasi", 1)
    assert (inovasi["lintang"], inovasi["bujur"], inovasi["anggaran"]) == (
        Decimal("-10.123457"), Decimal("107.123457"), Decimal("1500000.01"))


@pytest.mark.parametrize("mentah,diharapkan", [
    ("[1, 2]", [1, 2]), ("[]", []), ("", []), (None, []), ([3, 4], [3, 4]), ("  [7]  ", [7]),
])
def test_daftar_berkas_terverifikasi(mentah, diharapkan):
    hasil = jalankan(_set("inovasi_nilaisid", 0, verifikasi_bukti_berkas=mentah))
    assert not hasil.laporan.ada_galat
    assert baris(hasil, "nilai_sid", 1)["verifikasi_bukti_berkas"] == diharapkan


@pytest.mark.parametrize("mentah,alasan", [
    ("{bad", "JSON rusak"), ('{"a": 1}', "bukan daftar"), ("5", "bukan daftar"),
    ('[1, "x"]', "isi daftar bukan bilangan bulat"), ("[true]", "isi daftar bukan bilangan bulat"),
    ("[1.5]", "isi daftar bukan bilangan bulat"),
])
def test_daftar_berkas_rusak_diganti_kosong_dengan_peringatan(mentah, alasan):
    hasil = jalankan(_set("inovasi_nilaisid", 0, verifikasi_bukti_berkas=mentah))
    assert not hasil.laporan.ada_galat                          # hanya penanda tambahan; nilai pokoknya selamat
    assert baris(hasil, "nilai_sid", 1)["verifikasi_bukti_berkas"] == []
    assert f"nilai_sid.verifikasi_bukti_berkas: {alasan}; diganti nilai bawaan" in pesan(hasil, "peringatan")


def test_angka_dalam_teks_dan_teks_dalam_angka():
    hasil = jalankan(_set("inovasi_nilaispd", 0, pilihan="2"))
    assert baris(hasil, "nilai_spd", 1)["pilihan"] == 2
    hasil = jalankan(_set("inovasi_user", 1, nip=198001012005011001))        # SQLite tak memaksakan tipe kolom
    assert baris(hasil, "pengguna", 2)["nip"] == "198001012005011001"
    hasil = jalankan(_set("inovasi_user", 1, nip=b"1980\xff"))               # BLOB di kolom teks
    assert baris(hasil, "pengguna", 2)["nip"] == "1980\ufffd"


def test_id_besar_sampai_batas_bigint():
    assert baris(jalankan(_set("inovasi_opd", 0, id=2 ** 63 - 1)), "opd", 2 ** 63 - 1)
    assert jalankan(_set("inovasi_opd", 0, id=2 ** 63)).laporan.ada_galat


# ======================================================================= peringatan dan catatan

def test_operator_tanpa_opd_diperingatkan_bukan_diblokir():
    hasil = jalankan(_set("inovasi_user", 1, opd_id=None))
    assert not hasil.laporan.ada_galat
    [m] = [m for m in hasil.laporan.masalah("peringatan") if "operator OPD tanpa OPD" in m.pesan]
    assert m.contoh == ["pengguna#2"]


def test_tanpa_administrator_aktif_diperingatkan():
    hasil = jalankan(_set("inovasi_user", 0, is_active=0))
    assert not hasil.laporan.ada_galat
    assert any("tidak ada administrator aktif" in p for p in pesan(hasil, "peringatan"))
    assert not any("administrator aktif" in p for p in pesan(jalankan(), "peringatan"))


def test_rujukan_pengguna_yang_hilang_dikosongkan_dengan_peringatan():
    def mod(d):
        d["inovasi_nilaispd"][0]["diperbarui_oleh_id"] = 99
        d["inovasi_berkassid"][0]["diunggah_oleh_id"] = 98
        d["inovasi_inovasi"][0]["dibuat_oleh_id"] = 97
        d["inovasi_nilaisid"][0]["diverifikasi_oleh_id"] = 96
        d["inovasi_logaktivitas"][0]["pengguna_id"] = 95
    hasil = jalankan(mod)
    assert not hasil.laporan.ada_galat
    assert baris(hasil, "nilai_spd", 1)["diperbarui_oleh_id"] is None
    assert baris(hasil, "berkas_sid", 1)["diunggah_oleh_id"] is None
    assert baris(hasil, "inovasi", 1)["dibuat_oleh_id"] is None
    assert baris(hasil, "nilai_sid", 1)["diverifikasi_oleh_id"] is None
    assert baris(hasil, "log_aktivitas", 1)["pengguna_id"] is None
    assert "nilai_spd.diperbarui_oleh_id: merujuk pengguna yang tak ada; dikosongkan" in pesan(hasil, "peringatan")


@pytest.mark.parametrize("password,kategori_pesan", [
    (f"pbkdf2_sha256$abc$garam$digest", "hash PBKDF2 rusak"),
    ("pbkdf2_sha256$1000$garam", "hash PBKDF2 rusak"),
    ("pbkdf2_sha256$1000$$digest", "hash PBKDF2 rusak"),
    ("pbkdf2_sha256$0$garam$digest", "hash PBKDF2 rusak"),
    (f"pbkdf2_sha256${md.MAKS_ITERASI + 1}$garam$digest", "hash PBKDF2 rusak"),
    ("bcrypt_sha256$$2b$12$RAHASIABCRYPT", "algoritma tak didukung (bcrypt_sha256)"),
    ("argon2$argon2id$v=19$m=102400,t=2,p=8$RAHASIAGARAM$RAHASIADIGEST", "algoritma tak didukung (argon2)"),
    ("md5$RAHASIAGARAM$RAHASIADIGEST", "algoritma tak didukung (md5)"),
    ("pbkdf2_sha1$1000$RAHASIAGARAM$RAHASIADIGEST", "algoritma tak didukung (pbkdf2_sha1)"),
    ("rahasia$mentah", "algoritma tak didukung (tak dikenal)"),
    ("RAHASIAMENTAHTANPADOLAR", "algoritma tak didukung (tak dikenal)"),
])
def test_hash_yang_tak_bisa_dibawa_menjadi_tanpa_kata_sandi_dengan_peringatan(password, kategori_pesan):
    hasil = jalankan(_set("inovasi_user", 1, password=password))
    assert not hasil.laporan.ada_galat
    assert baris(hasil, "pengguna", 2)["password_hash"] is None
    assert any(kategori_pesan in p for p in pesan(hasil, "peringatan")), pesan(hasil, "peringatan")
    teks = teks_laporan(hasil)
    assert "rahasia" not in teks.lower() and "digest" not in teks.lower() and "garam$" not in teks


def test_laporan_tidak_pernah_memuat_hash_yang_sah_ataupun_potongannya():
    hasil = jalankan()
    teks = teks_laporan(hasil)
    for hash_ in (HASH_ADMIN, HASH_OPERATOR):
        bagian = hash_.split("$")
        assert not any(b in teks for b in (hash_, bagian[2], bagian[3]))
    assert "pbkdf2_sha256$" not in teks


@pytest.mark.parametrize("password,diharapkan", [
    (HASH_ADMIN, (HASH_ADMIN, "pbkdf2")),
    ("", (None, "kosong")), ("   ", (None, "kosong")), (None, (None, "kosong")), ("!", (None, "kosong")),
    ("!x9fK2", (None, "kosong")),
    ("pbkdf2_sha256$1000$salt", (None, "rusak")), ("pbkdf2_sha256$x$salt$hash", (None, "rusak")),
    ("pbkdf2_sha256$-5$salt$hash", (None, "rusak")), ("pbkdf2_sha256$1000$salt$", (None, "rusak")),
    ("pbkdf2_sha256", (None, "asing:tak dikenal")),
    ("bcrypt$$2b$12$abc", (None, "asing:bcrypt")), ("BCRYPT_SHA256$$2b$12$abc", (None, "asing:bcrypt_sha256")),
    ("scrypt$16384$salt$8$1$hash", (None, "asing:scrypt")), ("unsalted_md5$x", (None, "asing:unsalted_md5")),
    ("0123456789abcdef0123456789abcdef", (None, "asing:tak dikenal")),
    ("pbkdf2_sha256$1000$garam$" + "a" * 300, (None, "rusak")),
])
def test_klasifikasi_hash(password, diharapkan):
    assert md.klasifikasi_hash(password) == diharapkan


def test_klasifikasi_hash_memakai_batas_iterasi_yang_sama_dengan_pemeriksa():
    assert md.klasifikasi_hash(f"pbkdf2_sha256${md.MAKS_ITERASI}$garam$digest")[1] == "pbkdf2"
    assert md.klasifikasi_hash(f"pbkdf2_sha256${md.MAKS_ITERASI + 1}$garam$digest")[1] == "rusak"


def test_catatan_hash_dan_akun_tanpa_sandi_dihitung():
    hasil = jalankan()
    info = {m.pesan.split(" -- ")[0]: m.jumlah for m in hasil.laporan.masalah("info")}
    assert info["pengguna: akun dengan hash PBKDF2 Django"] == 3          # admin, dinkes, nonaktif
    assert info["pengguna: akun tanpa kata sandi lokal (kosong atau tidak dapat dipakai)"] == 2


# ======================================================================= laporan

def test_laporan_mengelompokkan_masalah_sejenis_dan_membatasi_contoh():
    lap = md.Laporan()
    for i in range(20):
        lap.galat("opd.nama: terlalu panjang", f"opd#{i}")
    lap.peringatan("peringatan A", "")
    [m] = lap.masalah("galat")
    assert m.jumlah == 20 and len(m.contoh) == md.MAKS_CONTOH == 8 and m.contoh[0] == "opd#0"
    assert lap.ada_galat
    keluar: list[str] = []
    md.cetak_laporan(lap, keluar.append)
    teks = "\n".join(keluar)
    assert "opd.nama: terlalu panjang [20]" in teks and "opd#7" in teks and "opd#8" not in teks
    assert "peringatan A [1]" in teks


def test_laporan_tanpa_masalah_tidak_punya_bagian_galat():
    lap = md.Laporan()
    assert not lap.ada_galat
    lap.peringatan("hanya peringatan")
    keluar: list[str] = []
    md.cetak_laporan(lap, keluar.append)
    teks = "\n".join(keluar)
    assert "GALAT" not in teks and "PERINGATAN" in teks and "CATATAN" not in teks
    assert not md.Laporan().ada_galat


def test_laporan_menampilkan_tabel_hitungan_berurutan():
    hasil = jalankan()
    garis = teks_laporan(hasil).splitlines()
    assert garis[0].split() == ["TABEL", "SUMBER", "DIPINDAH"]
    assert [g.split()[0] for g in garis[1:11]] == list(md.URUTAN)
    assert garis[1].split() == ["opd", "3", "3"]


def test_urutan_tabel_sesuai_ketergantungan_kunci_asing():
    posisi = {nama: i for i, nama in enumerate(md.URUTAN)}
    for spek in md.SPESIFIKASI:
        for kol in spek.kolom:
            if kol.fk:
                assert posisi[kol.fk] < posisi[spek.tujuan], (spek.tujuan, kol.nama)


def test_nama_tabel_dan_kolom_aman_untuk_sql_dinamis():
    """``muat`` dan pembaca sumber menyusun SQL dari nama ini: hanya huruf kecil, angka, garis bawah."""
    pola = re.compile(r"^[a-z][a-z0-9_]*$")
    assert all(pola.match(n) for n in md.URUTAN + md.TABEL_SUMBER)
    assert len(set(md.URUTAN)) == len(md.URUTAN) == len(md.TABEL_SUMBER) == 10


def test_modul_tidak_mengimpor_sqlalchemy_atau_asyncpg_saat_dimuat():
    kode = (f"import sys; sys.path.insert(0, {str(BACKEND)!r}); import app.migrasi_django; "
            "bad = [m for m in ('sqlalchemy', 'asyncpg', 'fastapi', 'app.models') if m in sys.modules]; "
            "assert not bad, bad")
    hasil = subprocess.run([sys.executable, "-I", "-c", kode], capture_output=True, text=True, timeout=60)
    assert hasil.returncode == 0, hasil.stderr


# ======================================================================= membaca SQLite

async def test_baca_sqlite_mengembalikan_semua_tabel_berurutan_id(tmp_path):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    mentah = await md.baca_sumber(str(sumber))
    assert list(mentah) == list(md.TABEL_SUMBER)
    assert [m["id"] for m in mentah["inovasi_opd"]] == [1, 2, 7]
    assert all(isinstance(m, dict) for baris_ in mentah.values() for m in baris_)
    assert mentah["inovasi_user"][1]["first_name"] == "Budi"


async def test_baca_sqlite_lalu_ubah_sama_dengan_ubah_langsung(tmp_path):
    data = data_contoh()
    mentah = await md.baca_sumber(str(bangun_sqlite(tmp_path / "django.sqlite3", data)))
    hasil = md.ubah(mentah)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert hasil.tabel == md.ubah(data).tabel


async def test_baca_sqlite_skema_lama_tanpa_kolom_esa(tmp_path):
    mentah = await md.baca_sumber(str(bangun_sqlite(tmp_path / "lama.sqlite3", data_contoh(), dengan_esa=False)))
    assert "esa_id" not in mentah["inovasi_opd"][0] and "external_subject" not in mentah["inovasi_user"][0]
    hasil = md.ubah(mentah)
    assert not hasil.laporan.ada_galat
    assert {b["esa_id"] for b in hasil.tabel["opd"]} == {""}


async def test_baca_sqlite_tidak_mengubah_sumber(tmp_path):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    sebelum = hashlib.sha256(sumber.read_bytes()).hexdigest()
    isi_folder = sorted(p.name for p in tmp_path.iterdir())
    await md.baca_sumber(str(sumber))
    assert hashlib.sha256(sumber.read_bytes()).hexdigest() == sebelum
    assert sorted(p.name for p in tmp_path.iterdir()) == isi_folder          # tak ada -journal/-wal baru


async def test_baca_sqlite_membuka_berkas_hanya_baca(tmp_path, monkeypatch):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    dibuka: list[str] = []
    asli = sqlite3.connect

    def mata_mata(alamat, *a, **kw):
        dibuka.append(alamat)
        return asli(alamat, *a, **kw)
    monkeypatch.setattr(md.sqlite3, "connect", mata_mata)
    await md.baca_sumber(str(sumber))
    assert len(dibuka) == 1 and dibuka[0].startswith("file:") and dibuka[0].endswith("?mode=ro")


async def test_baca_sqlite_jalur_dengan_karakter_istimewa(tmp_path):
    sumber = bangun_sqlite(tmp_path / "a b#c?d%e" / "db satu.sqlite3", data_contoh())
    mentah = await md.baca_sumber(str(sumber))
    assert len(mentah["inovasi_opd"]) == 3


async def test_baca_sqlite_awalan_sqlite_jalur_relatif_dan_tilde(tmp_path, monkeypatch):
    bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    assert len((await md.baca_sumber(f"sqlite:///{tmp_path / 'django.sqlite3'}"))["inovasi_opd"]) == 3
    monkeypatch.chdir(tmp_path)
    assert len((await md.baca_sumber("django.sqlite3"))["inovasi_opd"]) == 3
    monkeypatch.setenv("HOME", str(tmp_path))
    assert len((await md.baca_sumber("~/django.sqlite3"))["inovasi_opd"]) == 3


async def test_baca_sqlite_teks_tak_valid_tidak_membuat_gagal(tmp_path):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    con = sqlite3.connect(sumber)
    con.execute("UPDATE inovasi_opd SET nama = CAST(x'4469c328ff' AS TEXT) WHERE id = 1")      # UTF-8 tak valid
    con.commit()
    con.close()
    mentah = await md.baca_sumber(str(sumber))
    assert "\ufffd" in mentah["inovasi_opd"][0]["nama"]
    assert not md.ubah(mentah).laporan.ada_galat


async def test_baca_sqlite_berkas_tidak_ada(tmp_path):
    with pytest.raises(md.GalatMigrasi, match="tidak ditemukan"):
        await md.baca_sumber(str(tmp_path / "tidak-ada.sqlite3"))
    with pytest.raises(md.GalatMigrasi, match="tidak ditemukan"):
        await md.baca_sumber(str(tmp_path))                                        # folder, bukan berkas
    assert not (tmp_path / "tidak-ada.sqlite3").exists()                            # tidak dibuat diam-diam


async def test_baca_sqlite_bukan_basis_data(tmp_path):
    palsu = tmp_path / "teks.sqlite3"
    palsu.write_text("ini bukan basis data SQLite, hanya teks biasa " * 20)
    with pytest.raises(md.GalatMigrasi, match="bukan basis data SQLite"):
        await md.baca_sumber(str(palsu))


async def test_baca_sqlite_tanpa_tabel_sando_menyebut_tabel_yang_hilang(tmp_path):
    jalur = tmp_path / "lain.sqlite3"
    con = sqlite3.connect(jalur)
    con.execute("CREATE TABLE inovasi_opd (id integer primary key)")
    con.commit()
    con.close()
    with pytest.raises(md.GalatMigrasi) as e:
        await md.baca_sumber(str(jalur))
    assert "inovasi_user" in str(e.value) and "inovasi_opd," not in str(e.value) and "manage.py migrate" in str(e.value)
    kosong = tmp_path / "kosong.sqlite3"
    kosong.touch()
    with pytest.raises(md.GalatMigrasi, match="tidak berisi tabel"):
        await md.baca_sumber(str(kosong))


# ======================================================================= membaca PostgreSQL (asyncpg tiruan)

@pytest.mark.parametrize("sumber,pg", [
    ("postgresql://u:p@h/db", True), ("postgres://u:p@h:5432/db", True), ("POSTGRESQL://u@h/db", True),
    ("postgresql+asyncpg://u:p@h/db", True), ("postgres+psycopg://u@h/db", True),
    ("db.sqlite3", False), ("sqlite:///db.sqlite3", False), ("/var/data/postgresql.sqlite3", False),
    ("C:\\data\\django.sqlite3", False), ("~/postgresql://x", False), ("mysql://u@h/db", False),
])
def test_pola_dsn_postgresql(sumber, pg):
    assert bool(md._POLA_DSN.match(sumber)) is pg


async def test_baca_sumber_mengarahkan_dsn_ke_pembaca_postgresql(monkeypatch):
    dipanggil: list[str] = []

    async def palsu(dsn: str) -> dict[str, list[dict[str, Any]]]:
        dipanggil.append(dsn)
        return {"x": []}
    monkeypatch.setattr(md, "_baca_postgres", palsu)
    assert await md.baca_sumber("postgresql+asyncpg://u:p@h/db") == {"x": []}
    assert dipanggil == ["postgresql+asyncpg://u:p@h/db"]
    with pytest.raises(md.GalatMigrasi, match="tidak ditemukan"):
        await md.baca_sumber("bukan-dsn.sqlite3")
    assert len(dipanggil) == 1


class _Asyncpg:
    """``asyncpg`` tiruan: menyimpan DSN, semua SQL, dan apakah sambungan ditutup."""

    def __init__(self, data: dict[str, list[dict[str, Any]]], *, tabel_ada: list[str] | None = None,
                 gagal_sambung: Exception | None = None, gagal_baca: Exception | None = None) -> None:
        self.data, self.gagal_sambung, self.gagal_baca = data, gagal_sambung, gagal_baca
        self.tabel_ada = md.TABEL_SUMBER if tabel_ada is None else tuple(tabel_ada)
        self.dsn: str | None = None
        self.sql: list[str] = []
        self.ditutup = False
        self.PostgresError = type("PostgresError", (Exception,), {})
        outer = self

        class Sambungan:
            async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
                outer.sql.append(sql)
                if outer.gagal_baca is not None:
                    raise outer.gagal_baca
                if "information_schema.tables" in sql:
                    return [{"table_name": t} for t in outer.tabel_ada] + [{"table_name": "django_session"}]
                for tabel, isi in outer.data.items():
                    if f'FROM "{tabel}"' in sql:
                        return [dict(b) for b in isi]
                raise AssertionError(f"SQL tak terduga: {sql}")

            async def close(self) -> None:
                outer.ditutup = True

        async def connect(dsn: str) -> Sambungan:
            if outer.gagal_sambung is not None:
                raise outer.gagal_sambung
            outer.dsn = dsn
            return Sambungan()
        self.connect = connect

    def pasang(self, monkeypatch: pytest.MonkeyPatch) -> "_Asyncpg":
        modul = types.ModuleType("asyncpg")
        modul.connect = self.connect                    # type: ignore[attr-defined]
        modul.PostgresError = self.PostgresError        # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "asyncpg", modul)
        return self


async def test_baca_postgres_membaca_semua_tabel_hanya_dengan_select(monkeypatch):
    data = data_contoh()
    pg = _Asyncpg(jadikan_tipe_pg(data)).pasang(monkeypatch)
    mentah = await md.baca_sumber("postgresql+asyncpg://pengguna:sandi@host:5432/django")
    assert pg.dsn == "postgresql://pengguna:sandi@host:5432/django"          # awalan SQLAlchemy dibuang
    assert list(mentah) == list(md.TABEL_SUMBER) and pg.ditutup
    assert all(s.lstrip().upper().startswith("SELECT") for s in pg.sql)
    assert sum(1 for s in pg.sql if "ORDER BY id" in s) == 10
    hasil = md.ubah(mentah)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    assert hasil.tabel == md.ubah(data).tabel


async def test_baca_postgres_dsn_polos_dipakai_apa_adanya(monkeypatch):
    pg = _Asyncpg(jadikan_tipe_pg(data_contoh())).pasang(monkeypatch)
    await md.baca_sumber("postgres://u:p@h/db?sslmode=require")
    assert pg.dsn == "postgres://u:p@h/db?sslmode=require"


@pytest.mark.parametrize("jenis", ["ditolak", "oserror", "postgres"])
async def test_baca_postgres_gagal_tersambung(monkeypatch, jenis):
    pg = _Asyncpg({})
    pg.gagal_sambung = {"ditolak": ConnectionRefusedError("[Errno 111] Connect call failed"),
                        "oserror": OSError("tidak terjangkau"),
                        "postgres": pg.PostgresError("password authentication failed")}[jenis]
    pg.pasang(monkeypatch)
    with pytest.raises(md.GalatMigrasi, match="Tidak dapat terhubung ke basis data Django"):
        await md.baca_sumber("postgresql://pengguna:RAHASIA@host/db")


async def test_baca_postgres_dsn_tak_valid_dan_dsn_tak_pernah_dicetak(monkeypatch):
    pg = _Asyncpg({}, gagal_sambung=ValueError("invalid DSN: bad port")).pasang(monkeypatch)
    with pytest.raises(md.GalatMigrasi) as e:
        await md.baca_sumber("postgresql://pengguna:RAHASIA@host:abc/db")
    assert "tidak valid" in str(e.value) and "RAHASIA" not in str(e.value)
    assert pg.dsn is None


async def test_baca_postgres_tabel_hilang_dan_sambungan_tetap_ditutup(monkeypatch):
    pg = _Asyncpg({}, tabel_ada=["inovasi_opd"]).pasang(monkeypatch)
    with pytest.raises(md.GalatMigrasi, match="tidak berisi tabel SANDO versi Django: inovasi_user"):
        await md.baca_sumber("postgresql://u:p@h/db")
    assert pg.ditutup


async def test_baca_postgres_galat_saat_membaca_dibungkus_dan_sambungan_ditutup(monkeypatch):
    pg = _Asyncpg({})
    pg.gagal_baca = pg.PostgresError('permission denied for table "inovasi_user"')
    pg.pasang(monkeypatch)
    with pytest.raises(md.GalatMigrasi, match="tidak dapat dibaca: permission denied"):
        await md.baca_sumber("postgresql://u:p@h/db")
    assert pg.ditutup


# ======================================================================= memuat (sesi dan SQLAlchemy tiruan)

class _TabelPalsu:
    def __init__(self, nama: str) -> None:
        self.nama = nama


class _Pernyataan:
    def __init__(self, jenis: str, isi: Any = None) -> None:
        self.jenis, self.isi = jenis, isi
        self.tabel: _TabelPalsu | None = None

    def select_from(self, tabel: _TabelPalsu) -> "_Pernyataan":
        self.tabel = tabel
        return self


class _Hasil:
    def __init__(self, nilai: int) -> None:
        self.nilai = nilai

    def scalar_one(self) -> int:
        return self.nilai


class GalatDbPalsu(Exception):
    """Mirip ``sqlalchemy.exc.DBAPIError``: membawa galat aslinya di ``orig``."""

    def __init__(self, orig: Exception) -> None:
        super().__init__(str(orig))
        self.orig = orig


class DbPalsu:
    """Sesi tiruan: menghitung baris per tabel dan mencatat urutan pemanggilan."""

    def __init__(self, awal: dict[str, int] | None = None, *, gagal_insert_ke: int | None = None,
                 galat: Exception | None = None, abaikan_insert: frozenset[str] = frozenset()) -> None:
        self.jumlah = {nama: 0 for nama in md.URUTAN} | (awal or {})
        self.log: list[tuple[Any, ...]] = []
        self.gagal_insert_ke, self.galat, self.abaikan_insert = gagal_insert_ke, galat, abaikan_insert
        self._insert_ke = 0

    async def execute(self, stmt: _Pernyataan, params: Any = None) -> Any:
        if stmt.jenis == "hitung":
            assert stmt.tabel is not None
            self.log.append(("hitung", stmt.tabel.nama))
            return _Hasil(self.jumlah[stmt.tabel.nama])
        if stmt.jenis == "insert":
            self._insert_ke += 1
            if self._insert_ke == self.gagal_insert_ke:
                raise self.galat                                           # type: ignore[misc]
            self.log.append(("insert", stmt.isi.nama, len(params)))
            if stmt.isi.nama not in self.abaikan_insert:
                self.jumlah[stmt.isi.nama] += len(params)
            return None
        assert stmt.jenis == "sql"
        self.log.append(("sql", stmt.isi))
        return None

    async def commit(self) -> None:
        self.log.append(("commit",))

    async def rollback(self) -> None:
        self.log.append(("rollback",))

    def aksi(self, nama: str) -> list[tuple[Any, ...]]:
        return [x for x in self.log if x[0] == nama]


@pytest.fixture
def sqlalchemy_palsu(monkeypatch):
    sa = types.ModuleType("sqlalchemy")
    sa.func = types.SimpleNamespace(count=lambda: "count")                           # type: ignore[attr-defined]
    sa.select = lambda *a: _Pernyataan("hitung")                                     # type: ignore[attr-defined]
    sa.insert = lambda tabel: _Pernyataan("insert", tabel)                           # type: ignore[attr-defined]
    sa.text = lambda sql: _Pernyataan("sql", sql)                                    # type: ignore[attr-defined]
    models = types.ModuleType("app.models")
    models.Base = types.SimpleNamespace(                                             # type: ignore[attr-defined]
        metadata=types.SimpleNamespace(tables={nama: _TabelPalsu(nama) for nama in md.URUTAN}))
    catatan: list[tuple[Any, ...]] = []
    models.catat = lambda db, pengguna, aksi, objek="", ringkasan="": catatan.append(   # type: ignore[attr-defined]
        (aksi, objek, ringkasan))
    monkeypatch.setitem(sys.modules, "sqlalchemy", sa)
    monkeypatch.setitem(sys.modules, "app.models", models)
    return catatan


def hasil_kecil(jumlah: dict[str, int] | None = None) -> md.Hasil:
    jumlah = jumlah or {}
    return md.Hasil(md.Laporan(), {nama: [{"id": i + 1} for i in range(jumlah.get(nama, 2))] for nama in md.URUTAN})


async def test_muat_ke_basis_data_berisi_ditolak_tanpa_menyentuh_data(sqlalchemy_palsu):
    db = DbPalsu({"opd": 3, "pengguna": 1})
    with pytest.raises(md.GalatMigrasi) as e:
        await md.muat(db, hasil_kecil(), dry_run=False, cetak=lambda s: None)
    assert "opd (3 baris)" in str(e.value) and "pengguna (1 baris)" in str(e.value) and "alembic upgrade head" in str(e.value)
    assert db.aksi("insert") == [] and db.aksi("commit") == [] and db.aksi("sql") == []


async def test_muat_urutan_tabel_batch_setval_dan_commit(sqlalchemy_palsu):
    jumlah = {"opd": 1200, "pengguna": 0, "log_aktivitas": 500}
    hasil = hasil_kecil(jumlah)
    db = DbPalsu()
    keluar: list[str] = []
    await md.muat(db, hasil, dry_run=False, cetak=keluar.append)

    insert = db.aksi("insert")
    assert [x[1] for x in insert if x[1] == "opd"] == ["opd"] * 3 and [x[2] for x in insert if x[1] == "opd"] == [500, 500, 200]
    assert [x[2] for x in insert if x[1] == "log_aktivitas"] == [500]                 # tepat satu batch penuh
    assert "pengguna" not in {x[1] for x in insert}                                    # daftar kosong tidak di-INSERT
    urutan_tabel = list(dict.fromkeys(x[1] for x in insert))
    assert urutan_tabel == [n for n in md.URUTAN if jumlah.get(n, 2) > 0]

    sql = [x[1] for x in db.aksi("sql")]
    assert len(sql) == 10
    for nama, s in zip(md.URUTAN, sql):
        assert f"pg_get_serial_sequence('{nama}', 'id')" in s and f"FROM {nama}" in s and s.endswith("+ 1, false)")
    indeks = {x: i for i, x in enumerate(db.log)}
    assert max(indeks[x] for x in insert) < min(indeks[("sql", s)] for s in sql) < indeks[("commit",)]
    assert db.aksi("commit") == [("commit",)] and db.aksi("rollback") == []
    assert any("opd: 1200 baris dimasukkan" in s for s in keluar)


async def test_muat_dry_run_membatalkan_dan_tidak_menaikkan_urutan_id(sqlalchemy_palsu):
    db = DbPalsu()
    await md.muat(db, hasil_kecil(), dry_run=True, cetak=lambda s: None)
    assert len(db.aksi("insert")) == 10                      # seluruh data tetap dimuat (batasan basis data ikut diuji)
    assert db.aksi("sql") == [] and db.aksi("commit") == []  # setval tidak ikut transaksi, jadi jangan dijalankan
    assert db.aksi("rollback") == [("rollback",)]


async def test_muat_membatalkan_bila_jumlah_baris_sesudah_dimuat_berbeda(sqlalchemy_palsu):
    db = DbPalsu(abaikan_insert=frozenset({"inovasi"}))
    with pytest.raises(md.GalatMigrasi, match=r"Jumlah baris inovasi sesudah dimuat \(0\) tidak sama dengan yang dikirim \(2\)"):
        await md.muat(db, hasil_kecil(), dry_run=False, cetak=lambda s: None)
    assert db.aksi("rollback") and not db.aksi("commit") and not db.aksi("sql")


async def test_muat_membungkus_galat_basis_data_dan_membatalkan(sqlalchemy_palsu):
    asli = ValueError('duplicate key value violates unique constraint "uq_opd_kode"')
    db = DbPalsu(gagal_insert_ke=3, galat=GalatDbPalsu(asli))
    with pytest.raises(md.GalatMigrasi, match="Basis data tujuan menolak data: duplicate key") as e:
        await md.muat(db, hasil_kecil(), dry_run=False, cetak=lambda s: None)
    assert e.value.__cause__ is db.galat
    assert db.aksi("rollback") and not db.aksi("commit")


async def test_muat_galat_tak_dikenal_dilempar_ulang_setelah_rollback(sqlalchemy_palsu):
    db = DbPalsu(gagal_insert_ke=1, galat=RuntimeError("bug"))
    with pytest.raises(RuntimeError, match="bug"):
        await md.muat(db, hasil_kecil(), dry_run=False, cetak=lambda s: None)
    assert db.aksi("rollback") and not db.aksi("commit")


# ======================================================================= perintah CLI migrasi-django

def _args(*argv: str):
    return cli.bangun_parser().parse_args(["migrasi-django", *argv])


class Keluaran:
    def __init__(self) -> None:
        self.baris: list[str] = []

    def __call__(self, teks: str) -> None:
        self.baris.append(teks)

    @property
    def teks(self) -> str:
        return "\n".join(self.baris)


def _ctx(db: Any, keluaran: Keluaran):
    return cli.Konteks(cfg=None, db=db, cetak=keluaran)                              # type: ignore[arg-type]


def test_cli_argumen_migrasi_django():
    a = _args("django.sqlite3", "--dry-run", "--potong")
    assert (a.sumber, a.dry_run, a.potong) == ("django.sqlite3", True, True)
    a = _args()
    assert (a.sumber, a.dry_run, a.potong) == (None, False, False)
    assert a._perintah.butuh_db is True


async def test_cli_tanpa_sumber_dan_tanpa_variabel_lingkungan(monkeypatch, sqlalchemy_palsu):
    monkeypatch.delenv("DJANGO_DATABASE_URL", raising=False)
    db = DbPalsu()
    with pytest.raises(cli.GalatPerintah, match="DJANGO_DATABASE_URL"):
        await cli.perintah_migrasi_django(_ctx(db, Keluaran()), _args())
    assert db.log == []


async def test_cli_sumber_dari_variabel_lingkungan(tmp_path, monkeypatch, sqlalchemy_palsu):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    monkeypatch.setenv("DJANGO_DATABASE_URL", str(sumber))
    db, keluar = DbPalsu(), Keluaran()
    await cli.perintah_migrasi_django(_ctx(db, keluar), _args("--dry-run"))
    assert len(db.aksi("insert")) == 10 and db.aksi("commit") == []


async def test_cli_dry_run_memuat_lalu_membatalkan_dan_tidak_mencatat_log(tmp_path, sqlalchemy_palsu):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    db, keluar = DbPalsu(), Keluaran()
    await cli.perintah_migrasi_django(_ctx(db, keluar), _args(str(sumber), "--dry-run"))
    assert db.aksi("rollback") and not db.aksi("commit") and not db.aksi("sql")
    assert sqlalchemy_palsu == []                                          # tak ada baris log aktivitas
    assert "Simulasi berhasil" in keluar.teks and "opd: 3 baris dimasukkan" in keluar.teks
    assert keluar.teks.splitlines()[0].split() == ["TABEL", "SUMBER", "DIPINDAH"]


async def test_cli_migrasi_sungguhan_mencatat_log_dan_menampilkan_langkah_berikutnya(tmp_path, sqlalchemy_palsu):
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    db, keluar = DbPalsu(), Keluaran()
    await cli.perintah_migrasi_django(_ctx(db, keluar), _args(str(sumber)))
    assert [x[0] for x in db.log if x[0] in ("sql", "commit")] == ["sql"] * 10 + ["commit", "commit"]
    [(aksi, objek, ringkasan)] = sqlalchemy_palsu
    assert aksi == "migrasi dari Django (CLI)" and objek == ""
    assert ringkasan.startswith("3 opd, 5 pengguna, 2 periode") and "3 log_aktivitas" in ringkasan
    assert "Migrasi selesai" in keluar.teks and "MEDIA_ROOT" in keluar.teks and "Argon2" in keluar.teks
    assert HASH_ADMIN not in keluar.teks


async def test_cli_data_bermasalah_memblokir_sebelum_menyentuh_basis_data_tujuan(tmp_path, sqlalchemy_palsu):
    data = data_contoh()
    data["inovasi_inovasi"][0]["urusan"] = "u" * 300
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data)
    db, keluar = DbPalsu(), Keluaran()
    with pytest.raises(cli.GalatPerintah, match="tidak ada yang dimuat"):
        await cli.perintah_migrasi_django(_ctx(db, keluar), _args(str(sumber)))
    assert db.log == [] and sqlalchemy_palsu == []
    assert "GALAT" in keluar.teks and "inovasi.urusan" in keluar.teks and "--potong" in keluar.teks
    # dengan --potong data yang sama lolos
    db2 = DbPalsu()
    await cli.perintah_migrasi_django(_ctx(db2, Keluaran()), _args(str(sumber), "--potong", "--dry-run"))
    assert len(db2.aksi("insert")) == 10


async def test_cli_galat_migrasi_menjadi_galat_perintah(tmp_path, sqlalchemy_palsu):
    with pytest.raises(cli.GalatPerintah, match="tidak ditemukan"):
        await cli.perintah_migrasi_django(_ctx(DbPalsu(), Keluaran()), _args(str(tmp_path / "hilang.sqlite3")))
    sumber = bangun_sqlite(tmp_path / "django.sqlite3", data_contoh())
    with pytest.raises(cli.GalatPerintah, match="Basis data tujuan harus kosong"):
        await cli.perintah_migrasi_django(_ctx(DbPalsu({"opd": 1}), Keluaran()), _args(str(sumber)))


# ======================================================================= data bawaan repo (hanya agregat)

@pytest.mark.skipif(not DB_BAWAAN.exists(), reason="backend/db.sqlite3 tidak ada")
async def test_db_sqlite_bawaan_repo_dapat_diubah_seluruhnya():
    """Basis data pengembangan Django yang ikut repo: semua baris harus berpindah (dengan --potong untuk
    teks yang lebih panjang dari kolom barunya) dan laporan tidak boleh memuat hash. Hanya jumlah yang diperiksa."""
    sebelum = hashlib.sha256(DB_BAWAAN.read_bytes()).hexdigest()
    mentah = await md.baca_sumber(str(DB_BAWAAN))
    assert hashlib.sha256(DB_BAWAAN.read_bytes()).hexdigest() == sebelum        # sumber tak tersentuh
    hasil = md.ubah(mentah, potong=True)
    assert not hasil.laporan.ada_galat, pesan(hasil)
    for spek in md.SPESIFIKASI:
        assert len(hasil.tabel[spek.tujuan]) == len(mentah[spek.sumber]), spek.tujuan
    assert "pbkdf2_sha256$" not in teks_laporan(hasil)


# ======================================================================= kecocokan dengan model ORM

def test_spesifikasi_sama_dengan_model_orm():
    """Menjaga ``SPESIFIKASI`` tetap sejalan dengan ``app/models.py``: kolom, tipe, lebar, NULL, kunci asing,
    CHECK dan unik. Dilewati bila SQLAlchemy tidak terpasang."""
    sa = pytest.importorskip("sqlalchemy")
    from sqlalchemy.dialects.postgresql import JSONB

    from app.models import Base

    tabel_model = Base.metadata.tables
    assert set(md.URUTAN) == set(tabel_model) - {"tiket_masuk"}            # tiket login berumur semenit: tak dipindahkan
    posisi = {nama: i for i, nama in enumerate(md.URUTAN)}

    for spek in md.SPESIFIKASI:
        tabel = tabel_model[spek.tujuan]
        assert {c.name for c in tabel.columns} == {kol.nama for kol in spek.kolom}, spek.tujuan
        fk_model = {fk.parent.name: fk.column.table.name for fk in tabel.foreign_keys}
        for kol in spek.kolom:
            c, ket = tabel.columns[kol.nama], f"{spek.tujuan}.{kol.nama}"
            assert c.nullable == kol.boleh_null, ket
            assert fk_model.get(kol.nama) == kol.fk, ket
            if kol.fk:
                assert posisi[kol.fk] < posisi[spek.tujuan], ket
            if kol.tipe == "str":
                assert isinstance(c.type, sa.String) and not isinstance(c.type, sa.Text) and c.type.length == kol.lebar, ket
            elif kol.tipe == "teks":
                assert isinstance(c.type, sa.Text), ket
            elif kol.tipe == "bool":
                assert isinstance(c.type, sa.Boolean), ket
            elif kol.tipe == "tanggal":
                assert isinstance(c.type, sa.Date) and not isinstance(c.type, sa.DateTime), ket
            elif kol.tipe == "waktu":
                assert isinstance(c.type, sa.DateTime) and c.type.timezone, ket
            elif kol.tipe == "desimal":
                assert isinstance(c.type, sa.Numeric) and (c.type.precision, c.type.scale) == (kol.lebar, kol.skala), ket
            elif kol.tipe == "daftar_int":
                assert isinstance(c.type, JSONB), ket
            else:
                assert kol.tipe == "int" and isinstance(c.type, sa.Integer), ket
                batas = (2 ** 15 - 1 if isinstance(c.type, sa.SmallInteger)
                         else 2 ** 63 - 1 if isinstance(c.type, sa.BigInteger) else 2 ** 31 - 1)
                assert kol.antara is not None and kol.antara[1] <= batas, ket

        # CHECK model <-> pilihan/rentang di spesifikasi
        untuk_kolom = {kol.nama: kol for kol in spek.kolom}
        for c in tabel.constraints:
            if not isinstance(c, sa.CheckConstraint):
                continue
            sql = str(c.sqltext)
            kolom, *_ = sql.split()
            if " IN (" in sql:
                assert set(re.findall(r"'([^']*)'", sql)) == set(untuk_kolom[kolom].pilihan or ()), sql
            elif m := re.search(r"BETWEEN (\d+) AND (\d+)", sql):
                # Boleh lebih sempit: nilai SPD Django (SPD pemda, IID) paling tinggi 3, sedangkan CHECK 0-4 juga
                # melayani SPD perangkat daerah (IIPD) yang tidak ada di Django. Tidak boleh lebih lebar.
                antara = untuk_kolom[kolom].antara
                assert antara is not None and int(m[1]) <= antara[0] and antara[1] <= int(m[2]), sql
            else:
                pytest.fail(f"CHECK yang belum dikenal migrasi: {sql}")

        # unik model <-> spesifikasi
        unik_model = {tuple(col.name for col in uc.columns) for uc in tabel.constraints
                      if isinstance(uc, sa.UniqueConstraint)}
        unik_model |= {tuple(col.name for col in ix.columns) for ix in tabel.indexes if ix.unique}
        for u in spek.unik:
            assert tuple(u) in unik_model, (spek.tujuan, u)
