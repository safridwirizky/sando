"""Perintah CLI (``app/cli.py``) dijalankan terhadap PostgreSQL sungguhan.

Tiap perintah dijalankan lewat fixture ``jalan`` (``tests/conftest_api.py``, pembantunya di
``tests/fabrik_cli.py``) dan keluarannya dibaca dari ``capsys``. Pengurai argumen, pembantu (``tabel``,
``minta_sandi``) dan penerjemahan galat sambungan diuji tanpa basis data di ``tests/test_cli.py``; impor PDF
ada di ``tests/test_impor_db.py`` dan ``migrasi-django`` di ``tests/test_migrasi_django_db.py``.

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
import io
import sys
from datetime import date
from typing import Any

import pytest

from app import konstanta as k
from app.data_awal import DAFTAR_OPD, baris_katalog
from app.esa_office import PENYEDIA
from tests.fabrik import Dunia, ambil, buat_inovasi_terverifikasi, buat_pengguna, hitung, masuk, tahun_aktif
from tests.fabrik_cli import (
    Jalan, akun, cari, indikator, jejak, jumlah_pengguna, menurut, opd_dari, sandi_cocok, tabel_dari,
)

SANDI_PJG = "SandiPanjang123"        # lolos kebijakan kata sandi (minimal 10 karakter, bukan angka semua)
SANDI_BARU = "SandiBaru!2026x"
N_OPD = len(DAFTAR_OPD)


# ------------------------------------------------------------------ seed

async def test_seed_membuat_semuanya_dan_sandi_admin_yang_dicetak_berlaku(jalan: Jalan, db: Any, klien: Any) -> None:
    from app.models import OPD, Indikator, Pengguna, Periode

    h = await jalan("seed", "--tahun", "2027", "--tanpa-sandi-operator")
    assert h.kode == 0 and h.galat == ""
    assert f"{N_OPD} OPD siap ({N_OPD} baru)." in h.keluar
    assert f"{N_OPD} akun operator baru dibuat TANPA kata sandi lokal" in h.keluar
    assert "Periode 2027 aktif (baru). 40 baris indikator dimuat." in h.keluar
    assert "Akun administrator dibuat." in h.keluar and "Pengguna  : admin" in h.keluar
    assert "Ingat: laporkan minimal 14 inovasi dan minimal 6 dari 6 urusan wajib pelayanan dasar." in h.keluar
    assert await hitung(db, OPD) == N_OPD and await hitung(db, Pengguna) == N_OPD + 1
    assert await hitung(db, Pengguna, Pengguna.password_hash.is_(None)) == N_OPD         # hanya admin yang bersandi
    assert await hitung(db, Periode) == 1 and await hitung(db, Indikator) == 40
    assert await tahun_aktif(db) == [2027]

    sandi = cari(r"Kata sandi: (\S+)", h.keluar)
    api = await masuk(klien, "admin", sandi)                                # sandi yang dicetak benar-benar berlaku
    assert (await api.get("/api/auth/saya")).json()["peran"] == k.ADMIN


async def test_seed_diulang_tidak_menggandakan_dan_tidak_mencetak_sandi_lagi(jalan: Jalan, db: Any) -> None:
    from app.models import OPD, Indikator, Pengguna

    await jalan("seed", "--tahun", "2027", "--tanpa-sandi-operator")
    pertama = (await akun(db, "admin")).password_hash

    h = await jalan("seed", "--tahun", "2027", "--tanpa-sandi-operator")
    assert h.kode == 0 and f"{N_OPD} OPD siap (0 baru)." in h.keluar
    assert "0 akun operator baru dibuat TANPA kata sandi lokal" in h.keluar
    assert "Periode 2027 aktif. 40 baris indikator dimuat." in h.keluar and "(baru)" not in h.keluar
    assert "Akun administrator sudah ada, dilewati." in h.keluar and "Kata sandi:" not in h.keluar
    assert await hitung(db, OPD) == N_OPD and await hitung(db, Pengguna) == N_OPD + 1
    assert await hitung(db, Indikator) == 40
    assert (await akun(db, "admin")).password_hash == pertama


async def test_seed_sandi_bawaan_operator_dicetak_dengan_peringatan_dan_bisa_dipakai(
        jalan: Jalan, db: Any, klien: Any) -> None:
    h = await jalan("seed", "--tahun", "2027")
    assert h.kode == 0 and f"{N_OPD} akun operator baru dibuat" in h.keluar
    assert "sandi awal 'admin123' untuk semua" in h.keluar and "WAJIB diganti" in h.keluar

    disdik = await akun(db, "disdik")                                       # username = kode OPD huruf kecil
    assert disdik.peran == k.OPERATOR and disdik.password_hash.startswith("$argon2")
    api = await masuk(klien, "disdik", "admin123")
    profil = (await api.get("/api/auth/saya")).json()
    assert profil["peran"] == k.OPERATOR and profil["opd"]["kode"] == "DISDIK"

    ulang = await jalan("seed", "--tahun", "2027")                          # tak ada akun baru: tak ada peringatan
    assert "0 akun operator baru dibuat" in ulang.keluar and "WAJIB diganti" not in ulang.keluar


async def test_seed_menolak_sandi_operator_yang_lemah_sebelum_menyentuh_basis_data(jalan: Jalan, db: Any) -> None:
    from app.models import OPD

    h = await jalan("seed", "--tahun", "2027", "--sandi-operator", "pendek")
    assert h.kode == 1 and "Kata sandi ditolak" in h.galat
    assert await hitung(db, OPD) == 0 and await jumlah_pengguna(db) == 0


async def test_seed_tanpa_operator_dan_admin_pilihan(jalan: Jalan, db: Any) -> None:
    h = await jalan("seed", "--tahun", "2027", "--tanpa-operator", "--admin", "pengelola")
    assert h.kode == 0 and "Akun operator OPD tidak dibuat (--tanpa-operator)." in h.keluar
    assert "Pengguna  : pengelola" in h.keluar
    assert await jumlah_pengguna(db) == 1
    pengelola = await akun(db, "pengelola")
    assert pengelola.peran == k.ADMIN and pengelola.is_staff and pengelola.is_superuser


async def test_seed_tahun_berikutnya_memindahkan_periode_aktif(jalan: Jalan, db: Any) -> None:
    from app.models import Indikator

    await jalan("seed", "--tahun", "2027", "--tanpa-operator")
    h = await jalan("seed", "--tahun", "2028", "--tanpa-operator")
    assert "Periode 2028 aktif (baru)." in h.keluar
    assert await tahun_aktif(db) == [2028] and await hitung(db, Indikator) == 80


# ------------------------------------------------------------------ OPD

async def test_opd_daftar_menampilkan_id_esa_status_dan_jumlah_akun(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    dinkes = dunia.opd["DINKES"]
    await buat_pengguna(db, "satu", opd=dinkes)
    await buat_pengguna(db, "dua", opd=dinkes)
    dinkes.esa_id = "pd-dinkes"
    dunia.opd["DISDIK"].aktif = False
    await db.commit()

    h = await jalan("opd-daftar")
    assert h.kode == 0 and h.keluar.rstrip().endswith(f"{N_OPD} OPD.")
    baris = menurut(tabel_dari(h.keluar), "KODE")
    assert len(baris) == N_OPD and set(baris) == {kode for kode, _ in DAFTAR_OPD}
    assert baris["DINKES"] == {"KODE": "DINKES", "NAMA": "Dinas Kesehatan", "ID ESA OFFICE": "pd-dinkes",
                               "AKTIF": "ya", "AKUN": "2"}
    assert baris["DISDIK"]["AKTIF"] == "tidak" and baris["DISDIK"]["ID ESA OFFICE"] == "-"
    assert baris["DISDIK"]["AKUN"] == "0" and baris["SETWAN"]["AKUN"] == "0"


async def test_opd_daftar_basis_data_kosong(jalan: Jalan) -> None:
    h = await jalan("opd-daftar")
    assert h.kode == 0 and tabel_dari(h.keluar) == [] and "0 OPD." in h.keluar


async def test_opd_esa_id_mengatur_dan_mengosongkan(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    h = await jalan("opd-esa-id", "disdik", "  pd-123  ")                   # kode bebas huruf besar-kecil; spasi dipangkas
    assert h.kode == 0 and "DISDIK: ID Esa Office diatur ke pd-123." in h.keluar
    assert (await opd_dari(db, "DISDIK")).esa_id == "pd-123"
    assert await jejak(db, "ubah ID Esa Office OPD (CLI)") == [("DISDIK", "esa_id=pd-123")]

    h = await jalan("opd-esa-id", "DISDIK", "--hapus")
    assert h.kode == 0 and "DISDIK: ID Esa Office dikosongkan." in h.keluar
    assert (await opd_dari(db, "DISDIK")).esa_id == ""
    assert await jejak(db, "ubah ID Esa Office OPD (CLI)") == [("DISDIK", "esa_id=pd-123"), ("DISDIK", "esa_id=-")]


async def test_opd_esa_id_yang_sudah_dipakai_opd_lain_ditolak_tanpa_jejak(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await jalan("opd-esa-id", "DISDIK", "pd-123")
    h = await jalan("opd-esa-id", "DINKES", "pd-123")
    assert h.kode == 1 and "ID Esa Office 'pd-123' sudah dipakai OPD lain." in h.galat
    assert (await opd_dari(db, "DINKES")).esa_id == "" and (await opd_dari(db, "DISDIK")).esa_id == "pd-123"
    assert len(await jejak(db, "ubah ID Esa Office OPD (CLI)")) == 1         # percobaan yang gagal tak meninggalkan baris


@pytest.mark.parametrize("argv,pesan", [
    (["opd-esa-id", "DISDIK"], "Beri ESA_ID, atau pakai --hapus (salah satu)."),
    (["opd-esa-id", "DISDIK", "pd-1", "--hapus"], "Beri ESA_ID, atau pakai --hapus (salah satu)."),
    (["opd-esa-id", "DISDIK", "   "], "ESA_ID tidak boleh kosong"),
    (["opd-esa-id", "ZZZ", "pd-1"], "OPD dengan kode 'ZZZ' tidak ditemukan"),
])
async def test_opd_esa_id_masukan_yang_keliru(jalan: Jalan, db: Any, dunia: Dunia, argv: list[str], pesan: str) -> None:
    h = await jalan(*argv)
    assert h.kode == 1 and pesan in h.galat
    assert (await opd_dari(db, "DISDIK")).esa_id == ""


# ------------------------------------------------------------------ periode dan indikator

async def test_periode_buat_lengkap_langsung_aktif(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from app.models import Indikator, Periode

    h = await jalan("periode-buat", "--tahun", "2028", "--pembagi", "16", "--min-urusan", "5",
                    "--buka", "2028-01-01", "--tutup", "2028-12-31", "--catatan", "tahun uji", "--aktif")
    assert h.kode == 0
    assert ("Periode 2028 dibuat dan diaktifkan (pembagi 16, minimal 5 urusan pelayanan dasar). "
            "40 baris indikator dimuat.") in h.keluar
    periode = await ambil(db, Periode, Periode.tahun == 2028)
    assert (periode.aktif, periode.pembagi_minimal, periode.min_urusan_yandas) == (True, 16, 5)
    assert (periode.window_buka, periode.window_tutup, periode.catatan) == (
        date(2028, 1, 1), date(2028, 12, 31), "tahun uji")
    assert await hitung(db, Indikator, Indikator.periode_id == periode.id) == 40
    assert await tahun_aktif(db) == [2028]                                  # 2027 dinonaktifkan


async def test_periode_buat_tanpa_aktif_tidak_mengubah_periode_aktif(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from app.models import Periode

    h = await jalan("periode-buat", "--tahun", "2029")
    assert h.kode == 0 and "Periode 2029 dibuat (pembagi 14, minimal 6 urusan pelayanan dasar)." in h.keluar
    assert "diaktifkan" not in h.keluar
    periode = await ambil(db, Periode, Periode.tahun == 2029)
    assert periode.aktif is False and (periode.window_buka, periode.window_tutup) == (None, None)
    assert await tahun_aktif(db) == [2027]


async def test_periode_buat_yang_sudah_ada_ditolak(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from app.models import Indikator, Periode

    h = await jalan("periode-buat", "--tahun", "2027", "--pembagi", "99")
    assert h.kode == 1 and "Periode 2027 sudah ada" in h.galat
    assert (await ambil(db, Periode, Periode.tahun == 2027)).pembagi_minimal == 14
    assert await hitung(db, Periode) == 1 and await hitung(db, Indikator) == 40


async def test_periode_daftar_urut_tahun_terbaru_dengan_hitungan(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Inovasi Uji", "Kesehatan")
    await jalan("periode-buat", "--tahun", "2028", "--buka", "2028-01-01", "--tutup", "2028-12-31")

    h = await jalan("periode-daftar")
    assert h.kode == 0
    baris = tabel_dari(h.keluar)
    assert [b["TAHUN"] for b in baris] == ["2028", "2027"]
    assert baris[0] == {"TAHUN": "2028", "AKTIF": "-", "PEMBAGI": "14", "MIN URUSAN": "6", "BUKA": "2028-01-01",
                        "TUTUP": "2028-12-31", "INDIKATOR": "40", "INOVASI": "0"}
    assert baris[1] == {"TAHUN": "2027", "AKTIF": "ya", "PEMBAGI": "14", "MIN URUSAN": "6", "BUKA": "-",
                        "TUTUP": "-", "INDIKATOR": "40", "INOVASI": "1"}


async def test_periode_aktifkan_memindahkan_status_aktif(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await jalan("periode-buat", "--tahun", "2028")
    h = await jalan("periode-aktifkan", "2028")
    assert h.kode == 0 and "Periode 2028 sekarang aktif." in h.keluar
    assert await tahun_aktif(db) == [2028]

    h = await jalan("periode-aktifkan", "2028")                             # sudah aktif: tak ada yang berubah
    assert h.kode == 0 and await tahun_aktif(db) == [2028]

    h = await jalan("periode-aktifkan", "2030")
    assert h.kode == 1 and "Periode 2030 belum ada. Buat dulu: uv run python -m app.cli periode-buat --tahun 2030" in h.galat
    assert await tahun_aktif(db) == [2028]


async def test_indikator_muat_menyegarkan_katalog_dan_membiarkan_panduan(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from app.models import Indikator

    asli = next(b for b in baris_katalog(dunia.periode.id) if b["nomor"] == 16)
    ubah = await indikator(db, 2027, 16)
    ubah.nama, ubah.aktif, ubah.panduan = "Nama diubah", False, "Panduan dari admin"
    await db.commit()

    h = await jalan("indikator-muat")                                       # tanpa tahun: periode aktif
    assert h.kode == 0
    assert "40 baris indikator periode 2027 dimuat ulang dari katalog (kolom 'panduan' tidak diubah)." in h.keluar
    baru = await indikator(db, 2027, 16)
    assert baru.nama == asli["nama"] and baru.aktif is True and baru.panduan == "Panduan dari admin"
    assert await hitung(db, Indikator) == 40


async def test_indikator_muat_memuat_katalog_periode_yang_masih_kosong(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from app.models import Indikator, Periode

    db.add(Periode(tahun=2028))
    await db.commit()
    h = await jalan("indikator-muat", "2028")
    assert h.kode == 0 and "40 baris indikator periode 2028 dimuat ulang" in h.keluar
    periode = await ambil(db, Periode, Periode.tahun == 2028)
    assert await hitung(db, Indikator, Indikator.periode_id == periode.id) == 40


async def test_indikator_muat_tanpa_periode_aktif_atau_periode_tak_dikenal(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    from sqlalchemy import update

    from app.models import Periode

    h = await jalan("indikator-muat", "2030")
    assert h.kode == 1 and "Periode 2030 belum ada" in h.galat

    await db.execute(update(Periode).values(aktif=False))
    await db.commit()
    h = await jalan("indikator-muat")
    assert h.kode == 1 and "Belum ada periode aktif. Berikan --tahun atau jalankan perintah seed dulu." in h.galat


async def test_indikator_panduan_dari_teks(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    h = await jalan("indikator-panduan", "2027", "16", "--teks", "  Surat keputusan kepala daerah  ")
    assert h.kode == 0 and "Panduan indikator 16 (periode 2027) diperbarui." in h.keluar
    assert (await indikator(db, 2027, 16)).panduan == "Surat keputusan kepala daerah"
    assert await jejak(db, "ubah panduan indikator (CLI)") == [("16", "periode 2027")]

    h = await jalan("indikator-panduan", "2027", "5A", "--teks", "Dokumen SPD")      # kode: nomor + sub, huruf bebas
    assert h.kode == 0 and "Panduan indikator 5a (periode 2027) diperbarui." in h.keluar
    assert (await indikator(db, 2027, 5, "a")).panduan == "Dokumen SPD"
    assert (await indikator(db, 2027, 5, "b")).panduan == ""                          # saudaranya tak ikut berubah


async def test_indikator_panduan_dari_berkas_utf8(jalan: Jalan, db: Any, dunia: Dunia, tmp_path: Any) -> None:
    berkas = tmp_path / "panduan.txt"
    berkas.write_text("\n  Daftar hadir\n  Notulen rapat — tanda tangan basah  \n", encoding="utf-8")
    h = await jalan("indikator-panduan", "2027", "17", "--berkas", str(berkas))
    assert h.kode == 0
    assert (await indikator(db, 2027, 17)).panduan == "Daftar hadir\n  Notulen rapat — tanda tangan basah"


async def test_indikator_panduan_berkas_tak_terbaca(jalan: Jalan, db: Any, dunia: Dunia, tmp_path: Any) -> None:
    rusak = tmp_path / "rusak.txt"
    rusak.write_bytes(b"\xff\xfe\x00 bukan UTF-8")
    for berkas in (rusak, tmp_path / "tidak-ada.txt"):
        h = await jalan("indikator-panduan", "2027", "16", "--berkas", str(berkas))
        assert h.kode == 1 and "Berkas panduan tidak dapat dibaca" in h.galat
    assert (await indikator(db, 2027, 16)).panduan == ""


@pytest.mark.parametrize("argv,pesan", [
    (["indikator-panduan", "2027", "16"], "Beri --teks atau --berkas (salah satu)."),
    (["indikator-panduan", "2027", "16", "--teks", "a", "--berkas", "b.txt"], "Beri --teks atau --berkas (salah satu)."),
    (["indikator-panduan", "2027", "99", "--teks", "a"], "Indikator '99' tidak ada pada periode 2027."),
    (["indikator-panduan", "2030", "16", "--teks", "a"], "Periode 2030 belum ada"),
])
async def test_indikator_panduan_masukan_yang_keliru(
        jalan: Jalan, db: Any, dunia: Dunia, argv: list[str], pesan: str) -> None:
    h = await jalan(*argv)
    assert h.kode == 1 and pesan in h.galat
    assert await jejak(db, "ubah panduan indikator (CLI)") == []


# ------------------------------------------------------------------ pengguna: daftar

async def test_pengguna_daftar_kolom_urutan_dan_saringan(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "ani", peran=k.VERIFIKATOR, opd=dunia.opd["BAPPERIDA"], nama="Ani Verifikator")
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"], sandi=None,
                        identity_provider=PENYEDIA, external_subject="sub-budi")
    await buat_pengguna(db, "cici", opd=dunia.opd["DISDIK"], is_active=False)
    await buat_pengguna(db, "dodo", peran=k.ADMIN, is_staff=True, is_superuser=True)

    h = await jalan("pengguna-daftar")
    assert h.kode == 0 and h.keluar.rstrip().endswith("4 pengguna.")
    baris = tabel_dari(h.keluar)
    assert [b["USERNAME"] for b in baris] == ["dodo", "budi", "cici", "ani"]          # peran lalu username
    nilai = menurut(baris, "USERNAME")
    assert nilai["ani"] == {"USERNAME": "ani", "PERAN": "verifikator", "AKTIF": "ya", "OPD": "BAPPERIDA",
                            "ESA OFFICE": "-", "SANDI LOKAL": "ya", "NAMA": "Ani Verifikator"}
    assert nilai["budi"] == {"USERNAME": "budi", "PERAN": "operator", "AKTIF": "ya", "OPD": "DINKES",
                             "ESA OFFICE": PENYEDIA, "SANDI LOKAL": "tidak", "NAMA": "budi"}   # tanpa nama: username
    assert nilai["cici"]["AKTIF"] == "tidak"
    assert nilai["dodo"]["OPD"] == "-" and nilai["dodo"]["PERAN"] == k.ADMIN

    h = await jalan("pengguna-daftar", "--peran", "operator")
    assert [b["USERNAME"] for b in tabel_dari(h.keluar)] == ["budi", "cici"] and "2 pengguna." in h.keluar
    h = await jalan("pengguna-daftar", "--opd", "dinkes")                                 # kode bebas huruf besar-kecil
    assert [b["USERNAME"] for b in tabel_dari(h.keluar)] == ["budi"]
    h = await jalan("pengguna-daftar", "--opd", "zzz")
    assert h.kode == 1 and "OPD dengan kode 'zzz' tidak ditemukan" in h.galat


async def test_pengguna_daftar_kosong(jalan: Jalan) -> None:
    h = await jalan("pengguna-daftar")
    assert h.kode == 0 and tabel_dari(h.keluar) == [] and "0 pengguna." in h.keluar


# ------------------------------------------------------------------ pengguna: buat

async def test_pengguna_buat_verifikator_lengkap_bisa_masuk(jalan: Jalan, db: Any, dunia: Dunia, klien: Any) -> None:
    h = await jalan("pengguna-buat", "  budi  ", "--peran", "verifikator", "--nama", "Budi Santoso",
                    "--email", "budi@contoh.go.id", "--nip", "198001012005011001", "--telepon", "081234",
                    "--sandi", SANDI_PJG)
    assert h.kode == 0 and h.keluar.strip() == "Pengguna 'budi' (verifikator) dibuat."
    budi = await akun(db, "budi")                                           # nama pengguna dipangkas
    assert (budi.peran, budi.nama, budi.email, budi.nip, budi.telepon) == (
        k.VERIFIKATOR, "Budi Santoso", "budi@contoh.go.id", "198001012005011001", "081234")
    assert budi.opd_id is None and budi.is_active and not budi.is_staff and not budi.is_superuser
    assert budi.password_hash.startswith("$argon2") and SANDI_PJG not in budi.password_hash
    assert await jejak(db, "buat pengguna (CLI)") == [("budi", "peran=verifikator")]

    api = await masuk(klien, "budi", SANDI_PJG)
    profil = (await api.get("/api/auth/saya")).json()
    assert profil["peran"] == k.VERIFIKATOR and profil["bisa_verifikasi"] is True


async def test_pengguna_buat_operator_dengan_opd_dan_admin_beristimewa(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await jalan("pengguna-buat", "op_baru", "--opd", "dinkes", "--sandi", SANDI_PJG)
    operator = await akun(db, "op_baru")
    assert operator.peran == k.OPERATOR and operator.opd_id == dunia.opd["DINKES"].id
    assert not operator.is_staff and not operator.is_superuser

    await jalan("pengguna-buat", "root", "--peran", "admin", "--sandi", SANDI_PJG)
    root = await akun(db, "root")
    assert root.peran == k.ADMIN and root.is_staff and root.is_superuser


async def test_pengguna_buat_tanpa_sandi_lokal(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    h = await jalan("pengguna-buat", "esa_saja", "--opd", "DISDIK", "--tanpa-sandi")
    assert h.kode == 0 and "tanpa kata sandi lokal (hanya lewat Esa Office)." in h.keluar
    pengguna = await akun(db, "esa_saja")
    assert pengguna.password_hash is None and not pengguna.punya_sandi_lokal


async def test_pengguna_buat_membaca_sandi_dari_stdin(
        jalan: Jalan, db: Any, dunia: Dunia, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(SANDI_PJG + "\nbaris lain yang tak dibaca\n"))
    h = await jalan("pengguna-buat", "dari_stdin", "--opd", "DISDIK", "--sandi-stdin")
    assert h.kode == 0 and await sandi_cocok(db, "dari_stdin", SANDI_PJG)


async def test_pengguna_buat_memotong_isian_sepanjang_kolom(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await jalan("pengguna-buat", "panjang", "--opd", "DISDIK", "--sandi", SANDI_PJG,
                "--nama", "n" * 250, "--email", "e" * 300, "--nip", "1" * 40, "--telepon", "9" * 40)
    p = await akun(db, "panjang")
    assert (len(p.nama), len(p.email), len(p.nip), len(p.telepon)) == (200, 254, 25, 25)


@pytest.mark.parametrize("argv,pesan", [
    (["pengguna-buat", "x1", "--sandi", SANDI_PJG], "Operator OPD wajib punya OPD: tambahkan --opd KODE."),
    (["pengguna-buat", "x2", "--opd", "zzz", "--sandi", SANDI_PJG], "OPD dengan kode 'zzz' tidak ditemukan"),
    (["pengguna-buat", "sudah_ada", "--opd", "DISDIK", "--sandi", SANDI_PJG], "Username 'sudah_ada' sudah dipakai."),
    (["pengguna-buat", "   ", "--opd", "DISDIK", "--sandi", SANDI_PJG], "Username wajib diisi (maksimal 150 karakter)."),
    (["pengguna-buat", "u" * 151, "--opd", "DISDIK", "--sandi", SANDI_PJG], "Username wajib diisi (maksimal 150 karakter)."),
    (["pengguna-buat", "x3", "--opd", "DISDIK", "--sandi", "pendek"], "Kata sandi ditolak"),
    (["pengguna-buat", "x4", "--opd", "DISDIK", "--sandi", "1234567890123"], "Kata sandi ditolak"),
])
async def test_pengguna_buat_masukan_yang_keliru_tidak_membuat_akun(
        jalan: Jalan, db: Any, dunia: Dunia, argv: list[str], pesan: str) -> None:
    await buat_pengguna(db, "sudah_ada", opd=dunia.opd["DISDIK"])
    sebelum = await jumlah_pengguna(db)
    h = await jalan(*argv)
    assert h.kode == 1 and pesan in h.galat
    assert await jumlah_pengguna(db) == sebelum and await jejak(db, "buat pengguna (CLI)") == []


# ------------------------------------------------------------------ pengguna: sandi

async def test_pengguna_sandi_mengganti_sandi_lama_tak_berlaku_lagi(
        jalan: Jalan, db: Any, dunia: Dunia, klien: Any) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])
    h = await jalan("pengguna-sandi", "budi", "--sandi", SANDI_BARU)
    assert h.kode == 0 and "Kata sandi 'budi' diganti." in h.keluar
    assert await sandi_cocok(db, "budi", SANDI_BARU) and not await sandi_cocok(db, "budi", "RahasiaKuat2026")
    assert await jejak(db, "ganti kata sandi (CLI)") == [("budi", "")]

    lama = await klien.post("/api/auth/masuk", json={"username": "budi", "password": "RahasiaKuat2026"})
    assert lama.status_code == 401
    await masuk(klien, "budi", SANDI_BARU)


async def test_pengguna_sandi_untuk_akun_tanpa_sandi_lokal_membuatnya_bisa_masuk(
        jalan: Jalan, db: Any, dunia: Dunia, klien: Any) -> None:
    await buat_pengguna(db, "esa_saja", opd=dunia.opd["DINKES"], sandi=None)
    assert not (await akun(db, "esa_saja")).punya_sandi_lokal
    h = await jalan("pengguna-sandi", "esa_saja", "--sandi", SANDI_BARU)
    assert h.kode == 0 and (await akun(db, "esa_saja")).punya_sandi_lokal
    await masuk(klien, "esa_saja", SANDI_BARU)


async def test_pengguna_sandi_dari_stdin(jalan: Jalan, db: Any, dunia: Dunia, monkeypatch: pytest.MonkeyPatch) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(SANDI_BARU + "\r\n"))
    h = await jalan("pengguna-sandi", "budi", "--sandi-stdin")
    assert h.kode == 0 and await sandi_cocok(db, "budi", SANDI_BARU)


@pytest.mark.parametrize("sandi", ["pendek", "1234567890123", "budisantoso99"])
async def test_pengguna_sandi_yang_ditolak_kebijakan_tidak_mengubah_apa_pun(
        jalan: Jalan, db: Any, dunia: Dunia, sandi: str) -> None:
    """"budisantoso99" lolos panjang dan bukan angka, tetapi terlalu mirip dengan akunnya sendiri."""
    await buat_pengguna(db, "budisantoso", opd=dunia.opd["DINKES"], nama="Budi Santoso")
    lama = (await akun(db, "budisantoso")).password_hash
    h = await jalan("pengguna-sandi", "budisantoso", "--sandi", sandi)
    assert h.kode == 1 and "Kata sandi ditolak" in h.galat
    assert (await akun(db, "budisantoso")).password_hash == lama
    assert await jejak(db, "ganti kata sandi (CLI)") == []


async def test_pengguna_sandi_akun_tak_dikenal(jalan: Jalan, dunia: Dunia) -> None:
    h = await jalan("pengguna-sandi", "hantu", "--sandi", SANDI_BARU)
    assert h.kode == 1 and "Pengguna 'hantu' tidak ditemukan." in h.galat


# ------------------------------------------------------------------ pengguna: ubah

async def test_pengguna_ubah_peran_opd_dan_data_diri(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])

    h = await jalan("pengguna-ubah", "budi", "--peran", "verifikator", "--nama", "Budi Baru", "--nip", "1980")
    assert h.kode == 0 and "Pengguna 'budi' diperbarui: peran=verifikator, nama, nip." in h.keluar
    budi = await akun(db, "budi")
    assert (budi.peran, budi.nama, budi.nip) == (k.VERIFIKATOR, "Budi Baru", "1980")
    assert budi.opd_id == dunia.opd["DINKES"].id and not budi.is_staff and not budi.is_superuser
    assert await jejak(db, "ubah pengguna (CLI)") == [("budi", "peran=verifikator, nama, nip")]

    h = await jalan("pengguna-ubah", "budi", "--opd", "disdik", "--email", "")           # "" mengosongkan isian
    assert h.kode == 0 and "opd=disdik, email." in h.keluar
    budi = await akun(db, "budi")
    assert budi.opd_id == dunia.opd["DISDIK"].id and budi.email == ""

    h = await jalan("pengguna-ubah", "budi", "--tanpa-opd")                              # verifikator boleh tanpa OPD
    assert h.kode == 0 and (await akun(db, "budi")).opd_id is None

    h = await jalan("pengguna-ubah", "budi", "--peran", "admin")
    assert h.kode == 0
    budi = await akun(db, "budi")
    assert budi.peran == k.ADMIN and budi.is_staff and budi.is_superuser


async def test_pengguna_ubah_aktif_dan_nonaktif(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])
    h = await jalan("pengguna-ubah", "budi", "--nonaktif")
    assert h.kode == 0 and "diperbarui: nonaktif." in h.keluar and not (await akun(db, "budi")).is_active
    h = await jalan("pengguna-ubah", "budi", "--aktif")
    assert h.kode == 0 and "diperbarui: aktif." in h.keluar and (await akun(db, "budi")).is_active


async def test_pengguna_ubah_operator_wajib_punya_opd_dan_tidak_ada_yang_tersimpan(
        jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "op", opd=dunia.opd["DINKES"])
    await buat_pengguna(db, "vr", peran=k.VERIFIKATOR)

    h = await jalan("pengguna-ubah", "op", "--tanpa-opd", "--nama", "Tak Tersimpan")
    assert h.kode == 1 and "Operator OPD wajib punya OPD (--opd KODE)." in h.galat
    h2 = await jalan("pengguna-ubah", "vr", "--peran", "operator", "--nama", "Tak Tersimpan")
    assert h2.kode == 1 and "Operator OPD wajib punya OPD (--opd KODE)." in h2.galat

    op, vr = await akun(db, "op"), await akun(db, "vr")
    assert op.opd_id == dunia.opd["DINKES"].id and op.nama == "" and vr.peran == k.VERIFIKATOR and vr.nama == ""
    assert await jejak(db, "ubah pengguna (CLI)") == []

    h = await jalan("pengguna-ubah", "vr", "--peran", "operator", "--opd", "dinkes")     # OPD diberikan sekaligus: sah
    assert h.kode == 0
    vr = await akun(db, "vr")
    assert vr.peran == k.OPERATOR and vr.opd_id == dunia.opd["DINKES"].id


async def test_pengguna_ubah_menjaga_administrator_aktif_terakhir(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "root", peran=k.ADMIN, is_staff=True, is_superuser=True)

    h = await jalan("pengguna-ubah", "root", "--peran", "verifikator")
    assert h.kode == 1 and "Tidak boleh menurunkan administrator aktif terakhir." in h.galat
    h = await jalan("pengguna-ubah", "root", "--nonaktif")
    assert h.kode == 1 and "Tidak boleh menonaktifkan administrator aktif terakhir." in h.galat
    root = await akun(db, "root")
    assert root.peran == k.ADMIN and root.is_active and root.is_superuser

    await buat_pengguna(db, "root2", peran=k.ADMIN, is_staff=True, is_superuser=True)
    assert (await jalan("pengguna-ubah", "root", "--nonaktif")).kode == 0              # masih ada admin aktif lain
    assert not (await akun(db, "root")).is_active

    h = await jalan("pengguna-ubah", "root2", "--nonaktif")                            # kini root2 yang terakhir
    assert h.kode == 1 and "Tidak boleh menonaktifkan administrator aktif terakhir." in h.galat
    # administrator yang sudah nonaktif boleh diturunkan: yang dijaga hanya admin aktif terakhir
    h = await jalan("pengguna-ubah", "root", "--peran", "verifikator")
    assert h.kode == 0
    root = await akun(db, "root")
    assert root.peran == k.VERIFIKATOR and not root.is_staff and not root.is_superuser


@pytest.mark.parametrize("argv,pesan", [
    (["pengguna-ubah", "budi"], "Tidak ada yang diubah: beri salah satu opsi (lihat --help)."),
    (["pengguna-ubah", "hantu", "--nama", "x"], "Pengguna 'hantu' tidak ditemukan."),
    (["pengguna-ubah", "budi", "--opd", "zzz"], "OPD dengan kode 'zzz' tidak ditemukan"),
])
async def test_pengguna_ubah_masukan_yang_keliru(jalan: Jalan, db: Any, dunia: Dunia, argv: list[str], pesan: str) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])
    h = await jalan(*argv)
    assert h.kode == 1 and pesan in h.galat
    assert await jejak(db, "ubah pengguna (CLI)") == []


# ------------------------------------------------------------------ pengguna: lepas tautan

async def test_pengguna_lepas_tautan_membebaskan_identitas_untuk_akun_lain(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"], identity_provider=PENYEDIA, external_subject="sub-1")
    h = await jalan("pengguna-lepas-tautan", "budi")
    assert h.kode == 0 and h.galat == ""                                    # punya sandi lokal: tanpa peringatan
    assert f"Tautan {PENYEDIA}/sub-1 dilepas dari 'budi'." in h.keluar
    budi = await akun(db, "budi")
    assert (budi.identity_provider, budi.external_subject) == ("", "") and budi.punya_sandi_lokal
    assert await jejak(db, "lepas tautan Esa Office (CLI)") == [("budi", "")]

    # pasangan (penyedia, subject) itu kini boleh dipakai akun lain: indeks uniknya tak lagi terpegang
    await buat_pengguna(db, "sari", opd=dunia.opd["DISDIK"], identity_provider=PENYEDIA, external_subject="sub-1")
    assert (await akun(db, "sari")).external_subject == "sub-1"


async def test_pengguna_lepas_tautan_akun_tanpa_sandi_lokal_memberi_peringatan(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "esa_saja", opd=dunia.opd["DINKES"], sandi=None,
                        identity_provider=PENYEDIA, external_subject="sub-2")
    h = await jalan("pengguna-lepas-tautan", "esa_saja")
    assert h.kode == 0 and "Peringatan: akun ini tidak punya kata sandi lokal" in h.galat
    assert "dilepas dari 'esa_saja'." in h.keluar and (await akun(db, "esa_saja")).external_subject == ""

    # akun yang sudah nonaktif tak perlu diperingatkan
    await buat_pengguna(db, "esa_mati", opd=dunia.opd["DISDIK"], sandi=None, is_active=False,
                        identity_provider=PENYEDIA, external_subject="sub-3")
    h = await jalan("pengguna-lepas-tautan", "esa_mati")
    assert h.kode == 0 and h.galat == ""


async def test_pengguna_lepas_tautan_akun_yang_tidak_tertaut_atau_tak_dikenal(jalan: Jalan, db: Any, dunia: Dunia) -> None:
    await buat_pengguna(db, "budi", opd=dunia.opd["DINKES"])
    h = await jalan("pengguna-lepas-tautan", "budi")
    assert h.kode == 1 and "Pengguna 'budi' tidak tertaut ke Esa Office." in h.galat
    h = await jalan("pengguna-lepas-tautan", "hantu")
    assert h.kode == 1 and "Pengguna 'hantu' tidak ditemukan." in h.galat
    assert await jejak(db, "lepas tautan Esa Office (CLI)") == []
