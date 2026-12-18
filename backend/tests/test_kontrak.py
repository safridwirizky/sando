"""Kontrak antara API dan antarmuka React (port dari ``uji_kontrak.py``).

Setiap kolom yang dibaca frontend (``frontend/src/types.ts``) harus benar-benar ada di balasan API.
Ini yang biasanya jebol saat backend berubah tetapi frontend belum ikut. Perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest

from app import iga
from app import konstanta as k
from tests.fabrik import URL_BUKTI, Api, Dunia, buat_pengguna, masuk, siapkan_dunia

ASAL_FRONTEND = "http://localhost:5173"

KOLOM_OPD = ["id", "kode", "nama"]
KOLOM_PROYEKSI = [          # IIPD satu Perangkat Daerah
    "jumlah_inovasi", "jumlah_inovasi_dihitung", "sisa_batas_inovasi", "pembagi", "pembagi_minimal",
    "kursi_kosong", "bukan_penerapan", "nilai_spd", "nilai_spd_maks", "skor_spd", "rata_skor_sipd",
    "skor_jumlah_inovasi", "skor_jumlah_inovasi_maks", "skor_sipd_mentah", "skor_sipd_maks", "skor_sipd",
    "bobot_spd", "bobot_sipd", "kontribusi_spd", "kontribusi_sipd", "indeks", "kategori"]
KOLOM_PROYEKSI_IID = [      # IID Kabupaten Rote Ndao
    "jumlah_inovasi", "pembagi", "pembagi_minimal", "kursi_kosong", "skor_spd", "skor_spd_maks",
    "rata_kematangan", "skor_jumlah_inovasi", "skor_jumlah_inovasi_maks", "skor_sid", "skor_sid_maks",
    "skor_total", "skor_total_maks", "indeks", "kategori", "yandas_terpenuhi", "yandas_minimal",
    "yandas_kurang", "yandas_terisi", "yandas_kosong", "bukan_penerapan", "di_luar_jendela", "jendela_umur"]
KOLOM_ISIAN_SPD_PD = [      # Satuan Perangkat Daerah (IIPD, 0-4)
    "indikator_id", "kode", "nomor", "variabel", "nama", "bobot", "wajib", "parameter_0", "parameter_1",
    "parameter_2", "parameter_3", "parameter_4", "panduan", "pilihan", "skor", "skor_maks", "keterangan",
    "tautan", "berkas", "verifikasi", "catatan_verifikator", "diperbarui_pada"]
KOLOM_ISIAN_SPD_PEMDA = [   # Satuan Pemerintah Daerah (IID, 0-3)
    "indikator_id", "kode", "variabel", "nama", "bobot", "wajib", "parameter_1", "parameter_2", "parameter_3",
    "pilihan", "skor", "skor_maks", "keterangan", "tautan", "berkas"]
KOLOM_AKUN = ["id", "username", "nama", "opd", "nip", "telepon", "is_active", "is_admin_opd", "esa_office"]
KATEGORI_IIPD = tuple(iga.DAFTAR_KATEGORI_IIPD)      # Belum Berkembang ... Sangat Inovatif (juknis IIPD)
KATEGORI_IID = tuple(iga.DAFTAR_KATEGORI_IID)        # Sangat Inovatif, Inovatif, Kurang Inovatif, Tidak Dapat Dinilai


def punya(obj: dict[str, Any], kolom: list[str]) -> None:
    """``obj`` harus memuat semua kolom yang dipakai antarmuka."""
    hilang = [x for x in kolom if x not in obj]
    assert not hilang, f"kolom hilang: {hilang}"


@dataclass
class Kontrak:
    dunia: Dunia
    op: Api                  # operator DINKES, Admin OPD
    biasa: Api               # operator DINKES yang BUKAN Admin OPD
    vr: Api                  # verifikator
    adm: Api                 # administrator
    inovasi_id: int


@pytest.fixture
async def kontrak(db: Any, klien: Any) -> Kontrak:
    """SIPADU (OPD DINKES, penerapan 2025) dengan 6 indikator SIPD berpilihan 3; SPD perangkat daerah DINKES
    dengan 5 indikator berpilihan 2; dan SPD pemda dengan 5 indikator berpilihan 2 -- semuanya berbukti tautan
    supaya skornya tidak nol. Periode 2027: pembagi minimal IID 14, minimal 6 urusan wajib pelayanan dasar."""
    dunia = await siapkan_dunia(db, window_buka=date(2027, 6, 1), window_tutup=date(2027, 8, 31))
    await buat_pengguna(db, "kon_opd", opd=dunia.opd["DINKES"], nama="Operator Dinkes", is_admin_opd=True)
    await buat_pengguna(db, "kon_biasa", opd=dunia.opd["DINKES"], nama="ASN Biasa")
    await buat_pengguna(db, "kon_verif", peran=k.VERIFIKATOR, opd=dunia.opd["BAPPERIDA"], nama="Verifikator")
    await buat_pengguna(db, "kon_admin", peran=k.ADMIN, nama="Administrator")
    op, biasa = await masuk(klien, "kon_opd"), await masuk(klien, "kon_biasa")
    vr, adm = await masuk(klien, "kon_verif"), await masuk(klien, "kon_admin")

    r = await op.post("/api/inovasi", {
        "nama": "SIPADU", "urusan": "Kesehatan", "tahapan": "penerapan", "tujuan": "x",
        "mulai_penerapan": "2025-03-01", "rancang_bangun": "kata " * 300,
        "nama_inisiator": "Tim Yankes", "asta_cita": "4", "pkpn_klaster": "kesehatan"})
    assert r.status_code == 201, r.text[:300]
    inovasi_id = r.json()["id"]
    for ind in dunia.sid[:6]:
        r = await op.put(f"/api/inovasi/{inovasi_id}/nilai/{ind.id}",
                         {"pilihan": 3, "catatan": "SK ada", "tautan": URL_BUKTI})
        assert r.status_code == 200, r.text[:300]
    for ind in dunia.spd_pd[:5]:
        r = await op.put(f"/api/spd-opd/{ind.id}", {"pilihan": 2, "tautan": URL_BUKTI})
        assert r.status_code == 200, r.text[:300]
    for ind in dunia.spd[:5]:
        r = await vr.put(f"/api/spd/{ind.id}", {"pilihan": 2, "tautan": URL_BUKTI})
        assert r.status_code == 200, r.text[:300]
    return Kontrak(dunia, op, biasa, vr, adm, inovasi_id)


async def test_profil_dan_antrean(kontrak: Kontrak) -> None:
    """App.tsx dan Masuk.tsx."""
    r = await kontrak.op.get("/api/auth/saya")
    assert r.status_code == 200
    profil = r.json()
    punya(profil, ["id", "username", "nama", "peran", "bisa_verifikasi", "is_admin_opd", "opd"])
    punya(profil["opd"], KOLOM_OPD)
    assert profil["peran"] == "operator"
    assert profil["nama"] == "Operator Dinkes"
    assert profil["bisa_verifikasi"] is False and profil["is_admin_opd"] is True
    # bendera Admin OPD menentukan menu Satuan Perangkat Daerah: operator biasa tidak memilikinya
    assert (await kontrak.biasa.get("/api/auth/saya")).json()["is_admin_opd"] is False

    assert (await kontrak.vr.get("/api/auth/saya")).json()["bisa_verifikasi"] is True
    assert (await kontrak.adm.get("/api/auth/saya")).json()["peran"] == "admin"
    # lencana antrean verifikasi
    assert (await kontrak.vr.get("/api/inovasi", status="diajukan")).status_code == 200


async def test_beranda_admin_dan_verifikator_memakai_iid_kabupaten(kontrak: Kontrak) -> None:
    """Beranda admin/verifikator: IID Kabupaten Rote Ndao, hitungan seluruh daerah, dan sebaran PD menurut
    kategori IIPD."""
    for api in (kontrak.vr, kontrak.adm):
        r = await api.get("/api/statistik/ringkasan")
        assert r.status_code == 200, r.text[:300]
        ringkasan = r.json()
        punya(ringkasan, [
            "tahun", "mode", "opd", "total_inovasi", "layak", "menunggu_verifikasi", "terverifikasi",
            "opd_terlibat", "opd_belum_lapor", "iid_klaim", "iid_terverifikasi", "iipd_klaim",
            "iipd_terverifikasi", "sebaran_kategori", "per_tahapan", "per_bentuk"])
        assert ringkasan["tahun"] == 2027 and ringkasan["mode"] == "iid"
        assert ringkasan["total_inovasi"] == 1 and ringkasan["opd_terlibat"] == 1
        punya(ringkasan["per_tahapan"][0], ["label", "jumlah"])
        punya(ringkasan["per_bentuk"][0], ["label", "jumlah"])
        # mode IID: tanpa PD terpilih; hanya IID yang dihitung, IIPD tidak
        assert ringkasan["opd"] is None
        assert ringkasan["iipd_klaim"] is None and ringkasan["iipd_terverifikasi"] is None
        punya(ringkasan["sebaran_kategori"][0], ["label", "jumlah"])
        assert [x["label"] for x in ringkasan["sebaran_kategori"]] == list(KATEGORI_IIPD)

    iid = (await kontrak.vr.get("/api/statistik/ringkasan")).json()["iid_klaim"]
    punya(iid, KOLOM_PROYEKSI_IID)
    assert iid["kategori"] in KATEGORI_IID
    # parameter juknis IID 2027: pembagi minimal 14, minimal 6 urusan wajib pelayanan dasar
    assert (iid["jumlah_inovasi"], iid["pembagi"], iid["pembagi_minimal"], iid["kursi_kosong"]) == (1, 14, 14, 13)
    assert (iid["skor_spd_maks"], iid["skor_sid_maks"], iid["skor_total_maks"]) == (63, 187, 250)
    assert iid["skor_jumlah_inovasi_maks"] == 76               # 187 = rata-rata kematangan (111) + Jumlah Inovasi
    # SPD pemda: 5 indikator pertama berpilihan 2 dan bukti tautan (nilai = bobot x 2)
    assert iid["skor_spd"] == pytest.approx(2 * sum(float(i.bobot) for i in kontrak.dunia.spd[:5]))
    assert iid["rata_kematangan"] == pytest.approx(36 / 14, abs=0.01)  # 6 indikator berbobot 3,2,2,2,1,2 x 3 = 36
    # satu urusan (Kesehatan) belum mencapai 6 urusan wajib: indikator Jumlah Inovasi tidak diberikan
    assert (iid["yandas_minimal"], iid["yandas_terpenuhi"], iid["yandas_kurang"]) == (6, 1, 5)
    assert iid["skor_jumlah_inovasi"] == 0 and iid["yandas_terisi"] == ["Kesehatan"]
    assert "Kesehatan" not in iid["yandas_kosong"] and len(iid["yandas_kosong"]) == 5
    assert (iid["bukan_penerapan"], iid["di_luar_jendela"]) == (0, 0)
    assert iid["jendela_umur"] == "1 Januari 2025 s.d. 31 Desember 2026"
    assert iid["indeks"] > 0 and iid["skor_total"] == pytest.approx(iid["skor_spd"] + iid["rata_kematangan"],
                                                                    abs=0.02)
    # belum diajukan -> belum ada yang terverifikasi (SPD pemda tak melalui verifikasi: skornya sama)
    terverifikasi = (await kontrak.vr.get("/api/statistik/ringkasan")).json()["iid_terverifikasi"]
    punya(terverifikasi, KOLOM_PROYEKSI_IID)
    assert terverifikasi["jumlah_inovasi"] == 0 and terverifikasi["rata_kematangan"] == 0
    assert terverifikasi["skor_spd"] == iid["skor_spd"]


async def test_beranda_admin_memilih_perangkat_daerah_memakai_iipd(kontrak: Kontrak) -> None:
    """Admin/verifikator yang memilih satu PD (``opd_id``) melihat IIPD PD itu, hitungannya dibatasi PD itu."""
    opd_id = kontrak.dunia.opd["DINKES"].id
    r = await kontrak.vr.get("/api/statistik/ringkasan", opd_id=opd_id)
    assert r.status_code == 200, r.text[:300]
    ringkasan = r.json()
    assert ringkasan["mode"] == "iipd"
    punya(ringkasan["opd"], KOLOM_OPD)
    assert ringkasan["opd"]["id"] == opd_id and ringkasan["total_inovasi"] == 1
    assert ringkasan["iid_klaim"] is None and ringkasan["iid_terverifikasi"] is None
    punya(ringkasan["iipd_klaim"], KOLOM_PROYEKSI)
    punya(ringkasan["iipd_terverifikasi"], KOLOM_PROYEKSI)
    assert ringkasan["sebaran_kategori"] == []
    # belum diajukan -> belum ada yang terverifikasi, tetapi klaimnya sudah terlihat
    klaim, terverifikasi = ringkasan["iipd_klaim"], ringkasan["iipd_terverifikasi"]
    assert klaim["kategori"] in KATEGORI_IIPD and terverifikasi["kategori"] in KATEGORI_IIPD
    assert klaim["indeks"] > 0 and terverifikasi["indeks"] == 0
    assert terverifikasi["jumlah_inovasi"] == 0 and terverifikasi["rata_skor_sipd"] == 0
    # PD lain yang belum melapor: IIPD-nya nol (tanpa SPD maupun inovasi)
    lain = (await kontrak.vr.get("/api/statistik/ringkasan", opd_id=kontrak.dunia.opd["DISTANPANGAN"].id)).json()
    assert lain["total_inovasi"] == 0 and lain["iipd_klaim"]["indeks"] == 0


async def test_beranda_operator_memakai_iipd_pd_sendiri(kontrak: Kontrak) -> None:
    """Beranda operator: IIPD Perangkat Daerah-nya sendiri, dari SPD dan inovasi tahap Penerapan -- juga bagi
    operator yang bukan Admin OPD (ia tetap melihat skornya, tetapi tak boleh mengisi SPD)."""
    for api in (kontrak.op, kontrak.biasa):
        r = await api.get("/api/statistik/ringkasan")
        assert r.status_code == 200, r.text[:300]
        ringkasan = r.json()
        assert ringkasan["mode"] == "iipd" and ringkasan["iid_klaim"] is None
        punya(ringkasan["opd"], KOLOM_OPD)
        assert ringkasan["opd"]["kode"] == "DINKES"
        p = ringkasan["iipd_klaim"]
        punya(p, KOLOM_PROYEKSI)
        assert p["kategori"] in KATEGORI_IIPD
        assert p["jumlah_inovasi"] == 1 and p["skor_jumlah_inovasi"] == pytest.approx(7.6)
        assert (p["pembagi"], p["pembagi_minimal"], p["kursi_kosong"]) == (2, 2, 1)   # MAKS(2, n) dengan n = 1
        assert p["nilai_spd"] == 10 and p["nilai_spd_maks"] == 24          # 5 indikator SPD x 2, berbukti tautan
        assert p["skor_spd"] == pytest.approx(41.67)
        assert p["rata_skor_sipd"] == pytest.approx(18.0)                  # 36 (6 indikator x 3) dibagi MAKS(2, 1)
        assert p["skor_sipd_mentah"] == pytest.approx(25.6)                # 18 + 7,6 (satu inovasi Penerapan)
        assert p["skor_sipd"] == pytest.approx(13.69, abs=0.01)            # 25,6 / 187 x 100
        # batang komposisi: dua kontribusi (25,2% SPD + 74,8% SIPD) sama dengan IIPD, tidak lebih dari 100
        lebar = float(p["kontribusi_spd"]) + float(p["kontribusi_sipd"])
        assert 0 < lebar <= 100 and abs(lebar - float(p["indeks"])) < 0.02, (lebar, p["indeks"])
        assert p["indeks"] == pytest.approx(20.74, abs=0.01)               # 0,252 x 41,67 + 0,748 x 13,69
        assert p["kategori"] == "Kurang Inovatif"                           # 20,74: di atas 20, sampai 40
        assert (p["bobot_spd"], p["bobot_sipd"]) == (pytest.approx(25.2), pytest.approx(74.8))
        assert ringkasan["iipd_terverifikasi"]["indeks"] == 0               # belum ada yang diverifikasi
        assert ringkasan["sebaran_kategori"] == []


async def test_daftar_inovasi(kontrak: Kontrak) -> None:
    """DaftarInovasi.tsx."""
    r = await kontrak.op.get("/api/inovasi")
    assert r.status_code == 200
    daftar = r.json()
    assert len(daftar) == 1
    punya(daftar[0], [
        "id", "nama", "opd", "tahapan", "jenis", "bentuk", "urusan", "status", "skor_klaim",
        "skor_terverifikasi", "persen_terverifikasi", "klasifikasi_kematangan", "layak", "layak_iid",
        "diperbarui_pada"])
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
        "bisa_diubah", "masalah_kelayakan", "masalah_umur", "layak_iid", "wajib_belum_terisi",
        "catatan_verifikasi", "bukti",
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
        "parameter_2", "parameter_3", "panduan", "pilihan", "basis_ukur", "skor", "skor_maks", "catatan",
        "tautan", "nomor_dokumen", "tanggal_dokumen", "berkas", "verifikasi", "catatan_verifikator",
        "diperbarui_pada"])
    assert isinstance(bukti[0]["berkas"], list)
    assert len(bukti) == 20
    assert all(float(b["bobot"]) > 0 for b in bukti)
    assert all(abs(float(b["skor_maks"]) - float(b["bobot"]) * 3) < 0.01 for b in bukti)
    assert [b["nomor"] for b in bukti] == list(range(1, 21))
    assert {b["nomor"] for b in bukti if b["wajib"]} == {1, 2, 17, 18, 20}, "indikator wajib untuk ditandai"
    assert all(b["panduan"] for b in bukti)                  # data/bukti dukung yang diminta juknis
    assert all(b["verifikasi"] in ("menunggu", "diterima", "ditolak") for b in bukti)
    assert isinstance(d["masalah_kelayakan"], list) and isinstance(d["masalah_umur"], list)
    assert d["masalah_umur"] == []                           # penerapan 2025: dalam jendela umur IID 2027
    assert all(isinstance(x, str) for x in d["wajib_belum_terisi"])
    # 6 indikator terisi berbukti tautan: skor = bobot x 3
    terisi = [b for b in bukti if b["pilihan"] == 3]
    assert len(terisi) == 6
    assert all(float(b["skor"]) == pytest.approx(float(b["bobot"]) * 3) for b in terisi)
    assert all(float(b["skor"]) == 0 for b in bukti if b["pilihan"] == 0)

    # ruas "lontar" memerlukan bobot yang benar-benar berbeda; ruas Video paling lebar
    bobot = {float(b["bobot"]) for b in bukti}
    assert len(bobot) >= 4, sorted(bobot)
    video = next(b for b in bukti if b["nomor"] == 20)
    assert float(video["bobot"]) == max(bobot)


async def test_indikator_spd_pemda(kontrak: Kontrak) -> None:
    """SPDView.tsx (admin/verifikator): isian Satuan Pemerintah Daerah tingkat kabupaten -- 15 indikator
    (20 baris), nilai 0-3, bukti PDF atau tautan -- untuk IID."""
    for api in (kontrak.vr, kontrak.adm):
        r = await api.get("/api/spd")
        assert r.status_code == 200, r.text[:200]
        s = r.json()
        assert isinstance(s, list) and len(s) == 20
        punya(s[0], KOLOM_ISIAN_SPD_PEMDA)
        assert isinstance(s[0]["berkas"], list)
        assert all(float(b["skor_maks"]) == pytest.approx(float(b["bobot"]) * 3) for b in s)
        assert sum(float(b["bobot"]) for b in s) == pytest.approx(21)             # x 3 = skor maksimal 63
        assert sum(1 for b in s if b["wajib"]) == 13                                # baris bermandatori IID
        terisi = [b for b in s if b["pilihan"] == 2]
        assert len(terisi) == 5
        assert all(float(b["skor"]) == pytest.approx(float(b["bobot"]) * 2) for b in terisi)

    # hanya admin/verifikator yang mengisinya; skala 0-3; operator (Admin OPD sekalipun) ditolak
    ind = kontrak.dunia.spd[0]
    assert (await kontrak.adm.put(f"/api/spd/{ind.id}", {"pilihan": 3, "tautan": URL_BUKTI})).status_code == 200
    assert (await kontrak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 4})).status_code == 400
    for api in (kontrak.op, kontrak.biasa):
        assert (await api.get("/api/spd")).status_code == 403
        assert (await api.put(f"/api/spd/{ind.id}", {"pilihan": 1})).status_code == 403
    # indikator Satuan Perangkat Daerah bukan bagian isian pemda, dan sebaliknya
    assert (await kontrak.vr.put(f"/api/spd/{kontrak.dunia.spd_pd[0].id}", {"pilihan": 1})).status_code == 404
    assert (await kontrak.vr.put(f"/api/spd-opd/{ind.id}?opd_id={kontrak.dunia.opd['DINKES'].id}",
                                 {"pilihan": 1})).status_code == 404


async def test_indikator_spd_perangkat_daerah(kontrak: Kontrak) -> None:
    """SPDPerangkatDaerahView.tsx: isian Satuan Perangkat Daerah per PD (6 indikator, nilai 0-4), hanya untuk
    operator Admin OPD (admin/verifikator memilih PD lewat ``opd_id``)."""
    r = await kontrak.op.get("/api/spd-opd")
    assert r.status_code == 200
    data = r.json()
    punya(data, [
        "tahun", "opd", "indikator", "jumlah_nilai_klaim", "jumlah_nilai_terverifikasi", "jumlah_nilai_maks",
        "skor_spd_klaim", "skor_spd_terverifikasi"])
    punya(data["opd"], KOLOM_OPD)
    assert data["tahun"] == 2027 and data["opd"]["kode"] == "DINKES"
    s = data["indikator"]
    punya(s[0], KOLOM_ISIAN_SPD_PD)
    assert isinstance(s[0]["berkas"], list)
    assert [b["nomor"] for b in s] == [1, 2, 3, 4, 5, 6]
    assert len({b["variabel"] for b in s}) == 1
    assert all(b["parameter_0"] and b["parameter_4"] and b["panduan"] for b in s)      # uraian skor 0-4
    assert all(float(b["skor_maks"]) == pytest.approx(float(b["bobot"]) * 4) for b in s)
    terisi = [b for b in s if b["pilihan"] == 2]
    assert len(terisi) == 5
    assert all(float(b["skor"]) == pytest.approx(float(b["bobot"]) * 2) for b in terisi)
    assert all(b["verifikasi"] == "menunggu" for b in s)
    assert (data["jumlah_nilai_klaim"], data["jumlah_nilai_terverifikasi"], data["jumlah_nilai_maks"]) == (10, 0, 24)
    assert data["skor_spd_klaim"] == pytest.approx(41.67) and data["skor_spd_terverifikasi"] == 0

    # gerbang Admin OPD: operator biasa (tanpa bendera) ditolak di sisi server, bukan hanya disembunyikan
    ind = kontrak.dunia.spd_pd[0]
    assert (await kontrak.biasa.get("/api/spd-opd")).status_code == 403
    assert (await kontrak.biasa.put(f"/api/spd-opd/{ind.id}", {"pilihan": 1})).status_code == 403
    assert (await kontrak.op.put(f"/api/spd-opd/{ind.id}", {"pilihan": 5})).status_code == 400   # skala 0-4

    # verifikator memilih Perangkat Daerah lewat ``opd_id``; tanpa itu tidak tahu PD mana yang dimaksud
    opd_id = kontrak.dunia.opd["DINKES"].id
    assert (await kontrak.vr.get("/api/spd-opd")).status_code == 400
    sama = (await kontrak.vr.get("/api/spd-opd", opd_id=opd_id)).json()
    assert [b["pilihan"] for b in sama["indikator"]] == [b["pilihan"] for b in s]
    # Admin OPD hanya boleh PD-nya sendiri
    assert (await kontrak.op.get("/api/spd-opd", opd_id=kontrak.dunia.opd["DISTANPANGAN"].id)).status_code == 403
    assert (await kontrak.vr.post(f"/api/spd-opd/{ind.id}/verifikasi?opd_id={opd_id}",
                                  {"keputusan": "diterima"})).status_code == 200
    assert (await kontrak.op.post(f"/api/spd-opd/{ind.id}/verifikasi",
                                  {"keputusan": "diterima"})).status_code == 403


async def test_rekap_opd(kontrak: Kontrak) -> None:
    """RekapOPDView.tsx: IIPD tiap Perangkat Daerah."""
    r = await kontrak.vr.get("/api/statistik/opd")
    assert r.status_code == 200
    rekap = r.json()
    punya(rekap[0], [
        "opd", "jumlah", "penerapan", "terverifikasi", "layak", "skor_spd_klaim", "skor_spd_terverifikasi",
        "skor_sipd_klaim", "skor_sipd_terverifikasi", "iipd_klaim", "iipd_terverifikasi", "kategori_klaim",
        "kategori_terverifikasi"])
    punya(rekap[0]["opd"], KOLOM_OPD)
    assert rekap[0]["opd"]["kode"] == "DINKES"        # IIPD tertinggi (klaim) paling dulu
    assert rekap[0]["jumlah"] == 1 and rekap[0]["penerapan"] == 1
    assert rekap[0]["iipd_klaim"] > 0 and rekap[0]["iipd_terverifikasi"] == 0
    assert all(r["kategori_klaim"] in KATEGORI_IIPD and r["kategori_terverifikasi"] in KATEGORI_IIPD
               for r in rekap)
    assert len(rekap) == len(kontrak.dunia.opd)       # semua Perangkat Daerah aktif, juga yang belum melapor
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
    assert len(indikator) == 46                             # 20 SPD pemda + 6 SPD perangkat daerah + 20 SIPD
    punya(indikator[0], [
        "id", "aspek", "kode", "nomor", "variabel", "nama", "bobot", "wajib", "parameter_0", "parameter_1",
        "parameter_2", "parameter_3", "parameter_4", "panduan"])
    assert {b["aspek"] for b in indikator} == {"spd", "spd_pd", "sid"}
    assert {a: sum(1 for b in indikator if b["aspek"] == a) for a in ("spd", "spd_pd", "sid")} == {
        "spd": 20, "spd_pd": 6, "sid": 20}
    assert len((await kontrak.op.get("/api/indikator", periode_id=kontrak.dunia.periode.id)).json()) == 46

    # tanpa masuk, tidak ada data acuan yang terbuka
    anonim = Api(kontrak.op.klien)
    for jalur in ("/api/opd", "/api/periode", "/api/indikator", "/api/spd", "/api/spd-opd", "/api/inovasi"):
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
