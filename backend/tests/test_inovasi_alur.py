"""Alur inovasi lewat API (port ``uji_alur.py``): pembuatan, kelayakan, pengisian indikator SID, bukti
(berkas dan tautan), pengajuan, verifikasi, dan keterikatan verifikasi pada bukti yang diperiksa.

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini
dilewati.
"""
from typing import Any

import pytest

from app import iga
from app import konstanta as k
from app.config import MAKS_UKURAN_BERKAS, Settings
from tests.fabrik import (
    INOVASI_LAYAK, URL_BUKTI, Api, Dunia, Pihak, berkas_tersimpan, bukti_sid, buat_inovasi, hitung,
    inovasi_lengkap, isi_pilihan_sid, unggah_semua_sid, unggah_sid, verifikasi_semua_sid)

NAMA_SIPADU = "SIPADU — Pendaftaran Pasien Daring"
DASAR: dict[str, Any] = {**INOVASI_LAYAK, "nama": "SIPADU", "urusan": "Kesehatan"}


def jalur_nilai(inovasi_id: int, indikator_id: int) -> str:
    return f"/api/inovasi/{inovasi_id}/nilai/{indikator_id}"


async def detail(api: Api, inovasi_id: int) -> dict[str, Any]:
    r = await api.get(f"/api/inovasi/{inovasi_id}")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return dict(r.json())


@pytest.fixture
async def sipadu(pihak: Pihak) -> int:
    """SIPADU milik DINKES: data inovasinya lolos kelayakan, tetapi belum ada pilihan indikator."""
    return await buat_inovasi(
        pihak.op, NAMA_SIPADU, "Kesehatan", jenis="digital", bentuk="pelayanan_publik",
        tujuan="Memangkas antrean di puskesmas.", mulai_penerapan="2025-03-01")


# ------------------------------------------------------------------ membuat dan mengubah

async def test_inovasi_baru_terbentuk_dengan_20_baris_sid(pihak: Pihak) -> None:
    r = await pihak.op.post("/api/inovasi", {
        "nama": NAMA_SIPADU, "tahapan": "penerapan", "jenis": "digital", "bentuk": "pelayanan_publik",
        "urusan": "Kesehatan", "tujuan": "Memangkas antrean di puskesmas.", "mulai_penerapan": "2025-03-01"})
    assert r.status_code == 201, r.text[:200]
    inv = r.json()
    assert inv["status"] == "draft" and inv["opd"]["kode"] == "DINKES"
    assert len(inv["bukti"]) == 20
    assert inv["skor_klaim"] == 0
    assert len(inv["wajib_belum_terisi"]) == 5                  # indikator 1, 2, 17, 18, dan 20
    assert {b["nomor"] for b in inv["bukti"] if b["wajib"]} == {1, 2, 17, 18, 20}
    assert inv["bisa_diubah"] is True
    assert any("300" in m for m in inv["masalah_kelayakan"]), inv["masalah_kelayakan"]   # rancang bangun
    assert inv["layak"] is False


async def test_opd_pelaksana_ditentukan_oleh_akun(dunia: Dunia, pihak: Pihak) -> None:
    distan = dunia.opd["DISTANPANGAN"].id
    r = await pihak.op.post("/api/inovasi", {"nama": "A", "opd_id": distan})   # operator: opd_id diabaikan
    assert r.status_code == 201 and r.json()["opd"]["kode"] == "DINKES"

    assert (await pihak.vr.post("/api/inovasi", {"nama": "B"})).status_code == 400            # OPD wajib disebut
    assert (await pihak.vr.post("/api/inovasi", {"nama": "B", "opd_id": 999999})).status_code == 400
    r = await pihak.vr.post("/api/inovasi", {"nama": "B", "opd_id": distan})
    assert r.status_code == 201 and r.json()["opd"]["kode"] == "DISTANPANGAN"


async def test_verifikator_memindahkan_inovasi_antar_opd(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    path = f"/api/inovasi/{sipadu}"
    distan = dunia.opd["DISTANPANGAN"].id
    r = await pihak.op.put(path, {**DASAR, "opd_id": distan})           # operator tidak bisa memindahkan
    assert r.status_code == 200 and r.json()["opd"]["kode"] == "DINKES"

    assert (await pihak.vr.put(path, {**DASAR, "opd_id": 999999})).status_code == 400
    assert (await detail(pihak.vr, sipadu))["opd"]["kode"] == "DINKES"
    r = await pihak.vr.put(path, {**DASAR, "opd_id": distan})
    assert r.status_code == 200 and r.json()["opd"]["kode"] == "DISTANPANGAN"
    assert (await pihak.op.get(path)).status_code == 404                # sudah bukan milik DINKES
    assert (await pihak.op2.get(path)).status_code == 200


@pytest.mark.parametrize("isian, potongan_pesan", [
    ({"mulai_penerapan": "2027-01-01"}, "31 Desember 2026"),
    ({"mulai_penerapan": "2021-05-01"}, "sebelum 2025"),
    ({"mulai_penerapan": "2021-05-01", "pengembangan_terbaru": "2027-02-01"}, "2025 sampai 2026"),
    ({"mulai_penerapan": None}, "belum diisi"),
])
async def test_syarat_umur_inovasi_hanya_berlaku_untuk_iid(pihak: Pihak, sipadu: int, isian: dict[str, Any],
                                                          potongan_pesan: str) -> None:
    """Juknis IIPD tidak mengenal syarat umur inovasi: pelanggarannya tidak masuk ``masalah_kelayakan`` dan tidak
    mengubah ``layak`` (syarat IIPD). Ia hanya tercatat di ``masalah_umur`` dan menggugurkan ``layak_iid``."""
    dasar = await detail(pihak.op, sipadu)
    r = await pihak.op.put(f"/api/inovasi/{sipadu}", {**DASAR, **isian})
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    assert any(potongan_pesan in m for m in data["masalah_umur"]), data["masalah_umur"]
    assert data["masalah_kelayakan"] == []                                  # 300 kata terpenuhi: tak ada masalah IIPD
    assert data["layak"] == dasar["layak"] and data["layak"] == (not data["wajib_belum_terisi"])
    assert data["layak_iid"] is False


@pytest.mark.parametrize("isian", [
    {"mulai_penerapan": "2025-03-01"},
    {"mulai_penerapan": "2025-01-01"},                                           # batas awal jendela
    {"mulai_penerapan": "2026-12-31"},                                           # batas akhir jendela
    {"mulai_penerapan": "2021-05-01", "pengembangan_terbaru": "2026-02-01"},     # lama, tapi dikembangkan
])
async def test_syarat_umur_inovasi_terpenuhi(pihak: Pihak, sipadu: int, isian: dict[str, Any]) -> None:
    r = await pihak.op.put(f"/api/inovasi/{sipadu}", {**DASAR, **isian})
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    assert data["masalah_kelayakan"] == [] and data["masalah_umur"] == []
    assert data["layak_iid"] == data["layak"]                                   # tak ada syarat tambahan IID yang gugur


async def test_inovasi_lama_tetap_layak_iipd_tetapi_tak_layak_iid(dunia: Dunia, pihak: Pihak) -> None:
    """Inovasi yang diterapkan sejak 2021 (tanpa pengembangan terbaru) tetap dinilai pada IIPD, tetapi tak masuk
    IID 2027: syarat umur hanya milik juknis IID."""
    inovasi_id = await inovasi_lengkap(pihak, dunia, "Inovasi Lama")
    r = await pihak.vr.put(f"/api/inovasi/{inovasi_id}", {**DASAR, "nama": "Inovasi Lama",
                                                         "mulai_penerapan": "2021-05-01"})
    assert r.status_code == 200, r.text[:200]
    for api in (pihak.op, pihak.vr):                                   # sama bagi operator maupun verifikator
        data = await detail(api, inovasi_id)
        assert data["layak"] is True and data["layak_iid"] is False
        assert data["masalah_kelayakan"] == [] and any("sebelum 2025" in m for m in data["masalah_umur"])
        ringkas = next(i for i in (await api.get("/api/inovasi")).json() if i["id"] == inovasi_id)
        assert ringkas["layak"] is True and ringkas["layak_iid"] is False
        assert ringkas["skor_terverifikasi"] == 111                    # nilainya tetap dihitung


async def test_rancang_bangun_minimal_300_kata(pihak: Pihak, sipadu: int) -> None:
    r = await pihak.op.put(f"/api/inovasi/{sipadu}", {**DASAR, "rancang_bangun": "kata " * 299})
    assert any("299" in m and "300" in m for m in r.json()["masalah_kelayakan"]), r.json()["masalah_kelayakan"]
    r = await pihak.op.put(f"/api/inovasi/{sipadu}", {**DASAR, "rancang_bangun": "kata " * 300})
    assert r.json()["masalah_kelayakan"] == []


async def test_saringan_dan_pencarian_daftar(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    await buat_inovasi(pihak.op2, "Lumbung Pangan Desa", "Pangan", tahapan="uji_coba")
    semua = (await pihak.vr.get("/api/inovasi")).json()
    assert {i["nama"] for i in semua} == {NAMA_SIPADU, "Lumbung Pangan Desa"}

    def nama(daftar: list[dict[str, Any]]) -> list[str]:
        return [i["nama"] for i in daftar]

    assert nama((await pihak.vr.get("/api/inovasi", opd_id=dunia.opd["DINKES"].id)).json()) == [NAMA_SIPADU]
    assert nama((await pihak.vr.get("/api/inovasi", tahapan="uji_coba")).json()) == ["Lumbung Pangan Desa"]
    assert nama((await pihak.vr.get("/api/inovasi", q="lumbung")).json()) == ["Lumbung Pangan Desa"]
    assert nama((await pihak.vr.get("/api/inovasi", q=dunia.opd["DINKES"].nama)).json()) == [NAMA_SIPADU]  # nama OPD
    assert (await pihak.vr.get("/api/inovasi", q="%")).json() == []      # karakter LIKE dicari apa adanya
    assert (await pihak.vr.get("/api/inovasi", q="_")).json() == []
    assert (await pihak.vr.get("/api/inovasi", periode_id=dunia.periode.id + 1)).json() == []
    assert nama((await pihak.vr.get("/api/inovasi", periode_id=dunia.periode.id)).json()).count(NAMA_SIPADU) == 1


# ------------------------------------------------------------------ mengisi indikator dan bukti

@pytest.mark.parametrize("pilihan", [-1, 4, 5])
async def test_pilihan_di_luar_rentang_ditolak(dunia: Dunia, pihak: Pihak, sipadu: int, pilihan: int) -> None:
    r = await pihak.op.put(jalur_nilai(sipadu, dunia.sid[0].id), {"pilihan": pilihan})
    assert r.status_code == 400
    assert (await bukti_sid(pihak.op, sipadu, dunia.sid[0].id))["pilihan"] == 0


async def test_indikator_spd_tidak_bisa_diisi_lewat_inovasi(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    assert (await pihak.op.put(jalur_nilai(sipadu, dunia.spd[0].id), {"pilihan": 1})).status_code == 404
    assert (await pihak.op.put(jalur_nilai(sipadu, 999999), {"pilihan": 1})).status_code == 404


async def test_pilihan_tanpa_bukti_belum_bernilai(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    await isi_pilihan_sid(pihak.op, sipadu, dunia.sid)
    d = await detail(pihak.op, sipadu)
    assert d["skor_klaim"] == 0.0                       # parameter terisi, tetapi belum ada berkas
    assert d["wajib_belum_terisi"] == []
    assert d["masalah_kelayakan"] == []
    assert d["layak"] is True                           # layak = kelengkapan data, bukan keberadaan berkas


async def test_tautan_membuka_skor_tanpa_berkas(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    ind = dunia.sid[1]
    await isi_pilihan_sid(pihak.op, sipadu, dunia.sid)
    r = await pihak.op.put(jalur_nilai(sipadu, ind.id),
                           {"pilihan": 3, "catatan": "SK terlampir", "tautan": URL_BUKTI})
    assert r.status_code == 200, r.text[:200]
    baris = r.json()
    assert baris["skor"] == pytest.approx(baris["bobot"] * 3)
    assert baris["berkas"] == []                        # murni tautan, tidak ada berkas tersimpan
    assert (await detail(pihak.op, sipadu))["skor_klaim"] == pytest.approx(baris["skor"])


async def test_seluruh_berkas_membuka_skor_sempurna(cfg: Settings, dunia: Dunia, pihak: Pihak,
                                                    sipadu: int) -> None:
    await isi_pilihan_sid(pihak.op, sipadu, dunia.sid)
    await unggah_semua_sid(pihak.op, sipadu, dunia.sid)
    d = await detail(pihak.op, sipadu)
    assert d["skor_klaim"] == pytest.approx(111.0)
    assert d["skor_terverifikasi"] == 0                 # belum ada yang diperiksa verifikator
    assert d["klasifikasi_kematangan"] == "hijau"
    assert len(berkas_tersimpan(cfg)) == 20
    video = next(b for b in d["bukti"] if b["nomor"] == 20)         # Video inovasi daerah
    assert video["bobot"] == 4.0 and video["skor_maks"] == 12.0


async def test_indikator_kemanfaatan_memakai_basis_ukur_alternatif(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    ind = dunia.indikator_sid(k.NOMOR_KEMANFAATAN)
    path = jalur_nilai(sipadu, ind.id)
    assert (await pihak.op.put(path, {"pilihan": 1})).status_code == 400                   # basis wajib dipilih
    assert (await pihak.op.put(path, {"pilihan": 1, "basis_ukur": "z"})).status_code == 400
    assert (await pihak.op.put(path, {"pilihan": 0})).status_code == 200                   # mengosongkan boleh

    r = await pihak.op.put(path, {"pilihan": 1, "basis_ukur": "c"})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["parameter_1"] == "Efisiensi belanja sebesar 0,01% - 10,00%"

    r = await pihak.op.put(path, {"pilihan": 2, "basis_ukur": "e", "tautan": URL_BUKTI})
    baris = r.json()
    assert baris["parameter_2"] == "Jumlah produk dihasilkan/diperjualbelikan 101-200 barang"
    assert "Efisiensi belanja" not in baris["parameter_1"]        # basis lama tidak lagi muncul
    assert baris["skor"] == pytest.approx(baris["bobot"] * 2)     # bobot x pilihan, terlepas dari basis

    tersimpan = await bukti_sid(pihak.op, sipadu, ind.id)
    assert tersimpan["basis_ukur"] == "e"
    assert tersimpan["parameter_2"] == baris["parameter_2"]


async def test_banyak_berkas_pada_satu_indikator(cfg: Settings, dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    ind = dunia.sid[0]
    path = jalur_nilai(sipadu, ind.id)
    await isi_pilihan_sid(pihak.op, sipadu, [ind])
    for nama in ("sid-satu.pdf", "sid-dua.pdf"):
        r = await pihak.op.unggah(f"{path}/berkas", nama, f"isi {nama}".encode())
        assert r.status_code == 200, r.text[:200]
    bukti = await bukti_sid(pihak.op, sipadu, ind.id)
    assert {b["nama_asli"] for b in bukti["berkas"]} == {"sid-satu.pdf", "sid-dua.pdf"}   # tidak saling menimpa
    assert len(berkas_tersimpan(cfg)) == 2

    pertama, kedua = (b["id"] for b in bukti["berkas"])
    assert (await pihak.op2.hapus(f"{path}/berkas/{pertama}")).status_code == 404          # OPD lain tak melihatnya
    assert len(berkas_tersimpan(cfg)) == 2
    r = await pihak.op.hapus(f"{path}/berkas/{pertama}")
    assert r.status_code == 200, r.text[:200]
    bukti = await bukti_sid(pihak.op, sipadu, ind.id)
    assert [b["id"] for b in bukti["berkas"]] == [kedua]
    assert bukti["skor"] == pytest.approx(bukti["bobot"] * 3)     # tetap terhitung: masih ada berkas lain
    assert len(berkas_tersimpan(cfg)) == 1

    assert (await pihak.op.hapus(f"{path}/berkas/{pertama}")).status_code == 404           # sudah terhapus
    assert (await pihak.op.hapus(f"{path}/berkas/{kedua}")).status_code == 200
    bukti = await bukti_sid(pihak.op, sipadu, ind.id)
    assert bukti["berkas"] == [] and bukti["skor"] == 0
    assert berkas_tersimpan(cfg) == []


@pytest.mark.parametrize("nomor, nama, tipe, status", [
    (1, "bukan-pdf.jpg", "image/jpeg", 415),             # indikator biasa: hanya PDF
    (1, "dokumen.pdf", "application/pdf", 200),
    (10, "foto-sosialisasi.jpg", "image/jpeg", 200),     # 4, 10-12, 14, 15 dan 18: PDF atau gambar
    (10, "dokumen.pdf", "application/pdf", 200),
    (10, "video.mp4", "video/mp4", 415),
    (15, "layanan.png", "image/png", 200),
    (18, "grafik.jpeg", "image/jpeg", 200),
    (20, "bukan-video.pdf", "application/pdf", 415),     # 20 (video inovasi daerah): hanya video
    (20, "dokumentasi.mov", "video/quicktime", 200),
    (20, "klip.mp4", "video/mp4", 200),
])
async def test_ekstensi_berkas_dibatasi_per_indikator(
        cfg: Settings, dunia: Dunia, pihak: Pihak, sipadu: int, nomor: int, nama: str, tipe: str,
        status: int) -> None:
    ind = dunia.indikator_sid(nomor)
    r = await pihak.op.unggah(f"{jalur_nilai(sipadu, ind.id)}/berkas", nama, b"isi", tipe)
    assert r.status_code == status, r.text[:200]
    assert len(berkas_tersimpan(cfg)) == (1 if status == 200 else 0)


async def test_ekstensi_tiap_indikator_mengikuti_katalog(
        cfg: Settings, dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    """Untuk ke-20 indikator: ekstensi di luar daftar ``iga.ekstensi_sid_diizinkan`` ditolak (415), dan satu
    ekstensi di dalamnya diterima -- PDF untuk indikator biasa, gambar untuk 4, 10-12, 14, 15 dan 18, video
    untuk 20."""
    for ind in dunia.sid:
        diizinkan = iga.ekstensi_sid_diizinkan(ind.nomor)
        asing = "exe" if "exe" not in diizinkan else "bin"
        r = await pihak.op.unggah(f"{jalur_nilai(sipadu, ind.id)}/berkas", f"x.{asing}", b"isi",
                                  "application/octet-stream")
        assert r.status_code == 415, (ind.nomor, r.status_code)
        r = await pihak.op.unggah(f"{jalur_nilai(sipadu, ind.id)}/berkas", f"x.{diizinkan[0]}", b"isi",
                                  "application/octet-stream")
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])
    assert len(berkas_tersimpan(cfg)) == 20
    sebagai = {i.nomor: iga.ekstensi_sid_diizinkan(i.nomor) for i in dunia.sid}
    assert [n for n, e in sebagai.items() if e is iga.EKSTENSI_SID_VIDEO] == [20]
    assert [n for n, e in sebagai.items() if e is iga.EKSTENSI_SID_GAMBAR] == [4, 10, 11, 12, 14, 15, 18]


async def test_batas_ukuran_berkas_sid(cfg: Settings, dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    path =f"{jalur_nilai(sipadu, dunia.sid[0].id)}/berkas"
    assert (await pihak.op.unggah(path, "pas.pdf", b"x" * MAKS_UKURAN_BERKAS)).status_code == 200
    r = await pihak.op.unggah(path, "lebih.pdf", b"x" * (MAKS_UKURAN_BERKAS + 1))
    assert r.status_code == 413 and "1 MB" in r.json()["detail"]
    assert len(berkas_tersimpan(cfg)) == 1


# ------------------------------------------------------------------ hak akses

async def test_isolasi_antar_opd(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    path = f"/api/inovasi/{sipadu}"
    nilai = jalur_nilai(sipadu, dunia.sid[0].id)
    assert (await pihak.op2.get(path)).status_code == 404
    assert (await pihak.op2.put(path, DASAR)).status_code == 404
    assert (await pihak.op2.hapus(path)).status_code == 404
    assert (await pihak.op2.post(f"{path}/ajukan")).status_code == 404
    assert (await pihak.op2.put(nilai, {"pilihan": 1})).status_code == 404
    assert (await pihak.op2.unggah(f"{nilai}/berkas", "x.pdf")).status_code == 404
    assert (await pihak.op2.get("/api/inovasi")).json() == []
    assert len((await pihak.vr.get("/api/inovasi")).json()) == 1          # verifikator melihat semua OPD
    assert (await detail(pihak.op, sipadu))["status"] == "draft"          # tidak ada yang berubah


async def test_operator_tidak_bisa_memverifikasi(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    await pihak.op.post(f"/api/inovasi/{sipadu}/ajukan")
    nilai = jalur_nilai(sipadu, dunia.sid[0].id)
    assert (await pihak.op.post(f"{nilai}/verifikasi", {"keputusan": "diterima"})).status_code == 403
    assert (await pihak.op.post(f"/api/inovasi/{sipadu}/verifikasi", {"keputusan": "terima"})).status_code == 403
    assert (await detail(pihak.vr, sipadu))["status"] == "diajukan"


async def test_tanpa_login_semua_endpoint_inovasi_menolak(dunia: Dunia, klien: Any, sipadu: int) -> None:
    anonim = Api(klien)
    path = f"/api/inovasi/{sipadu}"
    nilai = jalur_nilai(sipadu, dunia.sid[0].id)
    for r in (
        await anonim.get("/api/inovasi"), await anonim.post("/api/inovasi", {"nama": "x"}),
        await anonim.get(path), await anonim.put(path, DASAR), await anonim.hapus(path),
        await anonim.post(f"{path}/ajukan"), await anonim.post(f"{path}/verifikasi", {"keputusan": "terima"}),
        await anonim.put(nilai, {"pilihan": 1}), await anonim.unggah(f"{nilai}/berkas", "x.pdf"),
        await anonim.hapus(f"{nilai}/berkas/1"), await anonim.post(f"{nilai}/verifikasi", {"keputusan": "diterima"}),
        await anonim.post("/api/inovasi/ekspor", {"ids": [sipadu]}),
    ):
        assert r.status_code == 401, (r.request.method, r.request.url.path, r.status_code)


# ------------------------------------------------------------------ pengajuan dan verifikasi

async def test_pengajuan_wajib_mengisi_tujuan(pihak: Pihak) -> None:
    r = await pihak.op.post("/api/inovasi", {"nama": "Tanpa tujuan"})
    inovasi_id = r.json()["id"]
    r = await pihak.op.post(f"/api/inovasi/{inovasi_id}/ajukan")
    assert r.status_code == 400
    assert (await detail(pihak.op, inovasi_id))["status"] == "draft"


async def test_pengajuan_mengunci_inovasi_bagi_operator(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    path = f"/api/inovasi/{sipadu}"
    nilai = jalur_nilai(sipadu, dunia.sid[0].id)
    r = await pihak.op.post(f"{path}/ajukan")
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] == "diajukan" and r.json()["diajukan_pada"] is not None
    assert r.json()["bisa_diubah"] is False

    # terkunci selama menunggu verifikasi
    assert (await pihak.op.put(nilai, {"pilihan": 1})).status_code == 409
    assert (await pihak.op.put(path, DASAR)).status_code == 409
    assert (await pihak.op.unggah(f"{nilai}/berkas", "x.pdf")).status_code == 409
    assert (await pihak.op.hapus(path)).status_code == 409
    assert (await pihak.op.post(f"{path}/ajukan")).status_code == 409
    assert (await pihak.vr.get("/api/inovasi", status="diajukan")).json()[0]["id"] == sipadu

    # verifikator tetap boleh mengubah
    assert (await pihak.vr.put(nilai, {"pilihan": 1})).status_code == 200
    assert (await detail(pihak.vr, sipadu))["bisa_diubah"] is True


async def test_revisi_lalu_terima(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    path = f"/api/inovasi/{sipadu}"
    nilai = jalur_nilai(sipadu, dunia.sid[0].id)
    await pihak.op.post(f"{path}/ajukan")

    # keputusan tak dikenal dan revisi tanpa catatan ditolak, status tidak berubah
    assert (await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "setuju"})).status_code == 400
    assert (await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "revisi", "catatan": ""})).status_code == 400
    assert (await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "revisi", "catatan": "  "})).status_code == 400
    assert (await detail(pihak.vr, sipadu))["status"] == "diajukan"

    r = await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "revisi", "catatan": "Lengkapi SK."})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] == "revisi" and r.json()["catatan_verifikasi"] == "Lengkapi SK."
    assert r.json()["diverifikasi_pada"] is not None
    milik_opd = await detail(pihak.op, sipadu)
    assert milik_opd["bisa_diubah"] is True and milik_opd["catatan_verifikasi"] == "Lengkapi SK."
    assert (await pihak.op.put(nilai, {"pilihan": 1})).status_code == 200          # dikembalikan ke OPD

    r = await pihak.op.post(f"{path}/ajukan")                                       # diajukan ulang
    assert r.json()["status"] == "diajukan" and r.json()["catatan_verifikasi"] == ""
    r = await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "terima", "catatan": "Lengkap."})
    assert r.json()["status"] == "terverifikasi" and r.json()["catatan_verifikasi"] == "Lengkap."
    assert (await detail(pihak.op, sipadu))["bisa_diubah"] is False
    assert (await pihak.op.put(nilai, {"pilihan": 2})).status_code == 409


async def test_verifikasi_per_indikator(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    ind = dunia.sid[0]
    await isi_pilihan_sid(pihak.op, sipadu, [ind])
    await unggah_sid(pihak.op, sipadu, ind)
    path = f"{jalur_nilai(sipadu, ind.id)}/verifikasi"
    skor = float(ind.bobot) * 3

    assert (await pihak.vr.post(path, {"keputusan": "mungkin"})).status_code == 400
    assert (await pihak.vr.post(path, {"keputusan": "ditolak", "catatan": " "})).status_code == 400
    assert (await bukti_sid(pihak.vr, sipadu, ind.id))["verifikasi"] == "menunggu"

    r = await pihak.vr.post(path, {"keputusan": "ditolak", "catatan": "SK belum ditandatangani."})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["verifikasi"] == "ditolak" and r.json()["catatan_verifikator"] == "SK belum ditandatangani."
    d = await detail(pihak.vr, sipadu)
    assert d["skor_klaim"] == pytest.approx(skor) and d["skor_terverifikasi"] == 0

    assert (await pihak.vr.post(path, {"keputusan": "diterima"})).json()["verifikasi"] == "diterima"
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(skor)
    assert (await pihak.vr.post(path, {"keputusan": "menunggu"})).json()["verifikasi"] == "menunggu"
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == 0


async def test_verifikasi_terikat_pada_bukti_yang_diperiksa(dunia: Dunia, pihak: Pihak, sipadu: int) -> None:
    """Status diterima hanya berlaku selama berkas, tautan, dan pilihan persis seperti saat diperiksa."""
    ind = dunia.sid[0]
    path = jalur_nilai(sipadu, ind.id)
    skor = float(ind.bobot) * 3
    await isi_pilihan_sid(pihak.op, sipadu, dunia.sid)
    await unggah_semua_sid(pihak.op, sipadu, dunia.sid)
    await verifikasi_semua_sid(pihak.vr, sipadu, dunia.sid)
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(111.0)
    sebelum = await bukti_sid(pihak.vr, sipadu, ind.id)
    assert sebelum["verifikasi"] == "diterima"

    # verifikator sendiri menghapus berkas yang tadi ia setujui
    r = await pihak.vr.hapus(f"{path}/berkas/{sebelum['berkas'][0]['id']}")
    assert r.status_code == 200, r.text[:200]
    setelah_hapus = await bukti_sid(pihak.vr, sipadu, ind.id)
    assert setelah_hapus["verifikasi"] == "menunggu"       # bukti yang diperiksa sudah tidak ada
    assert setelah_hapus["catatan_verifikator"] == ""       # catatan lama tidak ikut tampil
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(111.0 - skor)

    # berkas pengganti belum otomatis diterima
    r = await pihak.vr.unggah(f"{path}/berkas", "bukti-baru.pdf", b"bukti pengganti")
    assert r.status_code == 200, r.text[:200]
    assert (await bukti_sid(pihak.vr, sipadu, ind.id))["verifikasi"] == "menunggu"

    # verifikator memeriksa ulang bukti yang baru
    r = await pihak.vr.post(f"{path}/verifikasi", {"keputusan": "diterima", "catatan": "Bukti pengganti sesuai."})
    assert r.json()["verifikasi"] == "diterima" and r.json()["catatan_verifikator"] == "Bukti pengganti sesuai."
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(111.0)

    # mengganti pilihan melepas persetujuan; mengembalikannya (bukti identik lagi) memulihkannya
    assert (await pihak.vr.put(path, {"pilihan": 1})).json()["verifikasi"] == "menunggu"
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(111.0 - skor)
    assert (await pihak.vr.put(path, {"pilihan": 3})).json()["verifikasi"] == "diterima"

    # menambah tautan juga mengubah bukti yang diperiksa
    assert (await pihak.vr.put(path, {"pilihan": 3, "tautan": URL_BUKTI})).json()["verifikasi"] == "menunggu"
    assert (await pihak.vr.put(path, {"pilihan": 3})).json()["verifikasi"] == "diterima"
    assert (await detail(pihak.vr, sipadu))["skor_terverifikasi"] == pytest.approx(111.0)


# ------------------------------------------------------------------ menghapus

async def test_hapus_inovasi_menghapus_nilai_dan_berkas(db: Any, cfg: Settings, dunia: Dunia, pihak: Pihak,
                                                        sipadu: int) -> None:
    from app.models import BerkasSID, Inovasi, LogAktivitas, NilaiSID

    tiga = dunia.sid[:3]
    await isi_pilihan_sid(pihak.op, sipadu, tiga)
    await unggah_semua_sid(pihak.op, sipadu, tiga)
    assert len(berkas_tersimpan(cfg)) == 3
    assert await hitung(db, NilaiSID) == 3 and await hitung(db, BerkasSID) == 3

    r = await pihak.op.hapus(f"/api/inovasi/{sipadu}")
    assert r.status_code == 200, r.text[:200]
    assert "dihapus" in r.json()["pesan"]
    assert (await pihak.op.get(f"/api/inovasi/{sipadu}")).status_code == 404
    assert berkas_tersimpan(cfg) == []                              # berkas ikut dibuang dari penyimpanan
    assert await hitung(db, Inovasi) == 0
    assert await hitung(db, NilaiSID) == 0 and await hitung(db, BerkasSID) == 0     # CASCADE
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "hapus inovasi") == 1
