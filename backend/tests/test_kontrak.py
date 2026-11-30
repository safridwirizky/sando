"""Kontrak antara API dan antarmuka React (port dari ``uji_kontrak.py``).

Setiap kolom yang dibaca frontend (``frontend/src/types.ts``) harus benar-benar ada di balasan API.
Ini yang biasanya jebol saat backend berubah tetapi frontend belum ikut. Perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest

from app import konstanta as k
from tests.fabrik import URL_BUKTI, Api, Dunia, buat_pengguna, masuk, siapkan_dunia

ASAL_FRONTEND = "http://localhost:5173"

KOLOM_OPD = ["id", "kode", "nama"]
KOLOM_PROYEKSI = [
    "mode", "jumlah_inovasi", "pembagi", "kursi_kosong", "skor_spd", "skor_spd_maks",
    "rata_kematangan", "skor_jumlah_inovasi", "skor_jumlah_inovasi_maks", "skor_sid", "skor_total",
    "skor_total_maks", "indeks", "kategori", "yandas_terpenuhi", "yandas_kurang", "yandas_terisi",
    "yandas_kosong"]
KATEGORI = ("Sangat Inovatif", "Inovatif", "Kurang Inovatif", "Tidak Dapat Dinilai")


def punya(obj: dict[str, Any], kolom: list[str]) -> None:
    """``obj`` harus memuat semua kolom yang dipakai antarmuka."""
    hilang = [x for x in kolom if x not in obj]
    assert not hilang, f"kolom hilang: {hilang}"


@dataclass
class Kontrak:
    dunia: Dunia
    op: Api
    vr: Api
    inovasi_id: int


@pytest.fixture
async def kontrak(db: Any, klien: Any) -> Kontrak:
    """SIPADU (OPD DINKES) dengan 6 indikator SID berpilihan 3 dan 5 indikator SPD berpilihan 2,
    semuanya berbukti tautan supaya skornya tidak nol."""
    dunia = await siapkan_dunia(db, window_buka=date(2027, 6, 1), window_tutup=date(2027, 8, 31))
    await buat_pengguna(db, "kon_opd", opd=dunia.opd["DINKES"], nama="Operator Dinkes")
    await buat_pengguna(db, "kon_verif", peran=k.VERIFIKATOR, opd=dunia.opd["BAPPERIDA"], nama="Verifikator")
    op, vr = await masuk(klien, "kon_opd"), await masuk(klien, "kon_verif")

    r = await op.post("/api/inovasi", {
        "nama": "SIPADU", "urusan": "Kesehatan", "tahapan": "penerapan", "tujuan": "x",
        "mulai_penerapan": "2024-03-01", "rancang_bangun": "kata " * 300,
        "nama_inisiator": "Tim Yankes", "asta_cita": "4", "pkpn_klaster": "kesehatan"})
    assert r.status_code == 201, r.text[:300]
    inovasi_id = r.json()["id"]
    for ind in dunia.sid[:6]:
        r = await op.put(f"/api/inovasi/{inovasi_id}/nilai/{ind.id}",
                         {"pilihan": 3, "catatan": "SK ada", "tautan": URL_BUKTI})
        assert r.status_code == 200, r.text[:300]
    for ind in dunia.spd[:5]:
        r = await vr.put(f"/api/spd/{ind.id}", {"pilihan": 2, "tautan": URL_BUKTI})
        assert r.status_code == 200, r.text[:300]
    return Kontrak(dunia, op, vr, inovasi_id)


async def test_profil_dan_antrean(kontrak: Kontrak) -> None:
    """App.tsx dan Masuk.tsx."""
    r = await kontrak.op.get("/api/auth/saya")
    assert r.status_code == 200
    profil = r.json()
    punya(profil, ["id", "username", "nama", "peran", "bisa_verifikasi", "opd"])
    punya(profil["opd"], KOLOM_OPD)
    assert profil["peran"] == "operator"
    assert profil["nama"] == "Operator Dinkes"
    assert profil["bisa_verifikasi"] is False

    assert (await kontrak.vr.get("/api/auth/saya")).json()["bisa_verifikasi"] is True
    # lencana antrean verifikasi
    assert (await kontrak.vr.get("/api/inovasi", status="diajukan")).status_code == 200


async def test_beranda_verifikator(kontrak: Kontrak) -> None:
    """Beranda: proyeksi daerah (rumus Lampiran I penuh) untuk verifikator."""
    r = await kontrak.vr.get("/api/statistik/ringkasan")
    assert r.status_code == 200, r.text[:300]
    ringkasan = r.json()
    punya(ringkasan, [
        "tahun", "total_inovasi", "layak", "menunggu_verifikasi", "terverifikasi", "opd_terlibat",
        "opd_belum_lapor", "proyeksi_klaim", "proyeksi_terverifikasi", "per_tahapan", "per_bentuk"])
    assert ringkasan["tahun"] == 2027
    assert ringkasan["total_inovasi"] == 1
    assert ringkasan["opd_terlibat"] == 1
    punya(ringkasan["proyeksi_klaim"], KOLOM_PROYEKSI)
    punya(ringkasan["proyeksi_terverifikasi"], KOLOM_PROYEKSI)
    punya(ringkasan["per_tahapan"][0], ["label", "jumlah"])
    punya(ringkasan["per_bentuk"][0], ["label", "jumlah"])

    p = ringkasan["proyeksi_klaim"]
    assert p["mode"] == "daerah"
    assert p["kategori"] in KATEGORI, p["kategori"]
    assert all(isinstance(u, str) for u in p["yandas_kosong"])
    assert p["skor_spd"] is not None and p["skor_spd"] > 0     # 5 indikator SPD berbukti tautan
    # batang komposisi tidak boleh melebihi lebar 250 poin, dan jumlah bloknya = skor total
    lebar = float(p["skor_spd"]) + float(p["rata_kematangan"]) + float(p["skor_jumlah_inovasi"])
    assert lebar <= 250, lebar
    assert abs(lebar - float(p["skor_total"])) < 0.02, (lebar, p["skor_total"])
    # belum diajukan -> belum ada yang terverifikasi, tetapi klaimnya sudah terlihat
    assert ringkasan["proyeksi_terverifikasi"]["rata_kematangan"] == 0
    assert p["rata_kematangan"] > 0


async def test_beranda_operator_memakai_rumus_perangkat_daerah(kontrak: Kontrak) -> None:
    """Operator OPD tidak melihat SPD dan syarat urusan pelayanan dasar (mode ``perangkat_daerah``)."""
    r = await kontrak.op.get("/api/statistik/ringkasan")
    assert r.status_code == 200, r.text[:300]
    p = r.json()["proyeksi_klaim"]
    punya(p, KOLOM_PROYEKSI)
    assert p["mode"] == "perangkat_daerah"
    assert p["skor_spd"] is None and p["skor_spd_maks"] is None
    assert p["yandas_terpenuhi"] is None and p["yandas_kurang"] is None
    assert p["yandas_terisi"] == [] and p["yandas_kosong"] == []
    assert p["pembagi"] == 3 and p["kursi_kosong"] == 2
    assert p["kategori"] in KATEGORI


async def test_daftar_inovasi(kontrak: Kontrak) -> None:
    """DaftarInovasi.tsx."""
    r = await kontrak.op.get("/api/inovasi")
    assert r.status_code == 200
    daftar = r.json()
    assert len(daftar) == 1
    punya(daftar[0], [
        "id", "nama", "opd", "tahapan", "jenis", "bentuk", "urusan", "status", "skor_klaim",
        "skor_terverifikasi", "persen_terverifikasi", "klasifikasi_kematangan", "layak", "diperbarui_pada"])
    punya(daftar[0]["opd"], KOLOM_OPD)
    assert daftar[0]["klasifikasi_kematangan"] in ("danger", "warning", "hijau")
    assert daftar[0]["skor_klaim"] > 0

    # saringan dan pencarian
    assert len((await kontrak.op.get("/api/inovasi", status="draft")).json()) == 1
    assert (await kontrak.op.get("/api/inovasi", status="diajukan")).json() == []
    assert len((await kontrak.op.get("/api/inovasi", klasifikasi="danger")).json()) == 1
    assert (await kontrak.op.get("/api/inovasi", klasifikasi="hijau")).json() == []
    assert len((await kontrak.op.get("/api/inovasi", q="SIPADU")).json()) == 1
    assert (await kontrak.op.get("/api/inovasi", q="tidak-ada-inovasi-begini")).json() == []
    assert len((await kontrak.vr.get("/api/inovasi")).json()) == 1       # verifikator melihat semua OPD

    opd = (await kontrak.vr.get("/api/opd")).json()
    assert len(opd) > 0
    punya(opd[0], KOLOM_OPD)


async def test_detail_inovasi(kontrak: Kontrak) -> None:
    """DetailInovasi.tsx."""
    r = await kontrak.op.get(f"/api/inovasi/{kontrak.inovasi_id}")
    assert r.status_code == 200
    d = r.json()
    punya(d, [
        "id", "nama", "opd", "status", "skor_klaim", "skor_terverifikasi", "klasifikasi_kematangan", "layak",
        "bisa_diubah", "masalah_kelayakan", "wajib_belum_terisi", "catatan_verifikasi", "bukti",
        "nama_inisiator", "klasifikasi", "asta_cita", "pkpn_klaster", "pkpn_program", "pengembangan_terbaru",
        "mulai_uji_coba", "mulai_penerapan", "rancang_bangun", "tujuan", "manfaat", "hasil",
        "catatan_internal", "anggaran", "pic_nama", "inisiator", "tahapan", "jenis", "bentuk", "urusan",
        "persen_terverifikasi", "diperbarui_pada", "lintang", "bujur", "sumber_anggaran", "pic_kontak",
        "diajukan_pada", "diverifikasi_pada"])
    assert d["bisa_diubah"] is True
    assert d["status"] == "draft"

    bukti = d["bukti"]
    punya(bukti[0], [
        "indikator_id", "kode", "nomor", "variabel", "nama_indikator", "bobot", "wajib", "parameter_1",
        "parameter_2", "parameter_3", "pilihan", "basis_ukur", "skor", "skor_maks", "catatan", "tautan",
        "nomor_dokumen", "tanggal_dokumen", "berkas", "verifikasi", "catatan_verifikator", "diperbarui_pada"])
    assert isinstance(bukti[0]["berkas"], list)
    assert len(bukti) == 20
    assert all(float(b["bobot"]) > 0 for b in bukti)
    assert all(abs(float(b["skor_maks"]) - float(b["bobot"]) * 3) < 0.01 for b in bukti)
    assert any(b["wajib"] for b in bukti), "harus ada indikator wajib untuk ditandai"
    assert all(b["verifikasi"] in ("menunggu", "diterima", "ditolak") for b in bukti)
    assert isinstance(d["masalah_kelayakan"], list)
    assert all(isinstance(x, str) for x in d["wajib_belum_terisi"])
    # 6 indikator terisi berbukti tautan: skor = bobot x 3
    terisi = [b for b in bukti if b["pilihan"] == 3]
    assert len(terisi) == 6
    assert all(float(b["skor"]) == pytest.approx(float(b["bobot"]) * 3) for b in terisi)
    assert all(float(b["skor"]) == 0 for b in bukti if b["pilihan"] == 0)

    # ruas "lontar" memerlukan bobot yang benar-benar berbeda; ruas Video paling lebar
    bobot = {float(b["bobot"]) for b in bukti}
    assert len(bobot) >= 4, sorted(bobot)
    video = next(b for b in bukti if b["nomor"] == 35)
    assert float(video["bobot"]) == max(bobot)


async def test_indikator_spd(kontrak: Kontrak) -> None:
    """IndikatorSPD.tsx."""
    r = await kontrak.vr.get("/api/spd")
    assert r.status_code == 200
    s = r.json()
    punya(s[0], [
        "indikator_id", "kode", "variabel", "nama", "bobot", "wajib", "parameter_1", "parameter_2",
        "parameter_3", "pilihan", "skor", "skor_maks", "keterangan", "tautan", "berkas"])
    assert isinstance(s[0]["berkas"], list)
    assert len(s) == 20
    assert len({b["variabel"] for b in s}) == 3
    assert sum(float(b["skor"]) for b in s) <= 63
    terisi = [b for b in s if b["pilihan"] == 2]
    assert len(terisi) == 5
    assert all(float(b["skor"]) == pytest.approx(float(b["bobot"]) * 2) for b in terisi)
    # SPD adalah instrumen tingkat daerah: operator OPD tidak boleh membaca maupun mengisinya
    assert (await kontrak.op.get("/api/spd")).status_code == 403
    assert (await kontrak.op.put(f"/api/spd/{kontrak.dunia.spd[0].id}", {"pilihan": 1})).status_code == 403


async def test_rekap_opd(kontrak: Kontrak) -> None:
    """RekapOPD.tsx."""
    r = await kontrak.vr.get("/api/statistik/opd")
    assert r.status_code == 200
    rekap = r.json()
    punya(rekap[0], ["opd", "jumlah", "terverifikasi", "layak", "rata_skor_klaim", "rata_skor_terverifikasi"])
    punya(rekap[0]["opd"], KOLOM_OPD)
    assert rekap[0]["opd"]["kode"] == "DINKES"        # yang punya inovasi paling dulu
    assert rekap[0]["jumlah"] == 1
    assert (await kontrak.op.get("/api/statistik/opd")).status_code == 403   # hanya verifikator


async def test_form_inovasi_menerima_semua_kolom(kontrak: Kontrak) -> None:
    """FormInovasi.tsx."""
    isi = {
        "nama": "SIPADU", "tahapan": "penerapan", "inisiator": "asn", "nama_inisiator": "dr. A",
        "klasifikasi": "perangkat_daerah", "jenis": "digital", "bentuk": "pelayanan_publik",
        "urusan": "Kesehatan", "lintang": "-10.737300", "bujur": "123.074000", "asta_cita": "4",
        "pkpn_klaster": "kesehatan", "pkpn_program": "Pemeriksaan Kesehatan Gratis",
        "mulai_uji_coba": "2023-11-01", "mulai_penerapan": "2024-03-01", "pengembangan_terbaru": "2025-06-01",
        "rancang_bangun": "kata " * 300, "tujuan": "t", "manfaat": "m", "hasil": "h", "anggaran": "45000000",
        "sumber_anggaran": "APBD 2025", "pic_nama": "Kasi", "pic_kontak": "0812", "catatan_internal": "internal"}
    r = await kontrak.op.put(f"/api/inovasi/{kontrak.inovasi_id}", isi)
    assert r.status_code == 200, r.text[:300]
    h = r.json()
    assert h["lintang"] == pytest.approx(-10.7373) and h["bujur"] == pytest.approx(123.074)
    assert h["pkpn_program"] == "Pemeriksaan Kesehatan Gratis"
    assert h["anggaran"] == pytest.approx(45_000_000)
    assert h["mulai_penerapan"] == "2024-03-01" and h["pengembangan_terbaru"] == "2025-06-01"
    assert h["jenis"] == "digital" and h["inisiator"] == "asn"

    # kolom yang boleh kosong boleh dikirim null
    r = await kontrak.op.put(f"/api/inovasi/{kontrak.inovasi_id}", {
        "nama": "SIPADU", "urusan": "Kesehatan", "mulai_penerapan": None, "anggaran": None,
        "lintang": None, "bujur": None})
    assert r.status_code == 200, r.text[:300]
    h = r.json()
    assert h["mulai_penerapan"] is None and h["anggaran"] is None
    assert h["lintang"] is None and h["bujur"] is None


async def test_data_acuan(kontrak: Kontrak) -> None:
    """Periode, indikator, dan OPD -- bentuk yang sama dengan skema Django Ninja sebelumnya."""
    periode = (await kontrak.op.get("/api/periode")).json()
    assert len(periode) == 1
    punya(periode[0], ["id", "tahun", "window_buka", "window_tutup", "aktif"])
    assert periode[0]["tahun"] == 2027 and periode[0]["aktif"] is True
    assert periode[0]["window_buka"] == "2027-06-01" and periode[0]["window_tutup"] == "2027-08-31"

    indikator = (await kontrak.op.get("/api/indikator")).json()
    assert len(indikator) == 40
    punya(indikator[0], [
        "id", "aspek", "kode", "nomor", "variabel", "nama", "bobot", "wajib", "parameter_1", "parameter_2",
        "parameter_3", "panduan"])
    assert {b["aspek"] for b in indikator} == {"spd", "sid"}
    assert len((await kontrak.op.get("/api/indikator", periode_id=kontrak.dunia.periode.id)).json()) == 40

    # tanpa masuk, tidak ada data acuan yang terbuka
    anonim = Api(kontrak.op.klien)
    for jalur in ("/api/opd", "/api/periode", "/api/indikator", "/api/spd", "/api/inovasi"):
        assert (await anonim.get(jalur)).status_code == 401, jalur


async def test_galat_ditampilkan_dengan_jelas(kontrak: Kontrak) -> None:
    """Setiap galat berbentuk ``{"detail": ...}`` -- kunci yang dibaca ``frontend/src/api.ts``."""
    r = await kontrak.op.klien.post("/api/auth/masuk", json={"username": "kon_opd", "password": "salah"})
    assert r.status_code == 401
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]

    r = await kontrak.vr.post(f"/api/inovasi/{kontrak.inovasi_id}/verifikasi", {"keputusan": "revisi", "catatan": ""})
    assert r.status_code == 400
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]

    r = await kontrak.op.get("/api/inovasi/999999")
    assert r.status_code == 404 and isinstance(r.json()["detail"], str)
    assert (await Api(kontrak.op.klien).get("/api/auth/saya")).json()["detail"]
    assert (await kontrak.op.get("/api/ekspor/iga")).status_code == 403

    # galat validasi (422) berupa daftar objek ber-``msg``, yang juga ditangani api.ts
    r = await kontrak.op.post("/api/inovasi", {"urusan": "tanpa nama"})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list) and "msg" in r.json()["detail"][0]


async def test_unduhan_csv_dan_cors(kontrak: Kontrak) -> None:
    """Frontend membaca nama berkas dari ``Content-Disposition``, yang harus dibuka lewat CORS."""
    r = await kontrak.op.klien.get(
        "/api/ekspor/iga", headers={**kontrak.vr.kepala(), "Origin": ASAL_FRONTEND})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="inovasi-rote-ndao-2027.csv"' in r.headers["content-disposition"]
    assert r.headers["access-control-allow-origin"] == ASAL_FRONTEND
    assert "content-disposition" in r.headers["access-control-expose-headers"].lower()
    assert r.content.startswith("﻿".encode())            # BOM supaya Excel membaca UTF-8
    assert b"No,Nama Inovasi,OPD Pelaksana" in r.content

    r = await kontrak.op.post("/api/inovasi/ekspor", {"ids": [kontrak.inovasi_id]})
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    assert b"SIPADU" in r.content

    r = await kontrak.op.post("/api/inovasi/ekspor-rekap", {"ids": [kontrak.inovasi_id]})
    assert r.status_code == 200
    assert ".docx" in r.headers["content-disposition"]
    assert r.content[:2] == b"PK"                                # berkas docx = arsip zip
