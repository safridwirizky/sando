"""Proyeksi indeks dan ringkasan beranda (bagian akhir ``uji_alur.py``): syarat 6 dari 6 urusan wajib
pelayanan dasar, pembagi minimal 14, klaim versus terverifikasi, SPD daerah, dan rumus Perangkat Daerah.

Angka yang diharapkan dihitung ulang dengan fungsi murni ``app.iga``; yang diuji di sini adalah
kabel antara basis data, router, dan fungsi itu. Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat
``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from decimal import Decimal
from typing import Any

import pytest

from app import iga
from app import konstanta as k
from tests.fabrik import (
    URL_BUKTI, Dunia, Pihak, buat_inovasi, buat_inovasi_terverifikasi, hitung, inovasi_lengkap, proyeksi,
    verifikasi_semua_sid)

NOL = Decimal(0)
PENUH = Decimal(111)


def harapan_daerah(skor_sid: list[Decimal], yandas: int, *, skor_spd: Decimal = NOL) -> dict[str, Any]:
    return iga.hitung_indeks(skor_spd, skor_sid, yandas)


def cocok(p: dict[str, Any], h: dict[str, Any]) -> None:
    """Balasan API ``p`` sama dengan hasil fungsi murni ``h`` (angka dibulatkan dua desimal di API)."""
    for kolom in ("jumlah_inovasi", "pembagi", "kursi_kosong", "yandas_terpenuhi", "yandas_kurang", "kategori"):
        if kolom in h:
            assert p[kolom] == h[kolom], (kolom, p[kolom], h[kolom])
    for kolom in ("rata_kematangan", "skor_jumlah_inovasi", "skor_sid", "skor_total", "indeks"):
        assert p[kolom] == pytest.approx(float(h[kolom]), abs=0.011), (kolom, p[kolom], h[kolom])


async def inovasi_massal(db: Any, dunia: Dunia, urusan: list[str], *, kode_opd: str = "DINKES",
                         awalan: str = "Inovasi") -> None:
    """Satu inovasi terverifikasi berskor 111 untuk tiap urusan (langsung ke basis data)."""
    for nomor, nama_urusan in enumerate(urusan, 1):
        await buat_inovasi_terverifikasi(db, dunia, kode_opd, f"{awalan} {nomor}", nama_urusan)


async def test_satu_urusan_yandas_menutup_skor_jumlah_inovasi(dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_lengkap(pihak, dunia, "SIPADU", "Kesehatan")           # lewat API: ajukan, periksa, terima
    for jenis in ("proyeksi_terverifikasi", "proyeksi_klaim"):
        p = await proyeksi(pihak.vr, jenis)
        assert p["mode"] == "daerah"
        assert p["yandas_terisi"] == ["Kesehatan"] and len(p["yandas_kosong"]) == 5
        assert p["yandas_terpenuhi"] == 1 and p["yandas_kurang"] == 5
        assert p["skor_jumlah_inovasi"] == 0                    # syarat 6 urusan tidak terpenuhi
        cocok(p, harapan_daerah([PENUH], 1))


async def test_urusan_wajib_keenam_membuka_skor_jumlah_inovasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    *lima, keenam = iga.URUSAN_YANDAS
    await inovasi_massal(db, dunia, lima)
    sebelum = await proyeksi(pihak.vr)
    assert sebelum["yandas_terpenuhi"] == 5 and sebelum["yandas_kurang"] == 1
    assert sebelum["yandas_kosong"] == [keenam]
    assert sebelum["skor_jumlah_inovasi"] == 0
    cocok(sebelum, harapan_daerah([PENUH] * 5, 5))

    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Inovasi keenam", keenam)
    sesudah = await proyeksi(pihak.vr)
    assert sesudah["yandas_terpenuhi"] == 6 and sesudah["yandas_kosong"] == []
    assert sesudah["skor_jumlah_inovasi"] == pytest.approx(float(iga.skor_jumlah_inovasi(6, 6)))
    assert sesudah["skor_jumlah_inovasi"] > 0
    assert sesudah["indeks"] > sebelum["indeks"]
    cocok(sesudah, harapan_daerah([PENUH] * 6, 6))


async def test_urusan_dicocokkan_tanpa_peduli_huruf_dan_spasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Inovasi", "  KESEHATAN ")
    p = await proyeksi(pihak.vr)
    assert p["yandas_terisi"] == ["Kesehatan"]


async def test_pembagi_minimal_14(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_massal(db, dunia, list(iga.URUSAN_YANDAS))
    enam = await proyeksi(pihak.vr)
    assert enam["pembagi"] == 14 and enam["kursi_kosong"] == 8       # 6 inovasi tetap dibagi 14
    cocok(enam, harapan_daerah([PENUH] * 6, 6))

    await inovasi_massal(db, dunia, ["Pariwisata"] * 8, kode_opd="DISTANPANGAN", awalan="Inovasi tambahan")
    empat_belas = await proyeksi(pihak.vr)
    assert empat_belas["jumlah_inovasi"] == 14 and empat_belas["kursi_kosong"] == 0
    assert empat_belas["rata_kematangan"] == pytest.approx(111.0)
    assert empat_belas["indeks"] > enam["indeks"]                      # kursi kosong terisi: indeks naik tajam
    cocok(empat_belas, harapan_daerah([PENUH] * 14, 6))

    await buat_inovasi_terverifikasi(db, dunia, "DISTANPANGAN", "Inovasi ke-15", "Pariwisata")
    lima_belas = await proyeksi(pihak.vr)
    assert lima_belas["pembagi"] == 15 and lima_belas["kursi_kosong"] == 0     # lebih dari 14: dibagi jumlahnya
    cocok(lima_belas, harapan_daerah([PENUH] * 15, 6))


async def test_klaim_lebih_tinggi_dari_terverifikasi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await inovasi_massal(db, dunia, list(iga.URUSAN_YANDAS))
    ragu = await inovasi_lengkap(pihak, dunia, "Inovasi belum diverifikasi", "Perhubungan", terima=False)
    await verifikasi_semua_sid(pihak.vr, ragu, dunia.sid, "ditolak", "SK belum ditandatangani.")

    d = (await pihak.vr.get(f"/api/inovasi/{ragu}")).json()
    assert d["skor_klaim"] == pytest.approx(111.0) and d["skor_terverifikasi"] == 0

    ringkasan = (await pihak.vr.get("/api/statistik/ringkasan")).json()
    assert ringkasan["total_inovasi"] == 7 and ringkasan["layak"] == 7
    assert ringkasan["terverifikasi"] == 6 and ringkasan["menunggu_verifikasi"] == 1
    klaim, terverifikasi = ringkasan["proyeksi_klaim"], ringkasan["proyeksi_terverifikasi"]
    assert klaim["indeks"] > terverifikasi["indeks"]
    cocok(klaim, harapan_daerah([PENUH] * 7, 6))
    cocok(terverifikasi, harapan_daerah([PENUH] * 6 + [NOL], 6))


async def test_skor_spd_masuk_proyeksi_daerah(dunia: Dunia, pihak: Pihak) -> None:
    for ind in dunia.spd:
        r = await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 3, "tautan": URL_BUKTI})
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])
    p = await proyeksi(pihak.vr)
    assert p["skor_spd"] == pytest.approx(63.0) and p["skor_spd_maks"] == pytest.approx(63.0)
    cocok(p, harapan_daerah([], 0, skor_spd=Decimal(63)))
    assert p["skor_total"] == pytest.approx(63.0)                    # belum ada inovasi sama sekali


async def test_proyeksi_operator_memakai_rumus_perangkat_daerah(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Penerapan A", "Kesehatan", tahapan=k.PENERAPAN)
    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Penerapan B", "Pendidikan", tahapan=k.PENERAPAN)
    await buat_inovasi_terverifikasi(db, dunia, "DINKES", "Masih uji coba", "Kesehatan", tahapan=k.UJI_COBA)
    await buat_inovasi_terverifikasi(db, dunia, "DISTANPANGAN", "Milik OPD lain", "Pangan")

    ringkasan = (await pihak.op.get("/api/statistik/ringkasan")).json()
    assert ringkasan["total_inovasi"] == 3                          # hanya milik DINKES
    p = ringkasan["proyeksi_terverifikasi"]
    h = iga.hitung_indeks_pd([PENUH, PENUH])
    assert p["mode"] == "perangkat_daerah"
    assert p["jumlah_inovasi"] == 2                                 # hanya tahap Penerapan yang dihitung
    assert p["pembagi"] == 3 and p["kursi_kosong"] == 1
    assert p["skor_spd"] is None and p["skor_spd_maks"] is None
    assert p["yandas_terpenuhi"] is None and p["yandas_terisi"] == [] and p["yandas_kosong"] == []
    cocok(p, h)


async def test_ringkasan_menghitung_status_dan_opd_terlibat(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import OPD

    await buat_inovasi(pihak.op, "Draft DINKES")
    await buat_inovasi_terverifikasi(db, dunia, "DISTANPANGAN", "Selesai", "Pangan")
    diajukan = await buat_inovasi(pihak.op2, "Diajukan", "Pangan")
    assert (await pihak.op2.post(f"/api/inovasi/{diajukan}/ajukan")).status_code == 200

    ringkasan = (await pihak.vr.get("/api/statistik/ringkasan")).json()
    assert ringkasan["tahun"] == 2027
    assert ringkasan["total_inovasi"] == 3
    assert ringkasan["menunggu_verifikasi"] == 1 and ringkasan["terverifikasi"] == 1
    assert ringkasan["layak"] == 1                                  # hanya "Selesai": yang lain belum mengisi indikator
    assert ringkasan["opd_terlibat"] == 2
    assert ringkasan["opd_belum_lapor"] == await hitung(db, OPD, OPD.aktif.is_(True)) - 2
    per_tahapan = {x["label"]: x["jumlah"] for x in ringkasan["per_tahapan"]}
    assert per_tahapan[dict(k.TAHAPAN)[k.PENERAPAN]] == 3
    assert sum(per_tahapan.values()) == 3

    rekap = {r["opd"]["kode"]: r for r in (await pihak.vr.get("/api/statistik/opd")).json()}
    assert rekap["DINKES"]["jumlah"] == 1 and rekap["DINKES"]["terverifikasi"] == 0
    assert rekap["DISTANPANGAN"]["jumlah"] == 2 and rekap["DISTANPANGAN"]["terverifikasi"] == 1
    assert rekap["DISTANPANGAN"]["layak"] == 1
    assert rekap["DISTANPANGAN"]["rata_skor_terverifikasi"] == pytest.approx(55.5)   # (111 + 0) / 2
