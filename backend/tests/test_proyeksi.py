"""Dua indeks lewat API dan ringkasan dashboard (juknis IID Kemendagri dan juknis IIPD Rote Ndao 2026).

IID Kabupaten (dashboard admin/verifikator, ``mode`` "iid") -- seluruh daerah:

    IID = (skor SPD pemda + rata-rata skor SID + skor Jumlah Inovasi) / 250 x 100

dengan rata-rata skor SID = jumlah skor inovasi Penerapan / MAKS(pembagi minimal tahun itu, n) dan skor Jumlah
Inovasi (0,38 per inovasi, paling banyak 76) hanya bila inovasi mencakup urusan wajib pelayanan dasar yang
cukup. Hanya inovasi yang memenuhi syarat umur (jendela penerapan) yang dihitung.

IIPD (dashboard operator, ``mode`` "iipd") -- SATU Perangkat Daerah:

    IIPD = (Skor SPD x 25,2%) + (Skor SIPD x 74,8%)         skala 0-100

dengan Skor SPD = jumlah nilai 6 indikator / 24 x 100 dan Skor SIPD = (jumlah skor inovasi Penerapan / MAKS(2, n)
+ 7,6 per inovasi, paling banyak 10 inovasi) / 187 x 100. Tanpa syarat umur dan tanpa syarat urusan wajib.

Keduanya punya dua versi: klaim (menurut isian) dan terverifikasi (hanya inovasi berstatus terverifikasi dan
baris yang diterima). Angka yang diharapkan dihitung ulang dengan fungsi murni ``app.iga`` (sudah diuji tangan
di ``test_skor``) dan beberapa nilai ditulis langsung; yang diuji di sini adalah kabel antara basis data,
router, dan fungsi itu. Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua
uji di sini dilewati.
"""
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app import iga
from app import konstanta as k
from tests.fabrik import (
    Api, Dunia, Pihak, buat_inovasi, buat_inovasi_terverifikasi, buat_pengguna, buat_spd_pd_terverifikasi,
    buat_spd_pemda, hitung, inovasi_lengkap, isi_spd_pd, isi_spd_pemda, masuk, proyeksi, proyeksi_iid,
    siapkan_dunia, siapkan_pihak, spd_pd, verifikasi_semua_sid, verifikasi_semua_spd_pd)

NOL = Decimal(0)
PENUH = Decimal(111)
KIRI, KANAN, BAPPERIDA = "DINKES", "DISTANPANGAN", "BAPPERIDA"
STATISTIK = "/api/statistik/ringkasan"
REKAP = "/api/statistik/opd"


def harapan_iid(skor_sid: list[Decimal], yandas: int, *, skor_spd: Decimal = NOL, pembagi_minimal: int = 14,
                min_urusan: int = 6) -> dict[str, Any]:
    """Hasil fungsi murni IID (periode uji 2027: pembagi minimal 14, minimal 6 urusan wajib)."""
    return iga.hitung_indeks(skor_spd, skor_sid, yandas, pembagi_minimal=pembagi_minimal, min_urusan=min_urusan)


def cocok_iid(p: dict[str, Any], h: dict[str, Any]) -> None:
    """Balasan API ``p`` sama dengan hasil fungsi murni ``h`` (angka dibulatkan dua desimal di API)."""
    for kolom in ("jumlah_inovasi", "pembagi", "pembagi_minimal", "kursi_kosong", "yandas_terpenuhi",
                  "yandas_minimal", "yandas_kurang", "kategori"):
        assert p[kolom] == h[kolom], (kolom, p[kolom], h[kolom])
    for kolom in ("skor_spd", "rata_kematangan", "skor_jumlah_inovasi", "skor_sid", "skor_total", "indeks"):
        assert p[kolom] == pytest.approx(float(h[kolom]), abs=1e-9), (kolom, p[kolom], h[kolom])
    assert p["skor_spd_maks"] == 63 and p["skor_jumlah_inovasi_maks"] == 76 and p["skor_total_maks"] == 250


def harapan_iipd(nilai_spd: int, skor_inovasi: list[Decimal]) -> dict[str, Any]:
    """Hasil fungsi murni IIPD untuk jumlah nilai SPD dan skor 20 indikator tiap inovasi Penerapan."""
    return iga.hitung_iipd(Decimal(nilai_spd), skor_inovasi)


def cocok_iipd(p: dict[str, Any], h: dict[str, Any]) -> None:
    """Balasan API ``p`` sama dengan hasil fungsi murni ``h`` (keduanya sudah dibulatkan dua desimal)."""
    for kolom in ("jumlah_inovasi", "jumlah_inovasi_dihitung", "sisa_batas_inovasi", "pembagi", "pembagi_minimal",
                  "kursi_kosong", "kategori"):
        assert p[kolom] == h[kolom], (kolom, p[kolom], h[kolom])
    for kolom in ("nilai_spd", "skor_spd", "rata_skor_sipd", "skor_jumlah_inovasi", "skor_sipd_mentah",
                  "skor_sipd", "kontribusi_spd", "kontribusi_sipd", "indeks", "bobot_spd", "bobot_sipd"):
        assert p[kolom] == pytest.approx(float(h[kolom]), abs=1e-9), (kolom, p[kolom], h[kolom])
    assert p["nilai_spd_maks"] == 24 and p["skor_jumlah_inovasi_maks"] == 76 and p["skor_sipd_maks"] == 187


async def inovasi_massal(db: Any, dunia: Dunia, urusan: list[str], *, kode_opd: str = KIRI,
                         awalan: str = "Inovasi") -> None:
    """Satu inovasi Penerapan terverifikasi berskor 111 untuk tiap urusan (langsung ke basis data)."""
    for nomor, nama_urusan in enumerate(urusan, 1):
        await buat_inovasi_terverifikasi(db, dunia, kode_opd, f"{awalan} {nomor}", nama_urusan)


# =================================================================== IID Kabupaten (admin/verifikator)

async def test_satu_urusan_yandas_menutup_skor_jumlah_inovasi(dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_lengkap(pihak, dunia, "SIPADU", "Kesehatan")           # lewat API: ajukan, periksa, terima
    for jenis in ("iid_terverifikasi", "iid_klaim"):
        p = await proyeksi_iid(pihak.vr, jenis)
        assert p["yandas_terisi"] == ["Kesehatan"] and len(p["yandas_kosong"]) == 5
        assert (p["yandas_terpenuhi"], p["yandas_minimal"], p["yandas_kurang"]) == (1, 6, 5)
        assert p["skor_jumlah_inovasi"] == 0                    # syarat 6 urusan tidak terpenuhi
        cocok_iid(p, harapan_iid([PENUH], 1))


async def test_urusan_wajib_keenam_membuka_skor_jumlah_inovasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    *lima, keenam = iga.URUSAN_YANDAS
    await inovasi_massal(db, dunia, lima)
    sebelum = await proyeksi_iid(pihak.vr)
    assert sebelum["yandas_terpenuhi"] == 5 and sebelum["yandas_kurang"] == 1
    assert sebelum["yandas_kosong"] == [keenam]
    assert sebelum["skor_jumlah_inovasi"] == 0
    cocok_iid(sebelum, harapan_iid([PENUH] * 5, 5))

    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Inovasi keenam", keenam)
    sesudah = await proyeksi_iid(pihak.vr)
    assert sesudah["yandas_terpenuhi"] == 6 and sesudah["yandas_kosong"] == []
    assert sesudah["skor_jumlah_inovasi"] == pytest.approx(float(iga.skor_jumlah_inovasi(6, 6)))
    assert sesudah["skor_jumlah_inovasi"] > 0
    assert sesudah["indeks"] > sebelum["indeks"]
    cocok_iid(sesudah, harapan_iid([PENUH] * 6, 6))


async def test_urusan_dicocokkan_tanpa_peduli_huruf_dan_spasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Inovasi", "  KESEHATAN ")
    assert (await proyeksi_iid(pihak.vr))["yandas_terisi"] == ["Kesehatan"]


async def test_pembagi_minimal_14(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_massal(db, dunia, list(iga.URUSAN_YANDAS))
    enam = await proyeksi_iid(pihak.vr)
    assert (enam["pembagi"], enam["pembagi_minimal"], enam["kursi_kosong"]) == (14, 14, 8)  # 6 inovasi dibagi 14
    cocok_iid(enam, harapan_iid([PENUH] * 6, 6))

    await inovasi_massal(db, dunia, ["Pariwisata"] * 8, kode_opd=KANAN, awalan="Inovasi tambahan")
    empat_belas = await proyeksi_iid(pihak.vr)
    assert empat_belas["jumlah_inovasi"] == 14 and empat_belas["kursi_kosong"] == 0
    assert empat_belas["rata_kematangan"] == pytest.approx(111.0)
    assert empat_belas["indeks"] > enam["indeks"]                      # kursi kosong terisi: indeks naik tajam
    cocok_iid(empat_belas, harapan_iid([PENUH] * 14, 6))

    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Inovasi ke-15", "Pariwisata")
    lima_belas = await proyeksi_iid(pihak.vr)
    assert lima_belas["pembagi"] == 15 and lima_belas["kursi_kosong"] == 0     # lebih dari 14: dibagi jumlahnya
    cocok_iid(lima_belas, harapan_iid([PENUH] * 15, 6))


async def test_parameter_iid_tahun_penilaian_dibaca_dari_periode(db: Any, klien: Any) -> None:
    """Periode 2026 menyimpan pembagi minimal 12 dan minimal 5 urusan wajib (tabel prognosis juknis IID);
    jendela umurnya 2024-2025. Dashboard memakai nilai yang tersimpan itu."""
    dunia = await siapkan_dunia(db, tahun=2026)
    pihak = await siapkan_pihak(db, klien, dunia)
    assert (dunia.periode.pembagi_minimal, dunia.periode.min_urusan_yandas) == (12, 5)

    await inovasi_massal(db, dunia, iga.URUSAN_YANDAS[:5])                  # lima urusan: cukup untuk tahun 2026
    p = await proyeksi_iid(pihak.vr)
    assert (p["pembagi"], p["pembagi_minimal"], p["kursi_kosong"]) == (12, 12, 7)
    assert (p["yandas_terpenuhi"], p["yandas_minimal"], p["yandas_kurang"]) == (5, 5, 0)
    assert p["skor_jumlah_inovasi"] == pytest.approx(1.9)                       # 5 x 0,38
    assert p["jendela_umur"] == "1 Januari 2024 s.d. 31 Desember 2025"
    cocok_iid(p, harapan_iid([PENUH] * 5, 5, pembagi_minimal=12, min_urusan=5))

    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Terlalu baru", "Sosial", mulai=date(2026, 2, 1))
    assert (await proyeksi_iid(pihak.vr))["jumlah_inovasi"] == 5            # penerapan 2026: di luar jendela 2024-2025


async def test_parameter_iid_periode_yang_diubah_ikut_berubah(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_massal(db, dunia, iga.URUSAN_YANDAS[:5])
    assert (await proyeksi_iid(pihak.vr))["skor_jumlah_inovasi"] == 0       # 14 / 6: lima urusan belum cukup

    dunia.periode.pembagi_minimal, dunia.periode.min_urusan_yandas = 10, 5
    await db.commit()
    p = await proyeksi_iid(pihak.vr)
    assert (p["pembagi"], p["yandas_minimal"]) == (10, 5) and p["skor_jumlah_inovasi"] == pytest.approx(1.9)
    cocok_iid(p, harapan_iid([PENUH] * 5, 5, pembagi_minimal=10, min_urusan=5))


async def test_iid_hanya_menghitung_tahap_penerapan(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Penerapan", "Kesehatan")
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Masih uji coba", "Pendidikan", tahapan=k.UJI_COBA)
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Masih inisiatif", "Sosial", tahapan=k.INISIATIF)
    for jenis in ("iid_terverifikasi", "iid_klaim"):
        p = await proyeksi_iid(pihak.vr, jenis)
        assert (p["jumlah_inovasi"], p["bukan_penerapan"], p["di_luar_jendela"]) == (1, 2, 0)
        assert p["yandas_terisi"] == ["Kesehatan"]                         # urusan inovasi non-Penerapan tak dihitung
        cocok_iid(p, harapan_iid([PENUH], 1))
    assert (await pihak.vr.get(STATISTIK)).json()["total_inovasi"] == 3     # tetap terdata di hitungan status


async def test_syarat_umur_inovasi_hanya_untuk_iid(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Jendela IID 2027 = penerapan awal atau pengembangan terbaru pada 2025-2026. Inovasi di luarnya tidak ikut
    IID (skor maupun urusan wajibnya), tetapi tetap ikut IIPD yang tidak mensyaratkan umur."""
    await buat_spd_pd_terverifikasi(db, dunia, KIRI)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Dalam jendela", "Kesehatan")                # 1 Juni 2025
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Dikembangkan", "Pendidikan",
                                     mulai=date(2023, 1, 1), kembang=date(2026, 3, 1))
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Terlalu tua", "Sosial", mulai=date(2023, 1, 1))
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Terlalu baru", "Sosial", mulai=date(2027, 1, 1))
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Tanpa tanggal", "Sosial", mulai=None)

    for jenis in ("iid_terverifikasi", "iid_klaim"):
        iid = await proyeksi_iid(pihak.vr, jenis)
        assert (iid["jumlah_inovasi"], iid["di_luar_jendela"], iid["bukan_penerapan"]) == (2, 3, 0)
        assert iid["jendela_umur"] == "1 Januari 2025 s.d. 31 Desember 2026"
        assert iid["yandas_terisi"] == ["Pendidikan", "Kesehatan"]         # "Sosial" hanya dari inovasi di luar jendela
        cocok_iid(iid, harapan_iid([PENUH, PENUH], 2))
    for jenis in ("iipd_terverifikasi", "iipd_klaim"):
        iipd = await proyeksi(pihak.op, jenis)
        assert iipd["jumlah_inovasi"] == 5                                  # kelimanya dihitung IIPD
        cocok_iipd(iipd, harapan_iipd(24, [PENUH] * 5))


async def test_layak_mengikuti_indeks_yang_ditampilkan(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Kelayakan IIPD tanpa syarat umur, kelayakan IID dengan syarat umur: hitungan "layak" di dashboard dan
    rekap mengikuti indeks yang sedang ditampilkan."""
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Baru", "Kesehatan")
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Lama", "Pendidikan", mulai=date(2022, 1, 1))

    operator = (await pihak.op.get(STATISTIK)).json()
    assert operator["mode"] == "iipd" and operator["total_inovasi"] == 2 and operator["layak"] == 2
    kabupaten = (await pihak.vr.get(STATISTIK)).json()
    assert kabupaten["mode"] == "iid" and kabupaten["total_inovasi"] == 2 and kabupaten["layak"] == 1
    per_pd = (await pihak.vr.get(STATISTIK, opd_id=dunia.opd[KIRI].id)).json()
    assert per_pd["mode"] == "iipd" and per_pd["layak"] == 2
    rekap = {r["opd"]["kode"]: r for r in (await pihak.vr.get(REKAP)).json()}
    assert rekap[KIRI]["layak"] == 2                                       # rekap OPD = IIPD


async def test_klaim_lebih_tinggi_dari_terverifikasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_massal(db, dunia, list(iga.URUSAN_YANDAS))
    ragu = await inovasi_lengkap(pihak, dunia, "Inovasi belum diterima", "Perhubungan", terima=False)
    await verifikasi_semua_sid(pihak.vr, ragu, dunia.sid, "ditolak", "SK belum ditandatangani.")

    d = (await pihak.vr.get(f"/api/inovasi/{ragu}")).json()
    assert d["skor_klaim"] == pytest.approx(111.0) and d["skor_terverifikasi"] == 0

    ringkasan = (await pihak.vr.get(STATISTIK)).json()
    assert ringkasan["mode"] == "iid" and ringkasan["total_inovasi"] == 7 and ringkasan["layak"] == 7
    assert ringkasan["terverifikasi"] == 6 and ringkasan["menunggu_verifikasi"] == 1
    klaim, terverifikasi = ringkasan["iid_klaim"], ringkasan["iid_terverifikasi"]
    assert klaim["indeks"] > terverifikasi["indeks"]
    cocok_iid(klaim, harapan_iid([PENUH] * 7, 6))
    # yang belum berstatus terverifikasi (masih diajukan) tidak dihitung sama sekali pada versi terverifikasi
    cocok_iid(terverifikasi, harapan_iid([PENUH] * 6, 6))


async def test_skor_spd_pemda_masuk_iid(dunia: Dunia, pihak: Pihak) -> None:
    await isi_spd_pemda(pihak.vr, dunia.spd, pilihan=3)
    p = await proyeksi_iid(pihak.vr)
    assert p["skor_spd"] == pytest.approx(63.0) and p["skor_spd_maks"] == pytest.approx(63.0)
    cocok_iid(p, harapan_iid([], 0, skor_spd=Decimal(63)))
    assert p["skor_total"] == pytest.approx(63.0)                    # belum ada inovasi sama sekali
    # skor SPD pemda diisi verifikator sendiri: sama untuk klaim dan terverifikasi
    assert (await proyeksi_iid(pihak.vr, "iid_klaim"))["skor_spd"] == pytest.approx(63.0)


async def test_spd_pemda_dan_spd_perangkat_daerah_tidak_saling_memengaruhi(
        db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """15 indikator SPD pemda (``opd_id`` kosong) hanya masuk IID; 6 indikator SPD per PD hanya masuk IIPD
    PD itu. Isian satu aspek tidak boleh muncul di hitungan atau daftar aspek lain."""
    await buat_spd_pemda(db, dunia, pilihan=3)
    assert (await proyeksi_iid(pihak.vr))["skor_spd"] == pytest.approx(63.0)
    cocok_iipd(await proyeksi(pihak.op), harapan_iipd(0, []))
    assert [b["nomor"] for b in (await spd_pd(pihak.op))["indikator"]] == [1, 2, 3, 4, 5, 6]
    assert all(r["iipd_klaim"] == 0 and r["iipd_terverifikasi"] == 0 for r in (await pihak.vr.get(REKAP)).json())

    await buat_spd_pd_terverifikasi(db, dunia, KIRI, pilihan=4)
    cocok_iipd(await proyeksi(pihak.op), harapan_iipd(24, []))
    assert (await proyeksi_iid(pihak.vr))["skor_spd"] == pytest.approx(63.0)     # tak bertambah oleh SPD per PD
    assert len((await pihak.vr.get("/api/spd")).json()) == len(dunia.spd)         # daftar SPD pemda tetap 20 baris


# =================================================================== IIPD per Perangkat Daerah (operator)

async def test_spd_penuh_dan_satu_inovasi_penerapan(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KIRI, pilihan=4)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "SIPADU", "Kesehatan")
    for jenis in ("iipd_terverifikasi", "iipd_klaim"):
        p = await proyeksi(pihak.op, jenis)
        cocok_iipd(p, harapan_iipd(24, [PENUH]))
        # hitungan tangan menurut juknis: satu inovasi dibagi MAKS(2, 1) = 2
        #   Skor SIPD = (111 / 2 + 7,6) / 187 x 100 = 33,74;  IIPD = 25,2% x 100 + 74,8% x 33,74 = 50,44
        assert (p["nilai_spd"], p["skor_spd"], p["rata_skor_sipd"], p["skor_jumlah_inovasi"]) == (24, 100, 55.5, 7.6)
        assert (p["pembagi"], p["pembagi_minimal"], p["kursi_kosong"]) == (2, 2, 1)
        assert p["skor_sipd_mentah"] == pytest.approx(63.1) and p["skor_sipd"] == pytest.approx(33.74)
        assert p["kontribusi_spd"] == pytest.approx(25.2) and p["kontribusi_sipd"] == pytest.approx(25.24)
        assert p["indeks"] == pytest.approx(50.44) and p["kategori"] == "Cukup Inovatif"
        assert p["bobot_spd"] == pytest.approx(25.2) and p["bobot_sipd"] == pytest.approx(74.8)
        assert (p["jumlah_inovasi"], p["jumlah_inovasi_dihitung"], p["sisa_batas_inovasi"]) == (1, 1, 9)
        assert p["bukan_penerapan"] == 0


async def test_dua_inovasi_penerapan_tanpa_kursi_kosong(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KIRI, pilihan=4)
    await inovasi_massal(db, dunia, ["Kesehatan", "Pendidikan"])
    p = await proyeksi(pihak.op)
    cocok_iipd(p, harapan_iipd(24, [PENUH, PENUH]))
    assert (p["pembagi"], p["kursi_kosong"], p["rata_skor_sipd"], p["skor_jumlah_inovasi"]) == (2, 0, 111, 15.2)
    assert p["indeks"] == pytest.approx(75.68) and p["kategori"] == "Inovatif"      # 25,2 + 0,4 x (111 + 15,2)


async def test_pd_tanpa_data_berindeks_nol(dunia: Dunia, pihak: Pihak) -> None:
    for jenis in ("iipd_terverifikasi", "iipd_klaim"):
        p = await proyeksi(pihak.op, jenis)
        cocok_iipd(p, harapan_iipd(0, []))
        assert p["indeks"] == 0 and p["kategori"] == "Belum Berkembang"
        assert (p["jumlah_inovasi"], p["sisa_batas_inovasi"], p["bukan_penerapan"]) == (0, 10, 0)
        assert (p["pembagi"], p["kursi_kosong"]) == (2, 2)


async def test_hanya_tahap_penerapan_yang_dihitung(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Penerapan A", "Kesehatan")
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Penerapan B", "Pendidikan")
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Masih uji coba", "Kesehatan", tahapan=k.UJI_COBA)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Masih inisiatif", "Kesehatan", tahapan=k.INISIATIF)
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Milik PD lain", "Pangan")

    ringkasan = (await pihak.op.get(STATISTIK)).json()
    assert ringkasan["total_inovasi"] == 4 and ringkasan["opd"]["kode"] == KIRI      # hanya milik DINKES
    for jenis in ("iipd_terverifikasi", "iipd_klaim"):
        p = ringkasan[jenis]
        cocok_iipd(p, harapan_iipd(0, [PENUH, PENUH]))
        assert p["jumlah_inovasi"] == 2 and p["bukan_penerapan"] == 2
        assert p["rata_skor_sipd"] == 111 and p["skor_jumlah_inovasi"] == pytest.approx(15.2)


async def test_batas_sepuluh_inovasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KIRI)
    for nomor in range(1, 11):
        await buat_inovasi_terverifikasi(db, dunia, KIRI, f"Inovasi {nomor}", "Kesehatan")
    p = await proyeksi(pihak.op)
    cocok_iipd(p, harapan_iipd(24, [PENUH] * 10))
    assert (p["jumlah_inovasi"], p["jumlah_inovasi_dihitung"], p["sisa_batas_inovasi"]) == (10, 10, 0)
    assert p["skor_jumlah_inovasi"] == 76 and p["skor_sipd_mentah"] == 187       # 111 + 76: nilai tertinggi
    assert p["skor_sipd"] == 100 and p["indeks"] == 100 and p["kategori"] == "Sangat Inovatif"

    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Inovasi kesebelas", "Kesehatan")
    p = await proyeksi(pihak.op)
    cocok_iipd(p, harapan_iipd(24, [PENUH] * 11))
    assert (p["jumlah_inovasi"], p["jumlah_inovasi_dihitung"]) == (11, 10)       # kesebelas tak menambah skor
    assert p["skor_jumlah_inovasi"] == 76 and p["indeks"] == 100                 # semua 111: rata-rata tetap 111


async def test_pembagi_adalah_maks_dua_dan_jumlah_inovasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Satu inovasi berskor 111 dibagi 2 (bukan 1), tiga inovasi dibagi 3. Inovasi tanpa isian mengisi
    pembagi tetapi menyumbang nol -- sama dengan juknis IID, hanya pembagi minimalnya 2."""
    from sqlalchemy import delete

    from app.models import NilaiSID

    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Lengkap", "Kesehatan")
    satu = await proyeksi(pihak.op, "iipd_klaim")
    assert (satu["pembagi"], satu["rata_skor_sipd"]) == (2, 55.5)

    kosong = await buat_inovasi_terverifikasi(db, dunia, KIRI, "Kosong", "Pendidikan")
    await db.execute(delete(NilaiSID).where(NilaiSID.inovasi_id == kosong.id))
    await db.commit()
    dua = await proyeksi(pihak.op, "iipd_klaim")
    cocok_iipd(dua, harapan_iipd(0, [PENUH, NOL]))
    assert (dua["pembagi"], dua["kursi_kosong"]) == (2, 0)
    assert dua["rata_skor_sipd"] == pytest.approx(55.5) and dua["skor_jumlah_inovasi"] == pytest.approx(15.2)
    assert dua["indeks"] == pytest.approx(28.28)                                # 0,4 x (55,5 + 15,2)

    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Lengkap lagi", "Sosial")
    tiga = await proyeksi(pihak.op, "iipd_klaim")
    cocok_iipd(tiga, harapan_iipd(0, [PENUH, NOL, PENUH]))
    assert tiga["pembagi"] == 3 and tiga["rata_skor_sipd"] == pytest.approx(74.0)    # 222 / 3


async def test_iipd_tidak_memakai_syarat_urusan_wajib_pelayanan_dasar(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Skor Jumlah Inovasi IIPD selalu 7,6 per inovasi Penerapan -- urusan inovasinya (di sini "Pangan", bukan
    pelayanan dasar) tidak berpengaruh, berbeda dengan IID kabupaten."""
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Inovasi pangan", "Pangan")
    p = await proyeksi(pihak.op2)
    assert p["skor_jumlah_inovasi"] == pytest.approx(7.6)
    iid = await proyeksi_iid(pihak.vr)
    assert iid["skor_jumlah_inovasi"] == 0 and iid["yandas_terpenuhi"] == 0


# ------------------------------------------------------------------ klaim lawan terverifikasi

async def test_klaim_lebih_tinggi_dari_terverifikasi_sampai_diverifikasi(dunia: Dunia, pihak: Pihak) -> None:
    kiri = dunia.opd[KIRI].id
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=4)                                 # klaim 24, belum diperiksa
    inovasi_id = await inovasi_lengkap(pihak, dunia, "Belum diterima", terima=False)    # skor 111, status diajukan

    klaim = await proyeksi(pihak.op, "iipd_klaim")
    belum = await proyeksi(pihak.op, "iipd_terverifikasi")
    cocok_iipd(klaim, harapan_iipd(24, [PENUH]))
    cocok_iipd(belum, harapan_iipd(0, []))                  # tak ada yang diterima: SPD dan inovasi tidak dihitung
    assert klaim["indeks"] == pytest.approx(50.44) and belum["indeks"] == 0

    await verifikasi_semua_spd_pd(pihak.vr, dunia.spd_pd, kiri)                         # SPD diterima saja
    cocok_iipd(await proyeksi(pihak.op), harapan_iipd(24, []))
    assert (await proyeksi(pihak.op))["indeks"] == pytest.approx(25.2)

    r = await pihak.vr.post(f"/api/inovasi/{inovasi_id}/verifikasi", {"keputusan": "terima", "catatan": "ok"})
    assert r.status_code == 200, r.text[:200]                                           # inovasi diterima pula
    cocok_iipd(await proyeksi(pihak.op), harapan_iipd(24, [PENUH]))
    assert (await proyeksi(pihak.op))["indeks"] == (await proyeksi(pihak.op, "iipd_klaim"))["indeks"]


async def test_hanya_baris_spd_yang_diterima_masuk_terverifikasi(dunia: Dunia, pihak: Pihak) -> None:
    kiri = dunia.opd[KIRI].id
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=3)                                 # klaim 6 x 3 = 18
    await verifikasi_semua_spd_pd(pihak.vr, dunia.spd_pd[:2], kiri)                     # 2 diterima = 6
    await verifikasi_semua_spd_pd(pihak.vr, dunia.spd_pd[2:3], kiri, "ditolak", "Dokumen tidak sesuai.")

    klaim = await proyeksi(pihak.op, "iipd_klaim")
    verif = await proyeksi(pihak.op)
    cocok_iipd(klaim, harapan_iipd(18, []))
    cocok_iipd(verif, harapan_iipd(6, []))
    assert klaim["skor_spd"] == 75 and verif["skor_spd"] == 25
    assert verif["indeks"] == pytest.approx(6.3)                                        # 25 x 25,2%
    # halaman Satuan Perangkat Daerah melaporkan angka yang sama
    data = await spd_pd(pihak.op)
    assert data["jumlah_nilai_klaim"] == 18 and data["jumlah_nilai_terverifikasi"] == 6


async def test_draf_dihitung_pada_klaim_tetapi_tidak_pada_terverifikasi(
        db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Inovasi yang masih draf ikut klaim (apa yang diakui OPD) -- tetapi belum ikut terverifikasi."""
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Selesai", "Kesehatan")
    await buat_inovasi(pihak.op, "Masih draf")                           # tahap Penerapan, indikator belum diisi
    klaim = await proyeksi(pihak.op, "iipd_klaim")
    verif = await proyeksi(pihak.op)
    assert klaim["jumlah_inovasi"] == 2 and verif["jumlah_inovasi"] == 1
    cocok_iipd(klaim, harapan_iipd(0, [PENUH, NOL]))
    cocok_iipd(verif, harapan_iipd(0, [PENUH]))
    assert verif["indeks"] == pytest.approx(25.24) and klaim["indeks"] == pytest.approx(28.28)


async def test_spd_milik_pd_lain_tidak_ikut_terhitung(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KANAN, pilihan=4)
    cocok_iipd(await proyeksi(pihak.op), harapan_iipd(0, []))                       # DINKES tidak terpengaruh
    cocok_iipd(await proyeksi(pihak.op2), harapan_iipd(24, []))                     # DISTANPANGAN
    assert (await proyeksi(pihak.op2))["indeks"] == pytest.approx(25.2)
    assert (await proyeksi(pihak.op2))["kategori"] == "Kurang Inovatif"


# ------------------------------------------------------------------ siapa melihat apa

async def test_mode_dashboard_menurut_peran(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Admin dan verifikator: IID Kabupaten (atau IIPD satu PD bila ``opd_id`` diberikan). Operator: IIPD PD-nya."""
    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    admin = await masuk(klien, "uji_admin")
    kiri = dunia.opd[KIRI].id
    for api in (admin, pihak.vr):
        semua = (await api.get(STATISTIK)).json()
        assert semua["mode"] == "iid" and semua["opd"] is None
        assert semua["iid_klaim"] is not None and semua["iid_terverifikasi"] is not None
        assert semua["iipd_klaim"] is None and semua["iipd_terverifikasi"] is None
        satu = (await api.get(STATISTIK, opd_id=kiri)).json()
        assert satu["mode"] == "iipd" and satu["opd"]["kode"] == KIRI
        assert satu["iid_klaim"] is None and satu["iid_terverifikasi"] is None
        assert satu["iipd_klaim"] is not None and satu["iipd_terverifikasi"] is not None
    operator = (await pihak.op.get(STATISTIK)).json()
    assert operator["mode"] == "iipd" and operator["opd"]["kode"] == KIRI
    assert operator["iid_klaim"] is None and operator["iid_terverifikasi"] is None
    assert operator["iipd_klaim"] is not None and operator["iipd_terverifikasi"] is not None


async def test_verifikator_memilih_pd_lewat_opd_id(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KIRI)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "Milik DINKES", "Kesehatan")
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Milik DISTAN", "Pangan")

    semua = (await pihak.vr.get(STATISTIK)).json()       # tanpa PD terpilih: IID Kabupaten atas seluruh inovasi
    assert semua["opd"] is None and semua["iipd_klaim"] is None and semua["iipd_terverifikasi"] is None
    assert semua["total_inovasi"] == 2 and semua["opd_terlibat"] == 2
    cocok_iid(semua["iid_terverifikasi"], harapan_iid([PENUH, PENUH], 1))     # "Pangan" bukan urusan wajib

    p = await proyeksi(pihak.vr, opd_id=dunia.opd[KIRI].id)
    cocok_iipd(p, harapan_iipd(24, [PENUH]))
    satu = (await pihak.vr.get(STATISTIK, opd_id=dunia.opd[KIRI].id)).json()
    assert satu["opd"]["kode"] == KIRI and satu["opd"]["id"] == dunia.opd[KIRI].id
    assert satu["total_inovasi"] == 1 and satu["opd_terlibat"] == 1          # dibatasi pada PD itu
    assert (await pihak.vr.get(STATISTIK, opd_id=999999)).status_code == 404


async def test_operator_hanya_melihat_pd_sendiri(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_spd_pd_terverifikasi(db, dunia, KANAN)
    ok = await pihak.op.get(STATISTIK, opd_id=dunia.opd[KIRI].id)             # menyebut PD-nya sendiri: boleh
    assert ok.status_code == 200 and ok.json()["opd"]["kode"] == KIRI
    lain = await pihak.op.get(STATISTIK, opd_id=dunia.opd[KANAN].id)
    assert lain.status_code == 403
    assert (await pihak.op.get(REKAP)).status_code == 403                     # rekap seluruh PD: verifikator saja


async def test_operator_tanpa_opd_tidak_melihat_apa_apa(db: Any, dunia: Dunia, klien: Any) -> None:
    await buat_pengguna(db, "tanpa_opd")
    api = await masuk(klien, "tanpa_opd")
    r = await api.get(STATISTIK)
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "iipd" and data["opd"] is None
    for kolom in ("iid_klaim", "iid_terverifikasi", "iipd_klaim", "iipd_terverifikasi"):
        assert data[kolom] is None, kolom
    assert data["total_inovasi"] == 0 and data["sebaran_kategori"] == []


async def test_tanpa_login_ditolak(dunia: Dunia, klien: Any) -> None:
    assert (await Api(klien).get(STATISTIK)).status_code == 401
    assert (await Api(klien).get(REKAP)).status_code == 401


# ------------------------------------------------------------------ ringkasan dan rekap

async def test_ringkasan_menghitung_status_dan_opd_terlibat(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import OPD

    await buat_inovasi(pihak.op, "Draft DINKES")
    await buat_inovasi_terverifikasi(db, dunia, KANAN, "Selesai", "Pangan")
    diajukan = await buat_inovasi(pihak.op2, "Diajukan", "Pangan")
    assert (await pihak.op2.post(f"/api/inovasi/{diajukan}/ajukan")).status_code == 200

    ringkasan = (await pihak.vr.get(STATISTIK)).json()
    assert ringkasan["tahun"] == 2027
    assert ringkasan["total_inovasi"] == 3
    assert ringkasan["menunggu_verifikasi"] == 1 and ringkasan["terverifikasi"] == 1
    assert ringkasan["layak"] == 1                                  # hanya "Selesai": yang lain belum mengisi indikator
    assert ringkasan["opd_terlibat"] == 2
    assert ringkasan["opd_belum_lapor"] == await hitung(db, OPD, OPD.aktif.is_(True)) - 2
    per_tahapan = {x["label"]: x["jumlah"] for x in ringkasan["per_tahapan"]}
    assert per_tahapan[dict(k.TAHAPAN)[k.PENERAPAN]] == 3
    assert sum(per_tahapan.values()) == 3

    rekap = {r["opd"]["kode"]: r for r in (await pihak.vr.get(REKAP)).json()}
    assert rekap[KIRI]["jumlah"] == 1 and rekap[KIRI]["terverifikasi"] == 0 and rekap[KIRI]["penerapan"] == 1
    assert rekap[KANAN]["jumlah"] == 2 and rekap[KANAN]["terverifikasi"] == 1 and rekap[KANAN]["penerapan"] == 2
    assert rekap[KANAN]["layak"] == 1
    # DISTANPANGAN: klaim = (111 + 0) / 2 + 15,2 untuk 2 inovasi; terverifikasi = hanya "Selesai", dibagi MAKS(2, 1)
    assert rekap[KANAN]["iipd_klaim"] == pytest.approx(28.28)
    assert rekap[KANAN]["iipd_terverifikasi"] == pytest.approx(25.24)
    assert rekap[KANAN]["kategori_klaim"] == "Kurang Inovatif"
    assert rekap[KANAN]["kategori_terverifikasi"] == "Kurang Inovatif"
    # DINKES: satu draf kosong: klaim 0,4 x 7,6, belum ada yang terverifikasi
    assert rekap[KIRI]["iipd_klaim"] == pytest.approx(3.04) and rekap[KIRI]["iipd_terverifikasi"] == 0


async def test_rekap_opd_memuat_semua_pd_aktif_dan_terurut_menurut_iipd(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import OPD

    await buat_spd_pd_terverifikasi(db, dunia, KIRI)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "SIPADU", "Kesehatan")
    await buat_spd_pd_terverifikasi(db, dunia, KANAN)
    await isi_spd_pd(pihak.vr, dunia.spd_pd, pilihan=4, opd_id=dunia.opd[BAPPERIDA].id)   # klaim saja, belum diperiksa

    r = await pihak.vr.get(REKAP)
    assert r.status_code == 200
    rekap = r.json()
    assert len(rekap) == await hitung(db, OPD, OPD.aktif.is_(True))
    assert [x["opd"]["kode"] for x in rekap[:3]] == [KIRI, KANAN, BAPPERIDA]
    kiri, kanan, bapperida = rekap[:3]

    assert (kiri["skor_spd_klaim"], kiri["skor_spd_terverifikasi"]) == (100, 100)
    assert kiri["skor_sipd_klaim"] == pytest.approx(33.74) and kiri["skor_sipd_terverifikasi"] == pytest.approx(33.74)
    assert kiri["iipd_klaim"] == pytest.approx(50.44) and kiri["iipd_terverifikasi"] == pytest.approx(50.44)
    assert kiri["kategori_klaim"] == kiri["kategori_terverifikasi"] == "Cukup Inovatif"
    assert (kiri["jumlah"], kiri["penerapan"], kiri["terverifikasi"], kiri["layak"]) == (1, 1, 1, 1)

    assert kanan["iipd_terverifikasi"] == pytest.approx(25.2) and kanan["kategori_terverifikasi"] == "Kurang Inovatif"
    assert (kanan["jumlah"], kanan["skor_sipd_terverifikasi"]) == (0, 0)

    assert bapperida["iipd_klaim"] == pytest.approx(25.2) and bapperida["iipd_terverifikasi"] == 0
    assert bapperida["kategori_klaim"] == "Kurang Inovatif"
    assert bapperida["kategori_terverifikasi"] == "Belum Berkembang"

    sisa = rekap[3:]                                                       # yang lain: nol, urut nama
    assert sisa and all(x["iipd_klaim"] == 0 and x["iipd_terverifikasi"] == 0 for x in sisa)
    assert [x["opd"]["nama"] for x in sisa] == sorted(x["opd"]["nama"] for x in sisa)


async def test_sebaran_kategori_iipd_untuk_dashboard_kabupaten(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import OPD

    await buat_spd_pd_terverifikasi(db, dunia, KIRI)
    await buat_inovasi_terverifikasi(db, dunia, KIRI, "SIPADU", "Kesehatan")           # 50,44 Cukup Inovatif
    await buat_spd_pd_terverifikasi(db, dunia, KANAN)                                   # 25,2 Kurang Inovatif

    ringkasan = (await pihak.vr.get(STATISTIK)).json()
    sebaran = {x["label"]: x["jumlah"] for x in ringkasan["sebaran_kategori"]}
    assert list(sebaran) == iga.DAFTAR_KATEGORI_IIPD                                    # kelima kategori, berurutan
    jumlah_pd = await hitung(db, OPD, OPD.aktif.is_(True))
    assert sebaran["Cukup Inovatif"] == 1 and sebaran["Kurang Inovatif"] == 1
    assert sebaran["Inovatif"] == 0 and sebaran["Sangat Inovatif"] == 0
    assert sebaran["Belum Berkembang"] == jumlah_pd - 2 and sum(sebaran.values()) == jumlah_pd

    # satu PD terpilih: sebaran tidak relevan
    satu = (await pihak.vr.get(STATISTIK, opd_id=dunia.opd[KIRI].id)).json()
    assert satu["sebaran_kategori"] == []
    # operator tidak mendapat sebaran PD lain
    assert (await pihak.op.get(STATISTIK)).json()["sebaran_kategori"] == []
