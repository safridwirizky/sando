"""Ekspor: CSV format IGA (``/api/ekspor/iga``), CSV daftar terfilter (``/api/inovasi/ekspor``), dan
rekap Word (``/api/inovasi/ekspor-rekap``) -- isi, cakupan data, dan batas hak akses.

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini
dilewati.
"""
import csv
import io
import re
import zipfile
from datetime import date
from typing import Any

from app import iga
from app import konstanta as k
from tests.fabrik import (
    Api, Dunia, Pihak, buat_inovasi, buat_inovasi_terverifikasi, buat_pengguna, hitung, inovasi_lengkap, masuk)

TIPE_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NAMA_CSV = re.compile(r'attachment; filename="inovasi-daerah-\d{4}-\d{2}-\d{2}\.csv"')
NAMA_DOCX = re.compile(r'attachment; filename="rekap-inovasi-daerah-\d{4}-\d{2}-\d{2}\.docx"')
LABEL_KEMATANGAN = {kode: label for kode, label, _bawah, _atas in iga.KLASIFIKASI_KEMATANGAN}


def baca_csv(isi: bytes) -> list[list[str]]:
    assert isi.startswith("﻿".encode()), isi[:10]            # BOM supaya Excel membaca UTF-8
    return list(csv.reader(io.StringIO(isi.decode("utf-8-sig"))))


def nama_di_csv(isi: bytes) -> list[str]:
    return [baris[0] for baris in baca_csv(isi)[1:]]


def teks_docx(isi: bytes) -> str:
    """Seluruh teks dokumen Word tanpa tanda XML (teks yang terpecah antarjalan tidak jadi soal)."""
    with zipfile.ZipFile(io.BytesIO(isi)) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    return re.sub(r"<[^>]+>", "", xml)


# ------------------------------------------------------------------ CSV format IGA

async def test_ekspor_iga_hanya_inovasi_terverifikasi_dan_layak(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_lengkap(pihak, dunia, "SIPADU", "Kesehatan")                 # terverifikasi dan layak
    await buat_inovasi(pihak.op, "Draft Belum Diajukan")                         # masih draft
    tidak_layak = await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Terverifikasi Tidak Layak", "Kesehatan")
    tidak_layak.mulai_penerapan = date(2027, 1, 1)                               # di luar jendela 2025-2026
    await db.commit()

    r = await pihak.vr.get("/api/ekspor/iga")
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == 'attachment; filename="inovasi-rote-ndao-2027.csv"'
    baris = baca_csv(r.content)
    assert baris[0][:3] == ["No", "Nama Inovasi", "OPD Pelaksana"] and len(baris[0]) == 21
    assert len(baris) == 2, baris                                                # judul + SIPADU saja
    assert baris[1][:3] == ["1", "SIPADU", dunia.opd["DINKES"].nama]
    assert baris[1][-1].endswith(" dari 111") and float(baris[1][-1].split()[0]) == 111
    assert b"Draft Belum Diajukan" not in r.content and b"Tidak Layak" not in r.content


async def test_ekspor_iga_menomori_dari_satu_dan_hanya_periode_yang_diminta(
        db: Any, dunia: Dunia, pihak: Pihak) -> None:
    for nomor in (1, 2, 3):
        await buat_inovasi_terverifikasi(db, dunia, "DINKES", f"Inovasi {nomor}", "Kesehatan")
    baris = baca_csv((await pihak.vr.get("/api/ekspor/iga")).content)
    assert [b[0] for b in baris[1:]] == ["1", "2", "3"]
    assert sorted(b[1] for b in baris[1:]) == ["Inovasi 1", "Inovasi 2", "Inovasi 3"]

    r = await pihak.vr.get("/api/ekspor/iga", periode_id=dunia.periode.id + 1)          # periode lain
    assert r.status_code == 404


async def test_ekspor_iga_hanya_untuk_verifikator(dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    assert (await pihak.op.get("/api/ekspor/iga")).status_code == 403
    assert (await Api(klien).get("/api/ekspor/iga")).status_code == 401


# ------------------------------------------------------------------ CSV daftar terfilter

async def test_ekspor_terfilter_memuat_kolom_dan_nilai_yang_benar(dunia: Dunia, pihak: Pihak) -> None:
    nama = 'SIPADU, "Daring"'                                                    # koma dan tanda kutip di nama
    inovasi_id = await buat_inovasi(pihak.op, nama, "Kesehatan", manfaat="Antrean pendek", hasil="Waktu tunggu turun")
    r = await pihak.op.post("/api/inovasi/ekspor", {"ids": [inovasi_id]})
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("text/csv")
    assert NAMA_CSV.fullmatch(r.headers["content-disposition"]), r.headers["content-disposition"]

    baris = baca_csv(r.content)
    assert len(baris) == 2
    kolom = {judul: i for i, judul in enumerate(baris[0])}
    assert len(baris[0]) == 16 and baris[0][0] == "Nama Inovasi"
    isi = baris[1]
    opd = dunia.opd["DINKES"]
    assert isi[kolom["Nama Inovasi"]] == nama                                    # tanda kutip kembali utuh
    assert isi[kolom["OPD"]] == (opd.singkatan or opd.nama)
    assert isi[kolom["Status"]] == "Draft"
    assert isi[kolom["Urusan"]] == "Kesehatan"
    assert isi[kolom["Klasifikasi Kematangan"]] == LABEL_KEMATANGAN["danger"]
    assert isi[kolom["Layak IGA"]] == "Tidak"                                    # belum ada indikator yang diisi
    assert isi[kolom["Manfaat"]] == "Antrean pendek" and isi[kolom["Dampak/Hasil"]] == "Waktu tunggu turun"
    assert len(isi[kolom["Rancang Bangun"]].split()) == 300


async def test_ekspor_terfilter_layak_iga_mengikuti_indeks_yang_dilihat_pengguna(
        db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Operator menilai IIPD (tanpa syarat umur); admin dan verifikator menilai IID kabupaten (dengan syarat
    umur). Inovasi yang diterapkan sejak 2021 -- di luar jendela IID 2025-2026 -- "Ya" bagi operator,
    "Tidak" bagi admin/verifikator; inovasi 2025 "Ya" bagi semuanya."""
    lama = await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Inovasi Lama", "Kesehatan", mulai=date(2021, 5, 1))
    baru = await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Inovasi Baru", "Kesehatan", mulai=date(2025, 6, 1))
    await buat_pengguna(db, "uji_admin_ekspor", peran=k.ADMIN)
    admin = await masuk(klien, "uji_admin_ekspor")

    async def layak_iga(api: Api) -> dict[str, str]:
        r = await api.post("/api/inovasi/ekspor", {"ids": [lama.id, baru.id]})
        assert r.status_code == 200, r.text[:200]
        baris = baca_csv(r.content)
        kolom = {judul: i for i, judul in enumerate(baris[0])}
        return {b[kolom["Nama Inovasi"]]: b[kolom["Layak IGA"]] for b in baris[1:]}

    assert await layak_iga(pihak.op) == {"Inovasi Lama": "Ya", "Inovasi Baru": "Ya"}
    assert await layak_iga(pihak.vr) == {"Inovasi Lama": "Tidak", "Inovasi Baru": "Ya"}
    assert await layak_iga(admin) == {"Inovasi Lama": "Tidak", "Inovasi Baru": "Ya"}


async def test_ekspor_terfilter_menjaga_urutan_dan_membuang_yang_tidak_terlihat(
        dunia: Dunia, pihak: Pihak) -> None:
    alpha = await buat_inovasi(pihak.op, "Alpha")
    bravo = await buat_inovasi(pihak.op, "Bravo")
    charlie = await buat_inovasi(pihak.op2, "Charlie", "Pangan")

    r = await pihak.vr.post("/api/inovasi/ekspor", {"ids": [charlie, alpha, bravo]})
    assert nama_di_csv(r.content) == ["Charlie", "Alpha", "Bravo"]               # urutan ids dipertahankan

    # operator tak bisa menarik data OPD lain lewat ekspor: yang tak terlihat dibuang diam-diam
    r = await pihak.op.post("/api/inovasi/ekspor", {"ids": [charlie, alpha, 999999]})
    assert r.status_code == 200 and nama_di_csv(r.content) == ["Alpha"]
    r = await pihak.op.post("/api/inovasi/ekspor", {"ids": [charlie]})
    assert r.status_code == 200 and nama_di_csv(r.content) == []                 # hanya baris judul
    assert b"Charlie" not in r.content


async def test_ekspor_tanpa_id_ditolak(dunia: Dunia, pihak: Pihak) -> None:
    for path in ("/api/inovasi/ekspor", "/api/inovasi/ekspor-rekap"):
        assert (await pihak.vr.post(path, {"ids": []})).status_code == 400
        assert (await pihak.vr.post(path, {})).status_code == 422
        assert (await pihak.vr.post(path, {"ids": "satu"})).status_code == 422


async def test_ekspor_tercatat_di_log(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import LogAktivitas

    inovasi_id = await buat_inovasi(pihak.op, "Alpha")
    assert (await pihak.op.post("/api/inovasi/ekspor", {"ids": [inovasi_id]})).status_code == 200
    assert (await pihak.op.post("/api/inovasi/ekspor-rekap", {"ids": [inovasi_id]})).status_code == 200
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "ekspor CSV terfilter") == 1
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "ekspor rekap Word") == 1


# ------------------------------------------------------------------ rekap Word

async def test_ekspor_rekap_word(dunia: Dunia, pihak: Pihak) -> None:
    inovasi_id = await buat_inovasi(
        pihak.op, "SIPADU Rekap", "Kesehatan", rancang_bangun="Rancang bangun unik rekap. " + "kata " * 300,
        manfaat="Antrean lebih pendek", hasil="Waktu tunggu turun", tujuan="Memangkas antrean")
    r = await pihak.op.post("/api/inovasi/ekspor-rekap", {"ids": [inovasi_id]})
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"] == TIPE_DOCX
    assert NAMA_DOCX.fullmatch(r.headers["content-disposition"]), r.headers["content-disposition"]
    assert r.content[:2] == b"PK"                                                # berkas docx = arsip zip
    teks = teks_docx(r.content)
    for potongan in ("SIPADU Rekap", "Rancang bangun unik rekap.", "Memangkas antrean",
                     "Antrean lebih pendek", "Waktu tunggu turun"):
        assert potongan in teks, potongan


async def test_ekspor_rekap_word_menuruti_urutan_dan_tidak_membocorkan_opd_lain(
        dunia: Dunia, pihak: Pihak) -> None:
    alpha = await buat_inovasi(pihak.op, "Alpha Rekap")
    charlie = await buat_inovasi(pihak.op2, "Charlie Rekap", "Pangan")
    teks = teks_docx((await pihak.op.post("/api/inovasi/ekspor-rekap", {"ids": [charlie, alpha]})).content)
    assert "Alpha Rekap" in teks and "Charlie Rekap" not in teks
    teks = teks_docx((await pihak.vr.post("/api/inovasi/ekspor-rekap", {"ids": [charlie, alpha]})).content)
    assert teks.index("Charlie Rekap") < teks.index("Alpha Rekap")
