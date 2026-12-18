"""Data awal yang murni (app/data_awal.py): daftar OPD Rote Ndao dan baris katalog tiga aspek indikator
(Satuan Pemerintah Daerah/IID, Satuan Perangkat Daerah/IIPD, dan SIPD = SID).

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
IND_ASPEK, IND_SUB, IND_VARIABEL, IND_NAMA, IND_PARAMETER = 8, 2, 60, 200, 250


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
    assert len(baris) == len(iga.SPD) + len(iga.SPD_PD) + len(iga.SID) == 46
    assert [b["aspek"] for b in baris] == [k.SPD] * 20 + [k.SPD_PD] * 6 + [k.SID] * 20
    assert [b["nomor"] for b in baris if b["aspek"] == k.SPD] == [n for n, *_ in iga.SPD]
    assert sorted({b["nomor"] for b in baris if b["aspek"] == k.SPD}) == list(range(1, 16))   # 15 indikator, 20 baris
    assert [b["nomor"] for b in baris if b["aspek"] == k.SPD_PD] == [1, 2, 3, 4, 5, 6]
    assert [b["nomor"] for b in baris if b["aspek"] == k.SID] == list(range(1, 21))          # SIPD bernomor 1-20


def test_kunci_konflik_unik_di_seluruh_katalog():
    """``muat_indikator`` memakai ON CONFLICT (periode_id, aspek, nomor, sub): pasangan (aspek, nomor, sub)
    tidak boleh kembar, atau satu pernyataan INSERT akan menyentuh satu baris dua kali. Nomor yang sama
    sengaja dipakai beberapa aspek sekaligus, jadi (nomor, sub) saja bukan kunci."""
    baris = baris_katalog(1)
    kunci = [(b["aspek"], b["nomor"], b["sub"]) for b in baris]
    assert len(set(kunci)) == len(kunci)
    assert len({(b["nomor"], b["sub"]) for b in baris}) < len(baris)


def test_periode_id_diteruskan():
    assert {b["periode_id"] for b in baris_katalog(7)} == {7}


@pytest.mark.parametrize("baris", baris_katalog(1), ids=lambda b: f"{b['aspek']}-{b['nomor']}{b['sub']}")
def test_tiap_baris_katalog_muat_di_kolomnya(baris):
    assert isinstance(baris["bobot"], Decimal)               # asyncpg menolak str untuk kolom numeric
    assert baris["bobot"] > 0 and baris["bobot"].as_tuple().exponent >= -2 and baris["bobot"] < 100   # Numeric(4,2)
    assert isinstance(baris["wajib"], bool) and baris["aktif"] is True
    assert len(baris["aspek"]) <= IND_ASPEK and len(baris["sub"]) <= IND_SUB
    assert 0 < len(baris["variabel"]) <= IND_VARIABEL and 0 < len(baris["nama"]) <= IND_NAMA
    for kolom in ("parameter_1", "parameter_2", "parameter_3"):
        assert 0 < len(baris[kolom]) <= IND_PARAMETER, kolom
    for kolom in ("parameter_0", "parameter_4"):             # uraian skor 0 dan 4: hanya Satuan Perangkat Daerah (0-4)
        if baris["aspek"] == k.SPD_PD:
            assert 0 < len(baris[kolom]) <= IND_PARAMETER, kolom
        else:
            assert baris[kolom] == "", kolom
    if baris["aspek"] == k.SPD:
        assert baris["panduan"] == ""                        # SPD pemda: tanpa panduan, seperti sebelumnya
    else:
        assert baris["panduan"].strip()                      # data/bukti dukung yang diminta juknis
    assert 0 < baris["nomor"] < 2 ** 15                      # SmallInteger


def test_kolom_katalog_yang_disegarkan():
    baris = baris_katalog(1)[0]
    assert set(KOLOM_KATALOG) <= set(baris)
    # kunci konflik tidak ikut di-UPDATE, dan teks panduan buatan operator tidak boleh tertimpa
    assert not {"periode_id", "aspek", "nomor", "sub", "panduan"} & set(KOLOM_KATALOG)
    # selain itu semuanya disegarkan, termasuk uraian skor 0 dan 4 milik SPD
    assert set(baris) - set(KOLOM_KATALOG) == {"periode_id", "aspek", "nomor", "sub", "panduan"}


def test_skor_maksimum_katalog_sesuai_juknis():
    """SPD pemda 63 (juknis IID: bobot x nilai tertinggi 3), jumlah nilai Satuan Perangkat Daerah tertinggi 24
    (6 indikator x 4, juknis IIPD), dan skor 20 indikator SIPD tertinggi 111; skor tertinggi sebuah baris
    adalah bobot x nilai tertinggi aspeknya."""
    jumlah = {k.SPD: Decimal(0), k.SPD_PD: Decimal(0), k.SID: Decimal(0)}
    for b in baris_katalog(1):
        jumlah[b["aspek"]] += b["bobot"] * iga.maks_pilihan(b["aspek"])
    assert jumlah == {k.SPD: Decimal(63), k.SPD_PD: Decimal(24), k.SID: Decimal(111)}
    assert (iga.MAKS_SPD, iga.MAKS_NILAI_SPD_PD, iga.MAKS_SID_INDIKATOR) == (63, 24, 111)
    assert [iga.maks_pilihan(a) for a in (k.SPD, k.SPD_PD, k.SID)] == [3, 4, 3]


def test_bobot_dan_indikator_wajib_menurut_juknis():
    baris = baris_katalog(1)
    sid = [b for b in baris if b["aspek"] == k.SID]
    assert [int(b["bobot"]) for b in sid] == [3, 2, 2, 2, 1, 2, 1, 1, 1, 1, 1, 1, 2, 1, 2, 3, 2, 3, 2, 4]
    assert [b["nomor"] for b in sid if b["wajib"]] == [1, 2, 17, 18, 20]       # indikator mandatori SIPD tetap ada
    # SPD pemda (IID): 13 baris wajib pada nomor 1, 3-11; jumlah bobot 21
    spd = [b for b in baris if b["aspek"] == k.SPD]
    assert [b["nomor"] for b in spd if b["wajib"]] == [1, 3, 4, 5, 5, 6, 7, 8, 9, 10, 10, 11, 11]
    assert sum(b["bobot"] for b in spd) == Decimal(21)
    # Satuan Perangkat Daerah (IIPD): enam indikator berbobot 1 dan tanpa indikator mandatori
    spd_pd = [b for b in baris if b["aspek"] == k.SPD_PD]
    assert all(b["bobot"] == 1 and not b["wajib"] for b in spd_pd) and len(spd_pd) == 6


def test_redaksi_sipd_10_dan_15_sampai_ke_baris_katalog():
    """Penomoran SIPD 1-20, tetapi redaksi nomor 10 dan 15 mengikuti juknis IID Kemendagri (teksnya diuji di
    ``test_skor.py``); di sini dipastikan teks itu yang sampai ke baris yang disisipkan ke basis data."""
    sid = {b["nomor"]: b for b in baris_katalog(1) if b["aspek"] == k.SID}
    for nomor, indeks in ((10, 9), (15, 14)):
        asli = iga.SID[indeks]
        assert asli[0] == nomor
        assert (sid[nomor]["variabel"], sid[nomor]["nama"]) == (asli[2], asli[3])
        assert (sid[nomor]["parameter_1"], sid[nomor]["parameter_2"], sid[nomor]["parameter_3"]) == asli[6]
    assert sid[10]["nama"] == "Sosialisasi Inovasi Daerah" and sid[15]["nama"] == "Layanan Terintegrasi"


def test_nomor_kemanfaatan_menunjuk_indikator_kemanfaatan():
    kemanfaatan = next(b for b in baris_katalog(1) if b["aspek"] == k.SID and b["nomor"] == k.NOMOR_KEMANFAATAN)
    assert kemanfaatan["nama"] == "Kemanfaatan inovasi"
