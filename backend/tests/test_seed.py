"""Data awal (``app/seed.py``): OPD, akun operator, administrator, periode, dan katalog indikator.

Semuanya idempoten dan tidak menimpa isian yang sudah diubah pengguna, kecuali katalog indikator yang
memang disegarkan dari ``app/iga.py`` (kolom ``panduan`` dibiarkan). Fungsi-fungsinya hanya ``flush``;
pemanggil yang ``commit``, jadi uji ini memanggil ``db.commit()`` sendiri. Perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app import iga
from app import konstanta as k
from app.data_awal import DAFTAR_OPD, baris_katalog
from tests.fabrik import ambil, hitung, masuk, tahun_aktif

SANDI_OP = "SandiPanjang123"


# ------------------------------------------------------------------ OPD

async def test_isi_opd_membuat_semua_dan_idempoten(db: Any) -> None:
    from app.models import OPD
    from app.seed import isi_opd

    daftar, baru = await isi_opd(db)
    await db.commit()
    assert baru == len(DAFTAR_OPD) == len(daftar) == await hitung(db, OPD)
    assert [(o.kode, o.nama) for o in daftar] == DAFTAR_OPD                  # urutan daftar dipertahankan
    assert all(o.singkatan == o.kode and o.esa_id == "" and o.aktif for o in daftar)

    # dijalankan ulang: tidak ada yang baru, dan isian yang sudah diubah tidak ditimpa
    disdik = await ambil(db, OPD, OPD.kode == "DISDIK")
    disdik.nama, disdik.singkatan, disdik.esa_id, disdik.aktif = "Dinas Pendidikan (diubah)", "DDK", "pd-disdik", False
    await db.commit()
    daftar2, baru2 = await isi_opd(db)
    await db.commit()
    assert baru2 == 0 and len(daftar2) == len(DAFTAR_OPD) and await hitung(db, OPD) == len(DAFTAR_OPD)
    disdik = await ambil(db, OPD, OPD.kode == "DISDIK")
    assert (disdik.nama, disdik.singkatan, disdik.esa_id, disdik.aktif) == (
        "Dinas Pendidikan (diubah)", "DDK", "pd-disdik", False)


async def test_isi_opd_hanya_menambah_yang_kurang(db: Any) -> None:
    from app.models import OPD
    from app.seed import isi_opd

    db.add(OPD(kode="DINKES", nama="Dinas Kesehatan (dibuat tangan)"))
    await db.commit()
    daftar, baru = await isi_opd(db)
    await db.commit()
    assert baru == len(DAFTAR_OPD) - 1 and await hitung(db, OPD) == len(DAFTAR_OPD)
    assert next(o for o in daftar if o.kode == "DINKES").nama == "Dinas Kesehatan (dibuat tangan)"


# ------------------------------------------------------------------ akun operator dan administrator

async def test_isi_operator_satu_akun_per_opd_dengan_hash_terpisah(db: Any) -> None:
    from sqlalchemy import select

    from app.models import Pengguna
    from app.security import periksa_sandi
    from app.seed import isi_opd, isi_operator

    daftar, _ = await isi_opd(db)
    contoh = daftar[:3]                                     # tiga cukup: tiap akun di-hash sendiri (Argon2 lambat)
    assert await isi_operator(db, contoh, SANDI_OP) == 3
    await db.commit()

    baris = list((await db.execute(select(Pengguna).order_by(Pengguna.id))).scalars())
    assert [p.username for p in baris] == [o.kode.lower() for o in contoh]
    for p, opd in zip(baris, contoh):
        assert p.peran == k.OPERATOR and p.opd_id == opd.id and p.is_active
        assert p.is_admin_opd is True                       # akun resmi OPD: boleh mengisi Satuan Perangkat Daerah
        assert not p.is_staff and not p.is_superuser
        assert p.nama == f"Operator {opd.nama}"[:200]
        assert p.password_hash is not None and p.password_hash.startswith("$argon2")
        assert (await periksa_sandi(SANDI_OP, p.password_hash))[0] is True
    assert len({p.password_hash for p in baris}) == 3       # garam berbeda: bukan satu hash yang dibagi

    # dijalankan ulang: tak ada yang baru, dan akun yang sudah diubah tidak ditimpa
    baris[0].password_hash, baris[0].nama = "diubah-admin", "Nama Diubah"
    await db.commit()
    assert await isi_operator(db, contoh, SANDI_OP) == 0
    await db.commit()
    pertama = await ambil(db, Pengguna, Pengguna.username == contoh[0].kode.lower())
    assert pertama.password_hash == "diubah-admin" and pertama.nama == "Nama Diubah"
    assert await hitung(db, Pengguna) == 3


async def test_isi_operator_tanpa_sandi_membuat_akun_khusus_esa_office(db: Any) -> None:
    from app.models import Pengguna
    from app.seed import isi_opd, isi_operator

    daftar, _ = await isi_opd(db)
    assert await isi_operator(db, daftar[:2], None) == 2
    await db.commit()
    akun = [await ambil(db, Pengguna, Pengguna.username == o.kode.lower()) for o in daftar[:2]]
    assert all(p.password_hash is None and not p.punya_sandi_lokal for p in akun)
    assert all(p.is_admin_opd for p in akun)                # resmi OPD, walau masuknya lewat Esa Office


async def test_buat_admin_dengan_sandi_acak_yang_bisa_dipakai(db: Any, klien: Any) -> None:
    from app.models import Pengguna
    from app.seed import buat_admin

    sandi = await buat_admin(db, "admin")
    await db.commit()
    assert sandi is not None and len(sandi) >= 16
    admin = await ambil(db, Pengguna, Pengguna.username == "admin")
    assert admin.peran == k.ADMIN and admin.is_staff and admin.is_superuser and admin.is_active
    assert admin.opd_id is None and admin.nama == "Administrator" and admin.is_admin_opd is False
    assert admin.password_hash is not None and admin.password_hash.startswith("$argon2")
    assert sandi not in admin.password_hash
    hash_awal = admin.password_hash

    api = await masuk(klien, "admin", sandi)                # kata sandi yang dikembalikan benar-benar berlaku
    assert (await api.get("/api/auth/saya")).json()["bisa_verifikasi"] is True

    assert await buat_admin(db, "admin") is None            # sudah ada: tidak diubah
    await db.commit()
    assert (await ambil(db, Pengguna, Pengguna.username == "admin")).password_hash == hash_awal
    kedua = await buat_admin(db, "admin2")
    assert kedua is not None and kedua != sandi             # acak untuk tiap akun


# ------------------------------------------------------------------ periode

async def test_siapkan_periode_membuat_dan_mengaktifkan(db: Any) -> None:
    from app.seed import aktifkan_periode, siapkan_periode

    p27, baru = await siapkan_periode(
        db, 2027, window_buka=date(2027, 1, 1), window_tutup=date(2027, 12, 31), catatan="uji")
    await db.commit()
    assert baru and p27.aktif
    assert (p27.window_buka, p27.window_tutup, p27.catatan) == (date(2027, 1, 1), date(2027, 12, 31), "uji")
    assert (p27.pembagi_minimal, p27.min_urusan_yandas) == (14, 6)      # parameter IID tahun itu disimpan

    p28, baru = await siapkan_periode(db, 2028, aktifkan=False)
    await db.commit()
    assert baru and not p28.aktif and p28.catatan == ""
    assert (p28.pembagi_minimal, p28.min_urusan_yandas) == (16, 6)
    assert await tahun_aktif(db) == [2027]                  # membuat tanpa mengaktifkan tidak mengubah yang aktif

    await aktifkan_periode(db, p28)                         # mengaktifkan satu menonaktifkan yang lain
    await db.commit()
    assert await tahun_aktif(db) == [2028]

    # menyiapkan ulang periode yang sudah ada: isiannya tidak diubah, hanya status aktifnya
    ulang, baru = await siapkan_periode(db, 2027, aktifkan=True, catatan="lain")
    await db.commit()
    assert not baru and ulang.id == p27.id and ulang.catatan == "uji"
    assert await tahun_aktif(db) == [2027]


@pytest.mark.parametrize("tahun, pembagi, urusan", [
    (2024, 10, 3), (2025, 10, 3), (2026, 12, 5), (2027, 14, 6), (2028, 16, 6), (2029, 18, 6), (2031, 18, 6)])
async def test_siapkan_periode_menyimpan_parameter_iid_menurut_tahun(
        db: Any, tahun: int, pembagi: int, urusan: int) -> None:
    """Pembagi minimal dan minimal urusan wajib mengikuti tabel prognosis juknis IID (tahun di luar tabel
    memakai tahun terdekat); nilai itu yang dipakai dashboard IID."""
    from app.seed import siapkan_periode

    periode, _ = await siapkan_periode(db, tahun)
    await db.commit()
    assert (periode.pembagi_minimal, periode.min_urusan_yandas) == (pembagi, urusan)


async def test_siapkan_periode_boleh_menimpa_parameter_iid(db: Any) -> None:
    from app.seed import siapkan_periode

    periode, _ = await siapkan_periode(db, 2027, pembagi_minimal=20, min_urusan_yandas=4)
    await db.commit()
    assert (periode.pembagi_minimal, periode.min_urusan_yandas) == (20, 4)


async def test_hanya_satu_periode_aktif_dan_satu_baris_per_tahun_dijaga_basis_data(db: Any) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.models import Periode

    db.add(Periode(tahun=2027, aktif=True))
    await db.commit()
    for tahun, aktif in ((2028, True), (2027, False)):      # periode aktif kedua; tahun kembar
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(Periode(tahun=tahun, aktif=aktif))
                await db.flush()
    db.add(Periode(tahun=2029, aktif=False))                # sesi tetap bisa dipakai sesudah penolakan
    await db.commit()
    assert await hitung(db, Periode) == 2


# ------------------------------------------------------------------ katalog indikator

async def test_muat_indikator_memuat_katalog_lengkap(db: Any) -> None:
    from sqlalchemy import select

    from app.models import Indikator
    from app.seed import muat_indikator, siapkan_periode

    periode, _ = await siapkan_periode(db, 2027)
    assert await muat_indikator(db, periode) == len(baris_katalog(periode.id)) == 46
    await db.commit()
    katalog = list((await db.execute(select(Indikator).where(Indikator.periode_id == periode.id))).scalars())
    urut = lambda aspek: sorted((i for i in katalog if i.aspek == aspek), key=lambda i: (i.nomor, i.sub))  # noqa: E731
    pemda, per_pd, sid = urut(k.SPD), urut(k.SPD_PD), urut(k.SID)
    assert (len(pemda), len(per_pd), len(sid)) == (20, 6, 20)
    assert sorted({i.nomor for i in pemda}) == list(range(1, 16))
    assert ([i.nomor for i in per_pd], [i.nomor for i in sid]) == ([1, 2, 3, 4, 5, 6], list(range(1, 21)))
    assert all(i.aktif for i in katalog)
    assert sum(i.bobot * i.pilihan_maks for i in pemda) == Decimal(63) == iga.MAKS_SPD
    assert sum(i.bobot * i.pilihan_maks for i in per_pd) == Decimal(24) == iga.MAKS_NILAI_SPD_PD
    assert sum(i.bobot * i.pilihan_maks for i in sid) == Decimal(111) == iga.MAKS_SID_INDIKATOR
    assert {i.nomor for i in sid if i.wajib} == {1, 2, 17, 18, 20}                  # indikator mandatori SIPD
    assert not any(i.wajib for i in per_pd)                                         # Satuan Perangkat Daerah: tanpa mandatori
    assert all(i.parameter_0 and i.parameter_4 for i in per_pd)                     # uraian skor 0-4 hanya di per PD
    assert all(i.parameter_0 == "" and i.parameter_4 == "" for i in pemda + sid)
    assert all(i.panduan.strip() for i in per_pd + sid)                             # data/bukti dukung dari juknis
    # nomor yang sama hidup berdampingan di tiga aspek (kunci unik memuat aspek)
    assert sorted(i.aspek for i in katalog if i.nomor == 1 and i.sub == "") == sorted([k.SPD, k.SPD_PD, k.SID])


async def test_muat_indikator_menyegarkan_katalog_tetapi_membiarkan_panduan(db: Any) -> None:
    from app.models import Indikator
    from app.seed import muat_indikator, siapkan_periode

    periode, _ = await siapkan_periode(db, 2027)
    await muat_indikator(db, periode)
    await db.commit()
    katalog = baris_katalog(periode.id)
    sid_asli = katalog[-1]                                          # SIPD nomor 20
    spd_asli = next(b for b in katalog if b["aspek"] == k.SPD_PD and b["nomor"] == 1)   # Satuan Perangkat Daerah 1
    kunci_sid = (Indikator.periode_id == periode.id, Indikator.aspek == k.SID, Indikator.nomor == sid_asli["nomor"])
    kunci_spd = (Indikator.periode_id == periode.id, Indikator.aspek == k.SPD_PD, Indikator.nomor == spd_asli["nomor"])
    satu = await ambil(db, Indikator, *kunci_sid)
    satu.nama, satu.bobot, satu.parameter_1, satu.aktif = "Nama diubah", Decimal("9.99"), "p1 diubah", False
    satu.wajib, satu.panduan = not sid_asli["wajib"], "Panduan dari admin"
    dua = await ambil(db, Indikator, *kunci_spd)
    dua.parameter_0, dua.parameter_4, dua.panduan = "skor 0 diubah", "skor 4 diubah", ""
    await db.commit()

    assert await muat_indikator(db, periode) == 46
    await db.commit()
    satu = await ambil(db, Indikator, *kunci_sid)
    assert (satu.nama, satu.bobot, satu.parameter_1, satu.aktif, satu.wajib) == (
        sid_asli["nama"], sid_asli["bobot"], sid_asli["parameter_1"], True, sid_asli["wajib"])   # kembali ke kode
    assert satu.panduan == "Panduan dari admin"                                        # isian admin dibiarkan
    dua = await ambil(db, Indikator, *kunci_spd)
    assert (dua.parameter_0, dua.parameter_4) == (spd_asli["parameter_0"], spd_asli["parameter_4"])
    assert dua.panduan == spd_asli["panduan"]                                          # panduan kosong diisi katalog
    assert await hitung(db, Indikator) == 46                                           # tidak ada baris ganda


async def test_muat_indikator_tidak_menyentuh_indikator_di_luar_katalog(db: Any) -> None:
    """Indikator yang tidak ada di katalog (nomor 101 ke atas, nonaktif -- seperti arsip migrasi lama atau
    tambahan tangan) tidak dihidupkan, diubah, maupun ditabrak ketika katalog dimuat ulang."""
    from app.models import Indikator
    from app.seed import muat_indikator, siapkan_periode

    periode, _ = await siapkan_periode(db, 2027)
    db.add(Indikator(
        periode_id=periode.id, aspek=k.SPD, nomor=101, sub="", variabel="Warisan", nama="SPD lama", bobot=Decimal(3),
        parameter_1="a", parameter_2="b", parameter_3="c", aktif=False))
    await db.commit()
    assert await muat_indikator(db, periode) == 46
    await db.commit()
    lama = await ambil(db, Indikator, Indikator.nomor == 101)
    assert (lama.aktif, lama.nama, lama.bobot, lama.parameter_1) == (False, "SPD lama", Decimal(3), "a")
    assert await hitung(db, Indikator) == 47 and await hitung(db, Indikator, Indikator.aktif.is_(True)) == 46


async def test_katalog_tiap_periode_terpisah(db: Any) -> None:
    from app.models import Indikator
    from app.seed import muat_indikator, siapkan_periode

    p27, _ = await siapkan_periode(db, 2027)
    p28, _ = await siapkan_periode(db, 2028, aktifkan=False)
    await muat_indikator(db, p27)
    await muat_indikator(db, p28)
    await db.commit()
    assert await hitung(db, Indikator) == 92
    for periode in (p27, p28):
        assert await hitung(db, Indikator, Indikator.periode_id == periode.id) == 46


# ------------------------------------------------------------------ gabungan

async def test_jalankan_seed_lengkap_dan_idempoten(db: Any) -> None:
    from app.models import OPD, Indikator, Pengguna, Periode
    from app.seed import jalankan_seed

    hasil = await jalankan_seed(db, tahun=2027, sandi_operator=None)        # tanpa sandi: tak perlu menunggu Argon2
    await db.commit()
    n = len(DAFTAR_OPD)
    assert (hasil.opd_baru, hasil.operator_baru, hasil.periode_baru, hasil.indikator) == (n, n, True, 46)
    assert hasil.periode.tahun == 2027 and hasil.periode.aktif and hasil.sandi_admin
    assert await hitung(db, OPD) == n and await hitung(db, Pengguna) == n + 1       # operator tiap OPD + admin
    assert await hitung(db, Indikator) == 46 and await hitung(db, Periode) == 1
    assert await hitung(db, Pengguna, Pengguna.peran == k.OPERATOR, Pengguna.password_hash.is_(None)) == n
    assert await hitung(db, Pengguna, Pengguna.is_admin_opd.is_(True)) == n         # semua akun resmi OPD
    assert hasil.periode.pembagi_minimal == 14 and hasil.periode.min_urusan_yandas == 6

    ulang = await jalankan_seed(db, tahun=2027, sandi_operator=None)
    await db.commit()
    assert (ulang.opd_baru, ulang.operator_baru, ulang.periode_baru, ulang.indikator, ulang.sandi_admin) == (
        0, 0, False, 46, None)
    assert await hitung(db, OPD) == n and await hitung(db, Pengguna) == n + 1
    assert await hitung(db, Indikator) == 46 and await hitung(db, Periode) == 1


async def test_jalankan_seed_tahun_berikutnya_memindahkan_periode_aktif(db: Any) -> None:
    from app.models import Indikator
    from app.seed import jalankan_seed

    await jalankan_seed(db, tahun=2027, buat_operator=False)
    await db.commit()
    hasil = await jalankan_seed(db, tahun=2028, buat_operator=False)
    await db.commit()
    assert hasil.periode_baru and hasil.operator_baru == 0 and hasil.opd_baru == 0 and hasil.sandi_admin is None
    assert await tahun_aktif(db) == [2028]
    assert await hitung(db, Indikator) == 92                # katalog tiap tahun berdiri sendiri
