"""CLI pengelolaan (app/cli.py): pengurai argumen, tabel, kata sandi, terjemahan galat basis data, penjalan
perintah, dan perintah yang tidak butuh basis data (``esa-office-cek``). Murni: ``pytest tests/test_cli.py``.

Perintah yang membaca/menulis basis data diuji terhadap PostgreSQL di ``tests/test_cli_db.py``.
"""
import argparse
import inspect
import io
import socket
import sys
from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace as NS

import pytest

from app import cli
from app.cli import (
    GalatPerintah, Konteks, Perintah, _daftar_perintah, bangun_parser, galat_basis_data, jalankan, main,
    minta_sandi, pastikan_sandi_layak, tabel, tahun_ini,
)
from app.config import WITA, ConfigError, Settings
from tests.idp_palsu import IdP

NAMA_PERINTAH = [
    "seed", "opd-daftar", "opd-tambah", "opd-esa-id", "periode-daftar", "periode-buat", "periode-aktifkan",
    "periode-iid", "indikator-muat", "indikator-panduan", "pengguna-daftar", "pengguna-buat", "pengguna-sandi", "pengguna-ubah",
    "pengguna-lepas-tautan", "esa-office-cek", "import-data", "migrasi-django",
]


def parse(*argv: str) -> argparse.Namespace:
    return bangun_parser().parse_args(list(argv))


def salah_pakai(capsys, *argv: str) -> str:
    """Argumen yang ditolak pengurai: kode keluar 2 dan penjelasan di stderr."""
    with pytest.raises(SystemExit) as e:
        parse(*argv)
    assert e.value.code == 2
    return capsys.readouterr().err


# ================================================================ daftar perintah

def test_semua_perintah_terdaftar_sekali():
    nama = [p.nama for p, _ in _daftar_perintah()]
    assert nama == NAMA_PERINTAH
    assert len(set(nama)) == len(nama)


def test_perintah_yang_tidak_butuh_basis_data():
    assert {p.nama for p, _ in _daftar_perintah() if not p.butuh_db} == {"esa-office-cek"}


@pytest.mark.parametrize("nama", NAMA_PERINTAH)
def test_tiap_perintah_berupa_coroutine_dan_bantuannya_tampil(nama, capsys):
    """``--help`` memformat teks bantuan (karakter ``%`` yang tak di-escape baru ketahuan di sini)."""
    perintah = next(p for p, _ in _daftar_perintah() if p.nama == nama)
    assert inspect.iscoroutinefunction(perintah.fungsi) and perintah.ringkas
    with pytest.raises(SystemExit) as e:
        parse(nama, "--help")
    assert e.value.code == 0
    assert perintah.ringkas in capsys.readouterr().out


def test_bantuan_utama_menyebut_semua_perintah(capsys):
    with pytest.raises(SystemExit) as e:
        parse("--help")
    assert e.value.code == 0
    keluar = capsys.readouterr().out
    assert all(nama in keluar for nama in NAMA_PERINTAH)


def test_tanpa_perintah_atau_perintah_asing_ditolak(capsys):
    assert "required" in salah_pakai(capsys) or "PERINTAH" in salah_pakai(capsys)
    assert "invalid choice" in salah_pakai(capsys, "hapus-semua")


def test_perintah_terpasang_ke_hasil_parse():
    assert parse("opd-daftar")._perintah.nama == "opd-daftar"
    assert parse("esa-office-cek")._perintah.butuh_db is False


# ================================================================ argumen

def test_seed_bawaan():
    a = parse("seed")
    assert (a.tahun, a.admin, a.sandi_operator) == (tahun_ini(), "admin", "admin123")
    assert not a.tanpa_sandi_operator and not a.tanpa_operator


def test_seed_opsi():
    a = parse("seed", "--tahun", "2027", "--admin", "root", "--tanpa-sandi-operator")
    assert (a.tahun, a.admin, a.tanpa_sandi_operator) == (2027, "root", True)
    assert parse("seed", "--tanpa-operator").tanpa_operator is True
    assert parse("seed", "--sandi-operator", "Kata-Sandi-Panjang-1").sandi_operator == "Kata-Sandi-Panjang-1"


@pytest.mark.parametrize("opsi", [
    ["--tanpa-sandi-operator", "--tanpa-operator"],
    ["--sandi-operator", "x", "--tanpa-operator"],
    ["--sandi-operator", "x", "--tanpa-sandi-operator"],
])
def test_seed_opsi_operator_saling_meniadakan(capsys, opsi):
    assert "not allowed with" in salah_pakai(capsys, "seed", *opsi)


@pytest.mark.parametrize("tahun,pesan", [("0", "lebih dari 0"), ("-5", "lebih dari 0"), ("abc", "bukan bilangan bulat"),
                                         ("20x7", "bukan bilangan bulat"), ("2027.5", "bukan bilangan bulat")])
def test_tahun_harus_bilangan_bulat_positif(capsys, tahun, pesan):
    assert pesan in salah_pakai(capsys, "seed", "--tahun", tahun)


def test_tahun_ini_menurut_wita():
    assert tahun_ini() == datetime.now(WITA).year


def test_periode_buat():
    a = parse("periode-buat", "--tahun", "2027", "--buka", "2027-01-15", "--tutup", "2027-03-31", "--aktif",
              "--catatan", "uji")
    assert (a.tahun, a.buka, a.tutup, a.aktif, a.catatan) == (2027, date(2027, 1, 15), date(2027, 3, 31), True, "uji")
    sederhana = parse("periode-buat", "--tahun", "2028")
    assert (sederhana.buka, sederhana.tutup, sederhana.aktif, sederhana.catatan) == (None, None, False, "")


def test_periode_buat_bawaan_parameter_iid_mengikuti_tahun():
    sederhana = parse("periode-buat", "--tahun", "2028")
    assert (sederhana.pembagi, sederhana.min_urusan) == (None, None)       # None = ikut tabel juknis IID menurut tahun


def test_periode_buat_membawa_parameter_iid_tahun_itu():
    """Pembagi minimal dan syarat urusan wajib pelayanan dasar milik IID kabupaten (juknis Kemendagri); IIPD
    memakai pembagi MAKS(2, n) dan batas 10 inovasi yang tetap."""
    a = parse("periode-buat", "--tahun", "2027", "--pembagi", "16", "--min-urusan", "5")
    assert (a.pembagi, a.min_urusan) == (16, 5)


def test_periode_iid():
    bawaan = parse("periode-iid")
    assert (bawaan.tahun, bawaan.pembagi, bawaan.min_urusan) == (None, None, None)      # periode aktif, hanya tampilkan
    a = parse("periode-iid", "2027", "--pembagi", "14", "--min-urusan", "6")
    assert (a.tahun, a.pembagi, a.min_urusan) == (2027, 14, 6)


@pytest.mark.parametrize("opsi,pesan", [(["--pembagi", "0"], "lebih dari 0"), (["--min-urusan", "-1"], "lebih dari 0"),
                                        (["--pembagi", "dua"], "bukan bilangan bulat")])
def test_periode_iid_menolak_angka_bukan_positif(capsys, opsi, pesan):
    assert pesan in salah_pakai(capsys, "periode-iid", *opsi)


def test_periode_buat_menolak_masukan_keliru(capsys):
    assert "--tahun" in salah_pakai(capsys, "periode-buat")
    assert "TTTT-BB-HH" in salah_pakai(capsys, "periode-buat", "--tahun", "2027", "--buka", "15/01/2027")
    assert "TTTT-BB-HH" in salah_pakai(capsys, "periode-buat", "--tahun", "2027", "--tutup", "2027-02-30")


def test_periode_aktifkan_dan_indikator_muat():
    assert parse("periode-aktifkan", "2027").tahun == 2027
    assert parse("indikator-muat").tahun is None and parse("indikator-muat", "2027").tahun == 2027


def test_perintah_tahun_wajib_ditolak_tanpa_tahun(capsys):
    assert "tahun" in salah_pakai(capsys, "periode-aktifkan")
    assert "tahun" in salah_pakai(capsys, "indikator-panduan")


def test_indikator_panduan():
    a = parse("indikator-panduan", "2027", "18", "--teks", "Unggah SK")
    assert (a.tahun, a.kode, a.aspek, a.teks, a.berkas) == (2027, "18", None, "Unggah SK", None)
    b = parse("indikator-panduan", "2027", "3", "--aspek", "spd", "--berkas", "panduan.txt")
    assert (b.kode, b.aspek, b.teks, b.berkas) == ("3", "spd", None, "panduan.txt")
    assert parse("indikator-panduan", "2027", "3", "--aspek", "sipd").aspek == "sipd"
    assert parse("indikator-panduan", "2027", "3", "--aspek", "spd-pd").aspek == "spd-pd"


def test_indikator_panduan_aspek_hanya_spd_spd_pd_atau_sipd(capsys):
    assert "invalid choice" in salah_pakai(capsys, "indikator-panduan", "2027", "3", "--aspek", "sid")
    assert "invalid choice" in salah_pakai(capsys, "indikator-panduan", "2027", "3", "--aspek", "spd_pd")


def test_opd_tambah():
    a = parse("opd-tambah", "pkm-batutua", "Puskesmas Batutua")
    assert (a.kode, a.nama, a.singkatan) == ("pkm-batutua", "Puskesmas Batutua", None)
    assert parse("opd-tambah", "SDN1", "SD Negeri 1 Ba'a", "--singkatan", "SDN 1").singkatan == "SDN 1"


def test_opd_tambah_wajib_kode_dan_nama(capsys):
    assert "arguments are required" in salah_pakai(capsys, "opd-tambah")
    assert "arguments are required" in salah_pakai(capsys, "opd-tambah", "PKM1")


def test_pengguna_buat_bawaan():
    a = parse("pengguna-buat", "budi")
    assert (a.username, a.peran, a.opd, a.nama, a.email, a.nip, a.telepon) == ("budi", "operator", None, "", "", "", "")
    assert a.sandi is None and not a.sandi_stdin and not a.tanpa_sandi
    assert a.admin_opd is False                              # Admin OPD harus diminta eksplisit


def test_pengguna_buat_admin_opd():
    assert parse("pengguna-buat", "budi", "--opd", "DINKES", "--admin-opd").admin_opd is True


def test_pengguna_buat_lengkap():
    a = parse("pengguna-buat", "budi", "--peran", "verifikator", "--nama", "Budi Santoso", "--email", "b@x.go.id",
              "--nip", "1980", "--telepon", "0812", "--sandi-stdin")
    assert (a.peran, a.nama, a.email, a.nip, a.telepon, a.sandi_stdin) == (
        "verifikator", "Budi Santoso", "b@x.go.id", "1980", "0812", True)
    assert parse("pengguna-buat", "budi", "--opd", "DINKES", "--tanpa-sandi").tanpa_sandi is True


@pytest.mark.parametrize("opsi,pesan", [
    (["--peran", "kepala"], "invalid choice"),
    (["--sandi", "x", "--sandi-stdin"], "not allowed with"),
    (["--sandi", "x", "--tanpa-sandi"], "not allowed with"),
    (["--sandi-stdin", "--tanpa-sandi"], "not allowed with"),
])
def test_pengguna_buat_menolak_opsi_bertabrakan(capsys, opsi, pesan):
    assert pesan in salah_pakai(capsys, "pengguna-buat", "budi", *opsi)


def test_pengguna_sandi_tidak_punya_opsi_tanpa_sandi(capsys):
    assert parse("pengguna-sandi", "budi", "--sandi-stdin").sandi_stdin is True
    assert "unrecognized arguments" in salah_pakai(capsys, "pengguna-sandi", "budi", "--tanpa-sandi")


def test_pengguna_ubah_bawaan_tidak_mengubah_apa_pun():
    a = parse("pengguna-ubah", "budi")
    assert (a.peran, a.opd, a.tanpa_opd, a.nama, a.email, a.nip, a.telepon, a.aktif, a.nonaktif) == (
        None, None, False, None, None, None, None, False, False)
    assert (a.admin_opd, a.bukan_admin_opd) == (False, False)


def test_pengguna_ubah_admin_opd():
    assert parse("pengguna-ubah", "budi", "--admin-opd").admin_opd is True
    assert parse("pengguna-ubah", "budi", "--bukan-admin-opd").bukan_admin_opd is True


def test_pengguna_ubah_nilai_kosong_berbeda_dari_tidak_diberikan():
    """``--nama ""`` mengosongkan nama; tanpa opsi itu nama dibiarkan (None)."""
    assert parse("pengguna-ubah", "budi", "--nama", "").nama == ""


@pytest.mark.parametrize("opsi", [["--aktif", "--nonaktif"], ["--opd", "DINKES", "--tanpa-opd"],
                                  ["--admin-opd", "--bukan-admin-opd"]])
def test_pengguna_ubah_menolak_opsi_bertabrakan(capsys, opsi):
    assert "not allowed with" in salah_pakai(capsys, "pengguna-ubah", "budi", *opsi)


def test_opd_esa_id():
    a = parse("opd-esa-id", "DISDIK", "abc-123")
    assert (a.kode, a.esa_id, a.hapus) == ("DISDIK", "abc-123", False)
    b = parse("opd-esa-id", "DISDIK", "--hapus")
    assert (b.esa_id, b.hapus) == (None, True)


def test_pengguna_daftar_menyaring_peran(capsys):
    assert parse("pengguna-daftar", "--peran", "admin", "--opd", "DINKES").peran == "admin"
    assert "invalid choice" in salah_pakai(capsys, "pengguna-daftar", "--peran", "raja")


def test_import_data():
    a = parse("import-data", "a.pdf", "folder/", "--dry-run", "--status", "draft", "--tahun", "2027", "--opd", "DINKES",
              "--pengguna", "admin", "--perbarui")
    assert a.sumber == ["a.pdf", "folder/"] and a.dry_run and a.perbarui
    assert (a.status, a.tahun, a.opd, a.pengguna) == ("draft", 2027, "DINKES", "admin")
    bawaan = parse("import-data", "a.pdf")
    assert (bawaan.status, bawaan.tahun, bawaan.dry_run, bawaan.perbarui) == ("terverifikasi", None, False, False)


def test_import_data_menolak_status_asing_dan_tanpa_sumber(capsys):
    assert "invalid choice" in salah_pakai(capsys, "import-data", "a.pdf", "--status", "selesai")
    assert "sumber" in salah_pakai(capsys, "import-data")


# ================================================================ tabel

def test_tabel_rata_kiri_selebar_isi():
    assert tabel(("KODE", "NAMA"), [("A", "Panjang sekali"), ("BBBBB", "x")]) == [
        "KODE   NAMA", "-----  --------------", "A      Panjang sekali", "BBBBB  x"]


def test_tabel_tanpa_baris_dan_sel_bukan_teks():
    assert tabel(("A", "BB"), []) == ["A  BB", "-  --"]
    assert tabel(("N", "ON"), [(1, True), (22, None)]) == ["N   ON", "--  ----", "1   True", "22  None"]


# ================================================================ kata sandi

def test_minta_sandi_dari_opsi():
    assert minta_sandi(NS(sandi="rahasia-panjang-1", sandi_stdin=False)) == "rahasia-panjang-1"
    assert minta_sandi(NS(sandi="", sandi_stdin=False)) == ""          # kosong itu sengaja; kebijakan yang menolak


def test_minta_sandi_dari_stdin(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("rahasia-dari-pipa\nbaris-kedua\n"))
    assert minta_sandi(NS(sandi=None, sandi_stdin=True)) == "rahasia-dari-pipa"


@pytest.mark.parametrize("isi", ["", "\n", "\r\n"])
def test_minta_sandi_stdin_kosong_ditolak(monkeypatch, isi):
    monkeypatch.setattr(sys, "stdin", io.StringIO(isi))
    with pytest.raises(GalatPerintah, match="stdin"):
        minta_sandi(NS(sandi=None, sandi_stdin=True))


def test_minta_sandi_interaktif_dua_kali(monkeypatch):
    jawaban = iter(["Sama-Sama-123", "Sama-Sama-123"])
    tanya: list[str] = []
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": (tanya.append(prompt), next(jawaban))[1])
    assert minta_sandi(NS(sandi=None, sandi_stdin=False), label="Kata sandi baru untuk budi") == "Sama-Sama-123"
    assert tanya == ["Kata sandi baru untuk budi: ", "Ulangi: "]


def test_minta_sandi_interaktif_tidak_sama(monkeypatch):
    jawaban = iter(["satu-satu-111", "dua-dua-222"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(jawaban))
    with pytest.raises(GalatPerintah, match="tidak sama"):
        minta_sandi(NS(sandi=None, sandi_stdin=False))


def test_sandi_lemah_ditolak_kebijakan():
    for lemah in ("pendek1", "1234567890", "password123", "", "\ud800tidak-sah-123"):
        with pytest.raises(GalatPerintah, match="Kata sandi ditolak"):
            pastikan_sandi_layak(lemah)
    pastikan_sandi_layak("Kuda-Biru-Meja-847!")


def test_kemiripan_dengan_data_akun_hanya_diperiksa_bila_akunnya_diberikan():
    akun = NS(username="budi.santoso", nama="Budi Santoso", nip="", email="")
    pastikan_sandi_layak("budi.santoso123")
    with pytest.raises(GalatPerintah, match="mirip"):
        pastikan_sandi_layak("budi.santoso123", akun)


# ================================================================ galat basis data

class GalatAsyncpg(Exception):
    pass


GalatAsyncpg.__module__ = "asyncpg.exceptions"


class GalatDBAPI(Exception):
    """Mirip ``sqlalchemy.exc.DBAPIError``: galat DB-API aslinya ada di ``.orig``."""

    def __init__(self, orig: Exception) -> None:
        super().__init__("(wrapped) " + str(orig))
        self.orig = orig


@pytest.mark.parametrize("galat", [
    ConnectionRefusedError(111, "Connect call failed ('127.0.0.1', 5432)"),
    ConnectionResetError(104, "reset"), TimeoutError("timeout"), socket.gaierror(-2, "Name or service not known"),
])
def test_galat_sambungan_diterjemahkan(galat):
    hasil = galat_basis_data(galat)
    assert isinstance(hasil, GalatPerintah) and "Tidak dapat terhubung ke basis data" in str(hasil)


def test_galat_mentah_asyncpg_diterjemahkan():
    hasil = galat_basis_data(GalatAsyncpg('password authentication failed for user "sando"'))
    assert "menolak sambungan" in str(hasil) and "password authentication failed" in str(hasil)


def test_skema_belum_ada_menunjuk_alembic():
    hasil = galat_basis_data(GalatDBAPI(Exception('relation "opd" does not exist')))
    assert hasil is not None and 'relation "opd" does not exist' in str(hasil) and "alembic upgrade head" in str(hasil)


@pytest.mark.parametrize("galat", [
    ValueError("bug"), KeyError("x"), GalatDBAPI(Exception("duplicate key value violates unique constraint")),
    PermissionError("tidak boleh"), FileNotFoundError("tidak ada"),
])
def test_galat_lain_dibiarkan_naik(galat):
    assert galat_basis_data(galat) is None


# ================================================================ penjalan perintah

class SesiPalsu:
    def __init__(self) -> None:
        self.ditutup = False

    async def __aenter__(self) -> "SesiPalsu":
        return self

    async def __aexit__(self, *exc) -> bool:
        self.ditutup = True
        return False


def args_uji(fungsi, *, butuh_db: bool = True) -> argparse.Namespace:
    return argparse.Namespace(_perintah=Perintah("uji", fungsi, "uji", butuh_db))


async def test_jalankan_meneruskan_konteks_dan_kode_keluar(cfg):
    terlihat = {}

    async def perintah(ctx: Konteks, args):
        terlihat.update(db=ctx.db, cfg=ctx.cfg, transport=ctx.transport)
        ctx.kode_keluar = 1

    sesi, transport = SesiPalsu(), object()
    kode = await jalankan(args_uji(perintah), cfg, session_factory=lambda: sesi, transport=transport)
    assert kode == 1 and sesi.ditutup
    assert terlihat == {"db": sesi, "cfg": cfg, "transport": transport}


async def test_jalankan_perintah_tanpa_basis_data_tidak_membuka_sesi(cfg):
    async def perintah(ctx: Konteks, args):
        assert ctx.db is None

    def pabrik():
        raise AssertionError("sesi tidak boleh dibuka")

    assert await jalankan(args_uji(perintah, butuh_db=False), cfg, session_factory=pabrik) == 0


@pytest.mark.parametrize("galat", [ConnectionRefusedError(111, "ditolak"), socket.gaierror(-2, "tak dikenal"),
                                   TimeoutError("lama")])
async def test_jalankan_menerjemahkan_galat_sambungan(cfg, galat):
    async def perintah(ctx, args):
        raise galat

    sesi = SesiPalsu()
    with pytest.raises(GalatPerintah, match="Tidak dapat terhubung ke basis data") as e:
        await jalankan(args_uji(perintah), cfg, session_factory=lambda: sesi)
    assert e.value.__cause__ is galat and sesi.ditutup


async def test_jalankan_menerjemahkan_skema_belum_ada(cfg):
    async def perintah(ctx, args):
        raise GalatDBAPI(Exception('relation "opd" does not exist'))

    with pytest.raises(GalatPerintah, match="alembic upgrade head"):
        await jalankan(args_uji(perintah), cfg, session_factory=SesiPalsu)


async def test_jalankan_membiarkan_galat_perintah_dan_bug_apa_adanya(cfg):
    sengaja = GalatPerintah("Pengguna 'x' tidak ditemukan.")

    async def tolak(ctx, args):
        raise sengaja

    async def bug(ctx, args):
        raise ValueError("bug")

    with pytest.raises(GalatPerintah) as e:
        await jalankan(args_uji(tolak), cfg, session_factory=SesiPalsu)
    assert e.value is sengaja
    with pytest.raises(ValueError, match="bug"):
        await jalankan(args_uji(bug), cfg, session_factory=SesiPalsu)


async def test_jalankan_menolak_bila_basis_data_belum_dikonfigurasi(cfg):
    async def perintah(ctx, args):
        raise AssertionError("tidak boleh dijalankan")

    belum = replace(cfg, db_dikonfigurasi=False, debug=False)
    with pytest.raises(GalatPerintah, match="DATABASE_URL"):
        await jalankan(args_uji(perintah), belum)


async def test_jalankan_menolak_url_basis_data_non_postgres(cfg):
    async def perintah(ctx, args):
        raise AssertionError("tidak boleh dijalankan")

    sqlite = replace(cfg, database_url="sqlite:///rahasia.db", db_dikonfigurasi=True)
    with pytest.raises(GalatPerintah, match="PostgreSQL") as e:
        await jalankan(args_uji(perintah), sqlite)
    assert "rahasia" not in str(e.value)


# ================================================================ esa-office-cek

async def test_esa_cek_tanpa_sso_menjelaskan_cara_menyalakannya(cfg, capsys):
    with pytest.raises(GalatPerintah, match="ESA_OFFICE_ISSUER kosong"):
        await jalankan(parse("esa-office-cek"), cfg)
    assert capsys.readouterr().out == ""


async def test_esa_cek_ok_dan_tidak_membocorkan_rahasia(cfg_esa, idp, capsys):
    kode = await jalankan(parse("esa-office-cek"), cfg_esa, transport=idp)
    keluar = capsys.readouterr().out
    assert kode == 0
    assert "Discovery          : OK" in keluar and "JWKS               : OK" in keluar
    assert "terbaca dengan benar" in keluar
    assert IdP.CLIENT_SECRET not in keluar and IdP.CLIENT_SECRET.split(":")[0] not in keluar
    assert idp.redirect_uri in keluar            # operator perlu tahu persis alamat yang didaftarkan


async def test_esa_cek_melaporkan_esa_office_yang_mati(cfg_esa, idp, capsys):
    idp.putus = True
    with pytest.raises(GalatPerintah, match="Ada masalah pada SSO Esa Office"):
        await jalankan(parse("esa-office-cek"), cfg_esa, transport=idp)
    assert "Discovery          : GAGAL" in capsys.readouterr().out


async def test_esa_cek_melaporkan_setelan_yang_salah(cfg_esa, idp, capsys):
    with pytest.raises(GalatPerintah, match="Ada masalah"):
        await jalankan(parse("esa-office-cek"), replace(cfg_esa, esa_client_secret=""), transport=idp)
    assert "SALAH" in capsys.readouterr().out


# ================================================================ main

def pakai_setelan(monkeypatch, cfg: Settings) -> None:
    monkeypatch.setattr(Settings, "dari_lingkungan", classmethod(lambda cls, env_file=None: cfg))


def test_main_galat_perintah_ke_stderr_tanpa_traceback(monkeypatch, cfg, capsys):
    pakai_setelan(monkeypatch, cfg)
    assert main(["esa-office-cek"]) == 1
    keluar = capsys.readouterr()
    assert keluar.err.startswith("Galat: ESA_OFFICE_ISSUER kosong") and "Traceback" not in keluar.err
    assert keluar.out == ""


def test_main_galat_konfigurasi(monkeypatch, capsys):
    def rusak(cls, env_file=None):
        raise ConfigError("DB_POOL_SIZE harus berupa angka terhingga lebih dari 0.")

    monkeypatch.setattr(Settings, "dari_lingkungan", classmethod(rusak))
    assert main(["esa-office-cek"]) == 1
    assert capsys.readouterr().err == "Galat: DB_POOL_SIZE harus berupa angka terhingga lebih dari 0.\n"


def test_main_salah_pakai_keluar_dengan_kode_dua(capsys):
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_main_dibatalkan_dengan_ctrl_c(monkeypatch, capsys):
    def dibatalkan(coro):
        coro.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.asyncio, "run", dibatalkan)
    assert main(["opd-daftar"]) == 130
    assert capsys.readouterr().err == "Dibatalkan.\n"
