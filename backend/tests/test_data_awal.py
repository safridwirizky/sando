"""Data awal yang murni (app/data_awal.py): daftar OPD Rote Ndao dan baris katalog indikator.

Tanpa basis data: ``pytest tests/test_data_awal.py``. Bentuk dan lebar kolom di bawah mengikuti
``app/models.py`` -- uji yang menyisipkan baris sungguhan ada di ``tests/test_seed.py`` (PostgreSQL).
"""
import re
from decimal import Decimal

import pytest

from app import iga
from app import konstanta as k
from app.data_awal import DAFTAR_OPD, KOLOM_KATALOG, SANDI_OPERATOR_BAWAAN, baris_katalog

# Lebar kolom (app/models.py)
OPD_KODE, OPD_NAMA, OPD_SINGKATAN, USERNAME = 20, 150, 40, 150
IND_ASPEK, IND_SUB, IND_VARIABEL, IND_NAMA, IND_PARAMETER = 3, 2, 60, 200, 250


# ----------------------------------------------------------------- OPD

def test_jumlah_opd_sama_dengan_seed_django():
    assert len(DAFTAR_OPD) == 46


def test_kode_opd_unik_ringkas_dan_aman():
    kode = [c for c, _ in DAFTAR_OPD]
    assert len(set(kode)) == len(kode)
    for c in kode:
        assert re.fullmatch(r"[A-Z0-9]+", c), c
        assert len(c) <= OPD_KODE and len(c) <= OPD_SINGKATAN     # singkatan diisi dengan kode


def test_username_operator_unik():
    """Akun operator memakai kode OPD huruf kecil sebagai username: tidak boleh bertabrakan."""
    username = [c.lower() for c, _ in DAFTAR_OPD]
    assert len(set(username)) == len(username)
    assert all(len(u) <= USERNAME for u in username)


def test_nama_opd_rapi_dan_unik():
    nama = [n for _, n in DAFTAR_OPD]
    assert len(set(nama)) == len(nama)
    for n in nama:
        assert n == n.strip() and "  " not in n and 0 < len(n) <= OPD_NAMA, n


def test_sandi_operator_bawaan_tetap_sama_dengan_versi_django():
    """Paritas dengan seed Django; README dan perintah ``seed`` menyebutnya dan memintanya diganti."""
    assert SANDI_OPERATOR_BAWAAN == "admin123"


# ------------------------------------------------------------ katalog

def test_jumlah_dan_urutan_baris_katalog():
    baris = baris_katalog(1)
    assert len(baris) == len(iga.SPD) + len(iga.SID) == 40
    assert [b["aspek"] for b in baris] == [k.SPD] * len(iga.SPD) + [k.SID] * len(iga.SID)


def test_kunci_konflik_unik_di_seluruh_katalog():
    """``muat_indikator`` memakai ON CONFLICT (periode_id, nomor, sub): pasangan (nomor, sub) tidak boleh
    kembar antara SPD dan SID, atau satu pernyataan INSERT akan menyentuh satu baris dua kali."""
    kunci = [(b["nomor"], b["sub"]) for b in baris_katalog(1)]
    assert len(set(kunci)) == len(kunci)


def test_periode_id_diteruskan():
    assert {b["periode_id"] for b in baris_katalog(7)} == {7}


@pytest.mark.parametrize("baris", baris_katalog(1), ids=lambda b: f"{b['aspek']}-{b['nomor']}{b['sub']}")
def test_tiap_baris_katalog_muat_di_kolomnya(baris):
    assert isinstance(baris["bobot"], Decimal)               # asyncpg menolak str untuk kolom numeric
    assert baris["bobot"] > 0 and baris["bobot"].as_tuple().exponent >= -2 and baris["bobot"] < 100   # Numeric(4,2)
    assert isinstance(baris["wajib"], bool) and baris["aktif"] is True and baris["panduan"] == ""
    assert len(baris["aspek"]) <= IND_ASPEK and len(baris["sub"]) <= IND_SUB
    assert 0 < len(baris["variabel"]) <= IND_VARIABEL and 0 < len(baris["nama"]) <= IND_NAMA
    for kolom in ("parameter_1", "parameter_2", "parameter_3"):
        assert 0 < len(baris[kolom]) <= IND_PARAMETER, kolom
    assert 0 < baris["nomor"] < 2 ** 15                      # SmallInteger


def test_kolom_katalog_yang_disegarkan():
    baris = baris_katalog(1)[0]
    assert set(KOLOM_KATALOG) <= set(baris)
    # kunci konflik tidak ikut di-UPDATE, dan teks panduan buatan operator tidak boleh tertimpa
    assert not {"periode_id", "nomor", "sub", "panduan"} & set(KOLOM_KATALOG)


def test_skor_maksimum_katalog_sesuai_lampiran():
    """SPD 63 dan SID 111 (Lampiran II); skor maksimum sebuah baris adalah bobot x 3."""
    jumlah = {k.SPD: Decimal(0), k.SID: Decimal(0)}
    for b in baris_katalog(1):
        jumlah[b["aspek"]] += b["bobot"] * 3
    assert jumlah == {k.SPD: Decimal(63), k.SID: Decimal(111)}
