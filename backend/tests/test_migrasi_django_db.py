"""Pemuatan data Django ke PostgreSQL sungguhan: ``migrasi-django`` -> ``app/migrasi_django.muat``.

Pembacaan sumber, perubahan bentuk, laporan, dan alur ``muat`` terhadap sesi tiruan diuji tanpa basis data di
``tests/test_migrasi_django.py``. Di sini yang diuji adalah yang hanya bisa dipastikan PostgreSQL asli: baris
masuk persis seperti hasil ``ubah`` (tipe, JSONB, zona waktu), ``id`` dipertahankan dan urutan identity
dilanjutkan, ``--dry-run`` tidak meninggalkan apa pun, tujuan yang tak kosong ditolak, pelanggaran batasan
membatalkan seluruh transaksi, dan akun lama masuk lagi dengan kata sandi lamanya (hash PBKDF2 Django lalu
diganti Argon2).

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app import konstanta as k
from app import migrasi_django as md
from tests.fabrik import masuk
from tests.fabrik_cli import Jalan, akun, jejak
from tests.test_migrasi_django import DB_BAWAAN, HASH_ADMIN, HASH_OPERATOR, bangun_sqlite, data_contoh

Data = dict[str, list[dict[str, Any]]]

AKSI_LOG = "migrasi dari Django (CLI)"
SANDI_ADMIN_LAMA = "sandi-admin-lama"
SANDI_OPERATOR_LAMA = "sandi-operator-lama"


def sumber_dari(tmp_path: Path, ubah: Callable[[Data], None] | None = None) -> Path:
    """Berkas SQLite berskema Django yang berisi ``data_contoh`` (setelah diubah oleh ``ubah``, bila ada)."""
    data = data_contoh()
    if ubah is not None:
        ubah(data)
    return bangun_sqlite(tmp_path / "django.sqlite3", data)


async def baris_tabel(db: Any, nama: str) -> list[dict[str, Any]]:
    """Seluruh baris tabel tujuan, urut ``id``, sebagai kamus kolom -> nilai; dibaca langsung dari basis data."""
    from sqlalchemy import select

    from app.models import Base

    tabel = Base.metadata.tables[nama]
    return [dict(r._mapping) for r in await db.execute(select(tabel).order_by(tabel.c.id))]


async def jumlah_baris(db: Any, nama: str) -> int:
    from sqlalchemy import func, select

    from app.models import Base

    return int((await db.execute(select(func.count()).select_from(Base.metadata.tables[nama]))).scalar_one())


async def semua_kosong(db: Any) -> bool:
    return all([await jumlah_baris(db, nama) == 0 for nama in md.URUTAN])


async def id_berikutnya(db: Any, nama: str) -> tuple[int, int]:
    """(id terbesar yang ada, nilai ``nextval`` berikutnya dari urutan identity tabel itu)."""
    from sqlalchemy import text

    maks = (await db.execute(text(f"SELECT COALESCE(MAX(id), 0) FROM {nama}"))).scalar_one()      # nama dari md.URUTAN
    berikut = (await db.execute(text(f"SELECT nextval(pg_get_serial_sequence('{nama}', 'id'))"))).scalar_one()
    return int(maks), int(berikut)


# ------------------------------------------------------------------ pemuatan

async def test_semua_baris_masuk_persis_seperti_hasil_perubahan(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    harapan = md.ubah(data_contoh())
    assert not harapan.laporan.ada_galat

    h = await jalan("migrasi-django", str(sumber_dari(tmp_path)))
    assert h.kode == 0 and h.galat == ""
    assert "Migrasi selesai. Langkah berikutnya:" in h.keluar
    for nama in md.URUTAN:
        assert f"  {nama}: {len(harapan.tabel[nama])} baris dimasukkan" in h.keluar

    for nama in md.URUTAN:
        ada = await baris_tabel(db, nama)
        if nama == "log_aktivitas":                                  # ditambah satu catatan audit migrasinya sendiri
            ada = [b for b in ada if b["aksi"] != AKSI_LOG]
        assert ada == sorted(harapan.tabel[nama], key=lambda b: b["id"]), nama

    ringkasan = ", ".join(f"{n} {nama}" for nama, n in md.ringkas_jumlah(harapan).items())
    assert await jejak(db, AKSI_LOG) == [("", ringkasan)]


async def test_isi_yang_penting_pindah_dengan_benar(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    await jalan("migrasi-django", str(sumber_dari(tmp_path)))
    admin, dinkes = await akun(db, "admin"), await akun(db, "dinkes")
    assert admin.id == 1 and admin.peran == k.ADMIN and admin.is_staff and admin.is_superuser
    assert admin.password_hash == HASH_ADMIN                         # hash PBKDF2 Django dibawa apa adanya
    assert (dinkes.id, dinkes.nama, dinkes.opd_id, dinkes.nip) == (2, "Budi Santoso", 1, "198001012005011001")
    assert (await akun(db, "pengguna-esa")).password_hash is None    # "" di Django: tanpa kata sandi lokal
    assert (await akun(db, "verifikator")).password_hash is None     # "!..." di Django: tak dapat dipakai
    esa = await akun(db, "pengguna-esa")
    assert (esa.identity_provider, esa.external_subject) == ("esa-office", "sub-4")
    assert not (await akun(db, "nonaktif")).is_active

    opd = {b["kode"]: b for b in await baris_tabel(db, "opd")}
    assert {kode: b["id"] for kode, b in opd.items()} == {"DINKES": 1, "DISDIK": 2, "BAPPEDA": 7}   # id dipertahankan
    assert opd["DINKES"]["esa_id"] == "opd-001" and opd["BAPPEDA"]["aktif"] is False
    periode = {b["tahun"]: b for b in await baris_tabel(db, "periode")}
    assert (periode[2025]["aktif"], periode[2026]["aktif"]) == (False, True)
    assert (periode[2025]["pembagi_minimal"], periode[2025]["min_urusan_yandas"]) == (10, 3)    # parameter IID menurut tahun
    assert (periode[2026]["pembagi_minimal"], periode[2026]["min_urusan_yandas"]) == (12, 5)
    assert (dinkes.is_admin_opd, esa.is_admin_opd, admin.is_admin_opd) == (True, False, False)    # operator bersandi lokal
    spd = (await baris_tabel(db, "nilai_spd"))[0]                    # SPD pemda: isian kabupaten, tanpa Perangkat Daerah
    assert spd["opd_id"] is None and spd["pilihan"] == 3 and spd["verifikasi"] == k.MENUNGGU
    indikator = {(b["aspek"], b["nomor"], b["sub"]): b for b in await baris_tabel(db, "indikator")}
    assert set(indikator) == {("spd", 1, ""), ("sid", 1, ""), ("sid", 18, "a")}                 # SID 16-35 -> 1-20
    sid = {b["id"]: b for b in await baris_tabel(db, "nilai_sid")}
    assert sid[1]["verifikasi"] == k.DITERIMA and sid[1]["verifikasi_bukti_berkas"] == [1]    # JSONB: daftar id berkas
    berkas = (await baris_tabel(db, "berkas_sid"))[0]
    assert berkas["berkas"] == "bukti/2026/DINKES/1/tok2-perbup.pdf"                         # kunci berkas tak berubah


@pytest.mark.parametrize("kosong", [(), ("inovasi_berkasspd", "inovasi_nilaispd", "inovasi_logaktivitas")])
async def test_urutan_id_dilanjutkan_dari_id_terbesar(
        jalan: Jalan, db: Any, tmp_path: Path, kosong: tuple[str, ...]) -> None:
    """Id diisi eksplisit, sedangkan identity BY DEFAULT tidak maju sendiri: tanpa ``setval`` baris berikutnya
    yang dibuat aplikasi akan bertabrakan dengan baris yang dimigrasi. Tabel kosong mulai dari 1."""
    def kosongkan(data: Data) -> None:
        for tabel in kosong:
            data[tabel] = []

    h = await jalan("migrasi-django", str(sumber_dari(tmp_path, kosongkan)))
    assert h.kode == 0
    sesudah = {nama: await id_berikutnya(db, nama) for nama in md.URUTAN}
    for nama, (maks, berikut) in sesudah.items():
        assert berikut == maks + 1, nama
    if kosong:
        assert sesudah["nilai_spd"] == (0, 1) and sesudah["berkas_spd"] == (0, 1)       # tabel kosong mulai dari 1
        assert sesudah["log_aktivitas"] == (1, 2)                                        # hanya catatan audit migrasi
    else:
        assert sesudah["opd"] == (7, 8) and sesudah["pengguna"] == (5, 6)                # id sumber tidak berurutan
        assert sesudah["log_aktivitas"] == (4, 5)                                        # 3 log sumber + catatan audit
    await db.rollback()


async def test_lebih_dari_satu_batch_masuk_seluruhnya(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    def banyak(data: Data) -> None:
        data["inovasi_logaktivitas"] += [
            dict(id=100 + i, aksi="uji", objek=f"inovasi#{i}", ringkasan="", waktu="2026-06-02 00:00:00",
                 pengguna_id=None) for i in range(1200)]

    assert 1200 > md.UKURAN_BATCH
    h = await jalan("migrasi-django", str(sumber_dari(tmp_path, banyak)))
    assert h.kode == 0 and "  log_aktivitas: 1203 baris dimasukkan" in h.keluar
    ids = [b["id"] for b in await baris_tabel(db, "log_aktivitas")]
    assert len(ids) == 1204 and ids[:4] == [1, 2, 3, 100] and ids[-2:] == [1299, 1300]    # 1300: catatan audit migrasi
    assert await id_berikutnya(db, "log_aktivitas") == (1300, 1301)
    await db.rollback()


# ------------------------------------------------------------------ simulasi, penolakan, dan pembatalan

async def test_dry_run_memuat_lalu_membatalkan_semuanya(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    sumber = sumber_dari(tmp_path)
    h = await jalan("migrasi-django", str(sumber), "--dry-run")
    assert h.kode == 0 and "Simulasi berhasil" in h.keluar and "Migrasi selesai" not in h.keluar
    assert "  inovasi: 2 baris dimasukkan" in h.keluar                  # seluruh pemuatan dijalankan, lalu dibatalkan
    assert await semua_kosong(db) and await jejak(db, AKSI_LOG) == []
    assert await id_berikutnya(db, "opd") == (0, 1)                      # urutan id tak tersentuh
    await db.rollback()

    h = await jalan("migrasi-django", str(sumber))                       # simulasi tidak menghalangi yang sungguhan
    assert h.kode == 0 and await jumlah_baris(db, "opd") == 3


async def test_tujuan_yang_sudah_berisi_ditolak_tanpa_mengubah_apa_pun(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    from app.models import OPD

    db.add(OPD(kode="LAMA", nama="Sudah Ada"))
    await db.commit()
    h = await jalan("migrasi-django", str(sumber_dari(tmp_path)))
    assert h.kode == 1 and "Basis data tujuan harus kosong, tetapi sudah berisi: opd (1 baris)" in h.galat
    assert await jumlah_baris(db, "opd") == 1 and await jumlah_baris(db, "pengguna") == 0
    assert await jejak(db, AKSI_LOG) == []


async def test_migrasi_diulang_ditolak_karena_tujuan_sudah_berisi(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    sumber = sumber_dari(tmp_path)
    assert (await jalan("migrasi-django", str(sumber))).kode == 0
    h = await jalan("migrasi-django", str(sumber))
    assert h.kode == 1 and "Basis data tujuan harus kosong" in h.galat and "opd (3 baris)" in h.galat
    assert await jumlah_baris(db, "pengguna") == 5 and len(await jejak(db, AKSI_LOG)) == 1


async def test_pelanggaran_batasan_membatalkan_seluruh_transaksi(db: Any) -> None:
    """Data yang lolos ``ubah`` tetapi ditolak PostgreSQL (kunci asing yang tak ada) tidak boleh meninggalkan
    tabel yang sudah terisi: pemuatan satu transaksi."""
    hasil = md.ubah(data_contoh())
    hasil.tabel["nilai_sid"][1]["indikator_id"] = 999
    keluar: list[str] = []

    with pytest.raises(md.GalatMigrasi, match="Basis data tujuan menolak data") as galat:
        await md.muat(db, hasil, dry_run=False, cetak=keluar.append)
    assert "foreign key" in str(galat.value)
    assert "  opd: 3 baris dimasukkan" in keluar and "  nilai_sid: 2 baris dimasukkan" not in keluar
    assert await semua_kosong(db)
    assert await id_berikutnya(db, "opd") == (0, 1)
    await db.rollback()


async def test_teks_terlalu_panjang_memblokir_kecuali_dengan_potong(jalan: Jalan, db: Any, tmp_path: Path) -> None:
    lebar = next(kol.lebar for spek in md.SPESIFIKASI if spek.tujuan == "inovasi"
                 for kol in spek.kolom if kol.nama == "urusan")

    def terlalu_panjang(data: Data) -> None:
        data["inovasi_inovasi"][0]["urusan"] = "u" * (lebar + 20)

    sumber = sumber_dari(tmp_path, terlalu_panjang)
    h = await jalan("migrasi-django", str(sumber))
    assert h.kode == 1 and "tidak ada yang dimuat" in h.galat and "--potong" in h.keluar
    assert await semua_kosong(db)

    h = await jalan("migrasi-django", str(sumber), "--potong")
    assert h.kode == 0 and "PERINGATAN" in h.keluar
    inovasi = {b["id"]: b for b in await baris_tabel(db, "inovasi")}
    assert inovasi[1]["urusan"] == "u" * lebar


# ------------------------------------------------------------------ akun lama sesudah migrasi

async def test_akun_lama_masuk_dengan_kata_sandi_lamanya_lalu_hash_diganti_argon2(
        jalan: Jalan, db: Any, tmp_path: Path, klien: Any) -> None:
    await jalan("migrasi-django", str(sumber_dari(tmp_path)))
    assert (await akun(db, "dinkes")).password_hash == HASH_OPERATOR

    salah = await klien.post("/api/auth/masuk", json={"username": "dinkes", "password": "sandi-yang-keliru"})
    assert salah.status_code == 401
    assert (await akun(db, "dinkes")).password_hash == HASH_OPERATOR           # gagal masuk tidak mengubah hash

    api = await masuk(klien, "dinkes", SANDI_OPERATOR_LAMA)
    profil = (await api.get("/api/auth/saya")).json()
    assert profil["peran"] == k.OPERATOR and profil["opd"]["kode"] == "DINKES" and profil["nama"] == "Budi Santoso"
    baru = (await akun(db, "dinkes")).password_hash
    assert baru.startswith("$argon2") and baru != HASH_OPERATOR                # PBKDF2 -> Argon2 pada login pertama
    await masuk(klien, "dinkes", SANDI_OPERATOR_LAMA)                          # dan hash baru itu tetap berlaku

    admin = await masuk(klien, "admin", SANDI_ADMIN_LAMA)
    assert (await admin.get("/api/auth/saya")).json()["peran"] == k.ADMIN
    assert (await akun(db, "admin")).password_hash.startswith("$argon2")


@pytest.mark.parametrize("username,sandi", [
    ("pengguna-esa", "sandi-apa-saja-123"),          # tanpa kata sandi lokal: hanya lewat Esa Office
    ("verifikator", "AbCdEfGhIjKl"),                 # hash Django "!..." (tak dapat dipakai) tak pernah cocok
    ("nonaktif", SANDI_OPERATOR_LAMA),               # kata sandinya benar, akunnya nonaktif
    ("dinkes", SANDI_OPERATOR_LAMA + "x"),           # salah sedikit
])
async def test_akun_yang_tak_semestinya_bisa_masuk_ditolak(
        jalan: Jalan, tmp_path: Path, klien: Any, username: str, sandi: str) -> None:
    await jalan("migrasi-django", str(sumber_dari(tmp_path)))
    r = await klien.post("/api/auth/masuk", json={"username": username, "password": sandi})
    assert r.status_code == 401


# ------------------------------------------------------------------ data bawaan repo (hanya agregat)

@pytest.mark.skipif(not DB_BAWAAN.exists(), reason="backend/db.sqlite3 tidak ada")
async def test_db_sqlite_bawaan_repo_dimuat_seluruhnya(jalan: Jalan, db: Any) -> None:
    """Basis data pengembangan Django yang ikut repo -- sumber yang akan dipindahkan pemilik repo -- masuk utuh
    ke PostgreSQL (simulasi dulu, lalu sungguhan) TANPA ``--potong``, tanpa sumbernya berubah dan tanpa hash di
    keluaran. Hanya jumlah dan panjang teks yang diperiksa, bukan isinya.

    Tanpa ``--potong`` berarti tak ada teks asli yang terpotong. Itu yang dahulu gagal: ``inovasi.urusan``
    berisi daftar urusan dipisah koma yang lebih panjang dari 100 karakter (SQLite tak menegakkan ``varchar``,
    PostgreSQL menolaknya), sehingga kolomnya dilebarkan menjadi 255."""
    sebelum = hashlib.sha256(DB_BAWAAN.read_bytes()).hexdigest()
    mentah = await md.baca_sumber(str(DB_BAWAAN))
    assert not md.ubah(mentah).laporan.ada_galat       # tanpa potong: teks yang kepanjangan akan jadi galat

    simulasi = await jalan("migrasi-django", str(DB_BAWAAN), "--dry-run")
    assert simulasi.kode == 0, simulasi.galat
    assert "Simulasi berhasil" in simulasi.keluar and await semua_kosong(db)

    h = await jalan("migrasi-django", str(DB_BAWAAN))
    assert h.kode == 0, h.galat
    assert "dipotong" not in h.keluar
    for spek in md.SPESIFIKASI:
        tambahan = 1 if spek.tujuan == "log_aktivitas" else 0                # catatan audit migrasi
        assert await jumlah_baris(db, spek.tujuan) == len(mentah[spek.sumber]) + tambahan, spek.tujuan
    for nama in md.URUTAN:
        maks, berikut = await id_berikutnya(db, nama)
        assert berikut == maks + 1, nama
    terpanjang_sumber = max(len(str(b.get("urusan") or "")) for b in mentah["inovasi_inovasi"])
    terpanjang_tujuan = max(len(b["urusan"]) for b in await baris_tabel(db, "inovasi"))
    assert terpanjang_tujuan == terpanjang_sumber       # urusan terpanjang masuk utuh, tak terpotong
    await db.rollback()

    keluaran = simulasi.keluar + simulasi.galat + h.keluar + h.galat
    assert "pbkdf2_sha256$" not in keluaran and "$argon2" not in keluaran
    assert hashlib.sha256(DB_BAWAAN.read_bytes()).hexdigest() == sebelum
