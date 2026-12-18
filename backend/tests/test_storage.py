"""Penyimpanan berkas bukti (app/storage.py): nama dan kunci aman, folder lokal tanpa celah keluar
folder, dan penghapusan yang tidak menjatuhkan permintaan. Murni (boto3 hanya untuk satu uji
yang dilewati bila belum terpasang): ``pytest tests/test_storage.py``.
"""
import asyncio
import logging
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import storage
from app.config import Settings
from app.storage import (
    PenyimpananLokal, buat_penyimpanan, hapus_diam_diam, kunci_bukti, kunci_spd, kunci_spd_opd, nama_aman,
    nama_asli_bersih, tipe_isi,
)

NAMA_BERBAHAYA = [
    "../../etc/passwd", "..\\..\\windows\\system32\\config", "/etc/shadow", "C:\\bukti\\laporan.pdf",
    "a\x00b.pdf", "laporan\n.pdf", "ba\u202ftas.pdf", "..", ".", "...", "", "   ", "?.pdf", "*|<>.pdf",
    "nama dengan spasi (1).PDF", "🙂.png", "a" * 500 + ".pdf", "x." + "e" * 50, ".htaccess", "a/b/c/",
]


# --------------------------------------------------------------------- nama

@pytest.mark.parametrize("masuk,keluar", [
    ("laporan.pdf", "laporan.pdf"),
    ("C:\\Users\\a\\bukti akhir.pdf", "bukti akhir.pdf"),
    ("../../etc/passwd", "passwd"),
    ("  laporan.pdf  ", "laporan.pdf"),
    ("a\x00b\x1f\x7f.pdf", "ab.pdf"),
    ("folder/", ""),
    (None, ""),
    ("", ""),
])
def test_nama_asli_bersih(masuk, keluar):
    assert nama_asli_bersih(masuk) == keluar


def test_nama_asli_dipotong_255_karakter():
    assert len(nama_asli_bersih("a" * 400 + ".pdf")) == 255


@pytest.mark.parametrize("masuk,keluar", [
    ("Laporan Akhir (final).PDF", "Laporan_Akhir_final.pdf"),
    ("arsip.tar.gz", "arsip.tar.gz"),
    ("README", "README"),
    ("Laporan-é.pdf", "Laporan.pdf"),
    ("a.p df", "a.pdf"),
    ("...", "berkas"),
    ("", "berkas"),
    (None, "berkas"),
    (".htaccess", "berkas.htaccess"),
    ("../../etc/passwd", "passwd"),
])
def test_nama_aman(masuk, keluar):
    assert nama_aman(masuk) == keluar


@pytest.mark.parametrize("nama", NAMA_BERBAHAYA)
def test_nama_aman_hanya_karakter_jinak_dan_terbatas(nama):
    hasil = nama_aman(nama)
    assert re.fullmatch(r"[A-Za-z0-9._-]+", hasil), hasil
    assert "/" not in hasil and "\\" not in hasil
    assert not hasil.startswith(".") and len(hasil) <= 80 + 1 + 10


def test_nama_aman_memotong_pokok_80_dan_ekstensi_10():
    pokok, _, ekstensi = nama_aman("a" * 200 + "." + "E" * 30).rpartition(".")
    assert (len(pokok), ekstensi) == (80, "e" * 10)


# --------------------------------------------------------------------- kunci

def test_kunci_bukti_berbentuk_tetap_dan_unik():
    pola = r"bukti/2026/DISPUSIP/12/[0-9a-f]{16}-laporan\.pdf"
    a, b = kunci_bukti(2026, "DISPUSIP", 12, "laporan.pdf"), kunci_bukti(2026, "DISPUSIP", 12, "laporan.pdf")
    assert re.fullmatch(pola, a) and re.fullmatch(pola, b) and a != b


def test_kunci_spd_pemda_memuat_tahun_saja_dan_unik():
    """Satuan Pemerintah Daerah (IID) milik seluruh kabupaten: tidak ada folder OPD."""
    pola = r"spd/2026/[0-9a-f]{16}-nama\.pdf"
    a, b = kunci_spd(2026, "nama.pdf"), kunci_spd(2026, "nama.pdf")
    assert re.fullmatch(pola, a) and re.fullmatch(pola, b) and a != b


def test_kunci_spd_pemda_tidak_bisa_menyusupkan_jalur_lewat_nama():
    kunci = kunci_spd(2026, "../../sk.pdf")
    bagian = kunci.split("/")
    assert len(bagian) == 3 and bagian[:2] == ["spd", "2026"] and ".." not in bagian and "" not in bagian
    assert not kunci.startswith("/") and "\\" not in kunci


def test_kunci_spd_opd_memuat_tahun_dan_kode_opd_dan_unik():
    """Satuan Perangkat Daerah (IIPD) dinilai per PD: berkasnya disimpan di bawah kode OPD-nya."""
    pola = r"spd/2026/DINKES/[0-9a-f]{16}-nama\.pdf"
    a, b = kunci_spd_opd(2026, "DINKES", "nama.pdf"), kunci_spd_opd(2026, "DINKES", "nama.pdf")
    assert re.fullmatch(pola, a) and re.fullmatch(pola, b) and a != b


@pytest.mark.parametrize("kode", ["../../x", "..", "", "A/B", "DINAS KES/../x", "\\\\server\\share", "a\x00b"])
def test_kode_opd_pada_kunci_spd_opd_tidak_bisa_menyusupkan_jalur(kode):
    kunci = kunci_spd_opd(2026, kode, "../../sk.pdf")
    bagian = kunci.split("/")
    assert len(bagian) == 4 and bagian[:2] == ["spd", "2026"]
    assert ".." not in bagian and "" not in bagian
    assert not kunci.startswith("/") and "\\" not in kunci and "\x00" not in kunci


@pytest.mark.parametrize("kode", ["../../x", "..", "", "A/B", "DINAS KES/../x", "\\\\server\\share", "a\x00b"])
def test_kode_opd_tidak_bisa_menyusupkan_jalur(kode):
    kunci = kunci_bukti(2026, kode, 5, "../../laporan.pdf")
    bagian = kunci.split("/")
    assert len(bagian) == 5 and bagian[:2] == ["bukti", "2026"] and bagian[3] == "5"
    assert ".." not in bagian and "" not in bagian
    assert not kunci.startswith("/") and "\\" not in kunci and "\x00" not in kunci


def test_segmen_kosong_atau_hanya_titik_menjadi_x():
    assert storage._segmen("..") == "x" and storage._segmen("") == "x" and storage._segmen("-_.") == "x"


def test_tipe_isi():
    assert tipe_isi("a.pdf") == "application/pdf"
    assert tipe_isi("foto.PNG") == "image/png" and tipe_isi("v.mp4") == "video/mp4"
    assert tipe_isi("tanpa-ekstensi") is None and tipe_isi(None) is None


# --------------------------------------------------------------------- folder lokal

@pytest.fixture
def lokal(tmp_path: Path) -> PenyimpananLokal:
    return PenyimpananLokal(tmp_path / "media")


async def test_simpan_url_dan_hapus(lokal: PenyimpananLokal):
    kunci = "bukti/2026/DISPUSIP/12/abc-laporan.pdf"
    await lokal.simpan(kunci, b"%PDF-1.4 isi", "application/pdf")
    assert (lokal.akar / kunci).read_bytes() == b"%PDF-1.4 isi"
    assert lokal.url(kunci) == f"/media/{kunci}"
    await lokal.hapus(kunci)
    assert not (lokal.akar / kunci).exists()
    await lokal.hapus(kunci)                                       # sudah tidak ada: bukan galat


async def test_simpan_menimpa_kunci_yang_sama_dan_bisa_paralel(lokal: PenyimpananLokal):
    await asyncio.gather(*(lokal.simpan(f"k/{i}.bin", bytes([i]) * 10) for i in range(20)))
    assert all((lokal.akar / f"k/{i}.bin").read_bytes() == bytes([i]) * 10 for i in range(20))
    await lokal.simpan("k/0.bin", b"baru")
    assert (lokal.akar / "k/0.bin").read_bytes() == b"baru"


@pytest.mark.parametrize("kunci", ["../luar.txt", "a/../../luar.txt", "/etc/passwd", "bukti/../../../x", ".."])
async def test_kunci_di_luar_folder_ditolak(lokal: PenyimpananLokal, kunci: str, tmp_path: Path):
    with pytest.raises(ValueError):
        await lokal.simpan(kunci, b"x")
    with pytest.raises(ValueError):
        await lokal.hapus(kunci)
    assert not (tmp_path / "luar.txt").exists()


async def test_kunci_yang_tetap_di_dalam_folder_diizinkan(lokal: PenyimpananLokal):
    await lokal.simpan("a/../b.txt", b"x")                         # setara "b.txt"
    assert (lokal.akar / "b.txt").exists()


async def test_symlink_keluar_folder_ditolak(lokal: PenyimpananLokal, tmp_path: Path):
    luar = tmp_path / "luar"
    luar.mkdir()
    lokal.akar.mkdir(parents=True)
    (lokal.akar / "tautan").symlink_to(luar, target_is_directory=True)
    with pytest.raises(ValueError):
        await lokal.simpan("tautan/rahasia.txt", b"x")
    assert list(luar.iterdir()) == []


def test_penyimpanan_lokal_memakai_jalur_absolut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    assert PenyimpananLokal(Path("media")).akar == (tmp_path / "media").resolve()


# --------------------------------------------------------------------- pabrik dan penghapusan

def test_buat_penyimpanan_memilih_lokal_tanpa_r2(tmp_path: Path):
    penyimpanan = buat_penyimpanan(Settings(debug=True, media_root=tmp_path / "m"))
    assert isinstance(penyimpanan, PenyimpananLokal) and penyimpanan.akar == (tmp_path / "m").resolve()


def test_penyimpanan_r2_menghitung_url_bertanda_tangan_tanpa_jaringan(tmp_path: Path):
    pytest.importorskip("boto3")
    cfg = replace(Settings(debug=True), r2_bucket_name="bukti", r2_access_key_id="AKID",
                  r2_secret_access_key="rahasia", r2_endpoint_url="https://acct.r2.cloudflarestorage.com")
    penyimpanan = buat_penyimpanan(cfg)
    assert isinstance(penyimpanan, storage.PenyimpananR2)
    url = penyimpanan.url("bukti/2026/X/1/abc-laporan.pdf")
    assert url.startswith("https://acct.r2.cloudflarestorage.com/bukti/bukti/2026/X/1/abc-laporan.pdf?")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=3600" in url
    assert "rahasia" not in url


class PenyimpananGagalSebagian:
    def __init__(self, gagal: set[str]) -> None:
        self.gagal = gagal
        self.terhapus: list[str] = []

    async def hapus(self, kunci: str) -> None:
        if kunci in self.gagal:
            raise OSError("disk penuh")
        self.terhapus.append(kunci)


async def test_hapus_diam_diam_lanjut_dan_mencatat_kegagalan(caplog: pytest.LogCaptureFixture):
    penyimpanan = PenyimpananGagalSebagian({"b"})
    with caplog.at_level(logging.ERROR, logger="app.storage"):
        await hapus_diam_diam(penyimpanan, ["a", "b", "c"])            # type: ignore[arg-type]  # tidak melempar
    assert penyimpanan.terhapus == ["a", "c"]
    assert any("b" in r.getMessage() for r in caplog.records)
    assert any(r.exc_info for r in caplog.records)                      # lengkap dengan traceback


async def test_hapus_diam_diam_daftar_kosong():
    await hapus_diam_diam(PenyimpananGagalSebagian(set()), [])
