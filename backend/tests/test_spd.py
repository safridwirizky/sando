"""Indikator Satuan *Pemerintah* Daerah (SPD, tingkat kabupaten -- IID) lewat API.

SPD pemda adalah instrumen tingkat daerah: hanya verifikator/admin yang boleh membaca dan mengisinya, sekali
per tahun untuk seluruh Kabupaten Rote Ndao (``nilai_spd.opd_id`` kosong). Lima belas indikator (dua puluh
baris dengan sub a/b), nilai 0-3, bukti berkas PDF atau tautan; satu baris baru bernilai bila ada bukti,
sama seperti indikator SIPD. Isian Satuan *Perangkat* Daerah per OPD (IIPD) diuji di ``test_spd_opd.py``.
Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from typing import Any

import pytest

from app import konstanta as k
from app.config import MAKS_UKURAN_BERKAS, Settings
from tests.fabrik import (
    URL_BUKTI, Api, Dunia, Pihak, ambil, baris_spd, berkas_tersimpan, buat_pengguna, hitung, isi_spd_pd, masuk,
    total_skor_spd)


async def isi_semua_spd(vr: Api, dunia: Dunia, *, pilihan: int = 2) -> None:
    for ind in dunia.spd:
        r = await vr.put(f"/api/spd/{ind.id}", {"pilihan": pilihan, "keterangan": "dokumen terlampir"})
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])


# ------------------------------------------------------------------ katalog dan hak akses

async def test_katalog_tersedia_lewat_api(dunia: Dunia, pihak: Pihak) -> None:
    katalog = (await pihak.op.get("/api/indikator")).json()
    assert len(katalog) == 46                                      # 20 baris SPD pemda + 6 SPD per PD + 20 SIPD
    per_aspek = {a: [i for i in katalog if i["aspek"] == a] for a in (k.SPD, k.SPD_PD, k.SID)}
    assert [len(v) for v in per_aspek.values()] == [20, 6, 20]
    assert sorted({i["nomor"] for i in per_aspek[k.SPD]}) == list(range(1, 16))      # 15 indikator, sub a/b dua baris
    assert sorted(i["nomor"] for i in per_aspek[k.SPD_PD]) == [1, 2, 3, 4, 5, 6]
    assert sorted(i["nomor"] for i in per_aspek[k.SID]) == list(range(1, 21))

    baris = (await pihak.vr.get("/api/spd")).json()
    assert len(baris) == 20
    assert [b["indikator_id"] for b in baris] == [i.id for i in dunia.spd]
    assert all(b["pilihan"] == 0 and b["skor"] == 0 and b["berkas"] == [] for b in baris)
    assert "verifikasi" not in baris[0]                            # diisi verifikator sendiri: tanpa status periksa


async def test_operator_tidak_boleh_membaca_atau_mengisi_spd_pemda(
        db: Any, cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    """Termasuk Admin OPD (``is_admin_opd``): izinnya hanya untuk Satuan Perangkat Daerah OPD-nya."""
    from app.models import NilaiSPD

    path = f"/api/spd/{dunia.spd[0].id}"
    for operator in (pihak.op, pihak.op2):
        assert (await operator.get("/api/spd")).status_code == 403
        assert (await operator.put(path, {"pilihan": 3})).status_code == 403
        assert (await operator.unggah(f"{path}/berkas", "x.pdf")).status_code == 403
        assert (await operator.hapus(f"{path}/berkas/1")).status_code == 403
    assert berkas_tersimpan(cfg) == []
    assert await hitung(db, NilaiSPD) == 0              # penolakan terjadi sebelum baris apa pun dibuat


async def test_tanpa_login_semua_endpoint_spd_menolak(dunia: Dunia, klien: Any) -> None:
    anonim = Api(klien)
    path = f"/api/spd/{dunia.spd[0].id}"
    assert (await anonim.get("/api/spd")).status_code == 401
    assert (await anonim.put(path, {"pilihan": 1})).status_code == 401
    assert (await anonim.unggah(f"{path}/berkas", "x.pdf")).status_code == 401
    assert (await anonim.hapus(f"{path}/berkas/1")).status_code == 401


async def test_admin_dan_verifikator_berbagi_satu_isian_kabupaten(db: Any, dunia: Dunia, pihak: Pihak,
                                                                    klien: Any) -> None:
    from app.models import NilaiSPD

    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    admin = await masuk(klien, "uji_admin")
    ind = dunia.spd[0]
    assert (await admin.put(f"/api/spd/{ind.id}", {"pilihan": 2, "tautan": URL_BUKTI})).status_code == 200
    assert (await baris_spd(pihak.vr, ind.id))["pilihan"] == 2           # verifikator melihat isian admin
    assert (await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 3, "tautan": URL_BUKTI})).status_code == 200
    assert (await baris_spd(admin, ind.id))["pilihan"] == 3
    assert await hitung(db, NilaiSPD) == 1                                # satu baris untuk seluruh kabupaten
    baris = await ambil(db, NilaiSPD)
    assert baris.opd_id is None and baris.periode_id == dunia.periode.id and baris.indikator_id == ind.id


# ------------------------------------------------------------------ isian nilai

@pytest.mark.parametrize("pilihan", [-1, 4, 99])
async def test_pilihan_di_luar_rentang_ditolak(dunia: Dunia, pihak: Pihak, pilihan: int) -> None:
    r = await pihak.vr.put(f"/api/spd/{dunia.spd[0].id}", {"pilihan": pilihan})
    assert r.status_code == 400
    assert "0 sampai 3" in r.json()["detail"]
    assert (await baris_spd(pihak.vr, dunia.spd[0].id))["pilihan"] == 0


@pytest.mark.parametrize("pilihan", [0, 1, 2, 3])
async def test_pilihan_nol_sampai_tiga_diterima(dunia: Dunia, pihak: Pihak, pilihan: int) -> None:
    ind = dunia.spd[1]
    assert (await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": pilihan, "tautan": URL_BUKTI})).status_code == 200
    baris = await baris_spd(pihak.vr, ind.id)
    assert baris["pilihan"] == pilihan and baris["skor"] == pytest.approx(baris["bobot"] * pilihan)


async def test_indikator_aspek_lain_bukan_indikator_spd_pemda(dunia: Dunia, pihak: Pihak) -> None:
    """Indikator SIPD dan indikator SPD per PD tidak bisa diisi lewat jalur SPD pemda: dicari menurut aspeknya."""
    assert (await pihak.vr.put(f"/api/spd/{dunia.sid[0].id}", {"pilihan": 1})).status_code == 404
    assert (await pihak.vr.put(f"/api/spd/{dunia.spd_pd[0].id}", {"pilihan": 1})).status_code == 404
    assert (await pihak.vr.put("/api/spd/999999", {"pilihan": 1})).status_code == 404


async def test_skor_nol_selama_belum_ada_bukti(dunia: Dunia, pihak: Pihak) -> None:
    await isi_semua_spd(pihak.vr, dunia)
    baris = (await pihak.vr.get("/api/spd")).json()
    assert all(b["pilihan"] == 2 for b in baris)
    assert all(b["keterangan"] == "dokumen terlampir" for b in baris)
    assert await total_skor_spd(pihak.vr) == 0.0         # parameter terisi, tetapi belum ada berkas


async def test_tautan_menggantikan_berkas(dunia: Dunia, pihak: Pihak) -> None:
    """Dokumen di atas 1 MB cukup dibuktikan dengan tautan."""
    ind = dunia.spd[2]
    r = await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 2, "tautan": URL_BUKTI})
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd(pihak.vr, ind.id)
    assert baris["skor"] == pytest.approx(baris["bobot"] * 2)
    assert baris["tautan"] == URL_BUKTI
    assert baris["berkas"] == []                          # murni tautan, tidak ada berkas tersimpan

    await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 2, "tautan": ""})
    assert (await baris_spd(pihak.vr, ind.id))["skor"] == 0


async def test_perubahan_tercatat_di_log_aktivitas(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import LogAktivitas

    ind = dunia.spd[0]
    await pihak.vr.put(f"/api/spd/{ind.id}", {"pilihan": 3, "tautan": URL_BUKTI})
    log = await ambil(db, LogAktivitas, LogAktivitas.aksi == "ubah nilai SPD")
    assert log.objek == ind.kode


async def test_isian_spd_pd_tidak_muncul_di_spd_pemda(dunia: Dunia, pihak: Pihak) -> None:
    """Isian Satuan Perangkat Daerah OPD mana pun tidak mengubah baris atau skor SPD pemda."""
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=4)
    assert await total_skor_spd(pihak.vr) == 0.0
    assert all(b["pilihan"] == 0 for b in (await pihak.vr.get("/api/spd")).json())


# ------------------------------------------------------------------ berkas bukti

async def test_berkas_membuka_skor(cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    ind = dunia.spd[1]
    path = f"/api/spd/{ind.id}"
    await pihak.vr.put(path, {"pilihan": 2})
    assert (await baris_spd(pihak.vr, ind.id))["skor"] == 0

    r = await pihak.vr.unggah(f"{path}/berkas", "sk-spd.pdf", b"isi SK SPD uji")
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd(pihak.vr, ind.id)
    assert [b["nama_asli"] for b in baris["berkas"]] == ["sk-spd.pdf"]
    url = baris["berkas"][0]["url"]
    assert url.startswith("/media/spd/2027/") and url.count("/") == 4       # tahun, tanpa folder OPD: milik kabupaten
    assert baris["skor"] == pytest.approx(baris["bobot"] * 2)      # langsung terhitung begitu berkas ada
    assert len(berkas_tersimpan(cfg)) == 1


async def test_berkas_kedua_tidak_menimpa_dan_hapus_satu_per_satu(
        cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    ind, lain = dunia.spd[1], dunia.spd[0]
    path = f"/api/spd/{ind.id}"
    await pihak.vr.put(path, {"pilihan": 2})
    for nama in ("sk-spd.pdf", "sk-spd-kedua.pdf"):
        r = await pihak.vr.unggah(f"{path}/berkas", nama, f"isi {nama}".encode())
        assert r.status_code == 200, r.text[:200]
    baris = await baris_spd(pihak.vr, ind.id)
    assert {b["nama_asli"] for b in baris["berkas"]} == {"sk-spd.pdf", "sk-spd-kedua.pdf"}
    assert len(berkas_tersimpan(cfg)) == 2

    pertama = baris["berkas"][0]["id"]
    assert (await pihak.op.hapus(f"{path}/berkas/{pertama}")).status_code == 403
    # berkas milik indikator lain tidak bisa dihapus lewat indikator ini
    assert (await pihak.vr.hapus(f"/api/spd/{lain.id}/berkas/{pertama}")).status_code == 404
    assert len(berkas_tersimpan(cfg)) == 2

    r = await pihak.vr.hapus(f"{path}/berkas/{pertama}")
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd(pihak.vr, ind.id)
    assert len(baris["berkas"]) == 1
    assert baris["skor"] == pytest.approx(baris["bobot"] * 2)      # masih ada berkas lain
    assert len(berkas_tersimpan(cfg)) == 1

    terakhir = baris["berkas"][0]["id"]
    assert (await pihak.vr.hapus(f"{path}/berkas/{terakhir}")).status_code == 200
    baris = await baris_spd(pihak.vr, ind.id)
    assert baris["berkas"] == [] and baris["skor"] == 0           # berkas terakhir hilang -> skor nol
    assert berkas_tersimpan(cfg) == []
    assert (await pihak.vr.hapus(f"{path}/berkas/{terakhir}")).status_code == 404


async def test_berkas_spd_per_pd_tidak_bisa_dihapus_lewat_jalur_pemda(
        cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    """Berkas milik satu OPD tidak terjangkau jalur SPD kabupaten, walau id berkas dan indikatornya ditebak."""
    ind = dunia.spd_pd[0]
    assert (await pihak.op.put(f"/api/spd-opd/{ind.id}", {"pilihan": 2})).status_code == 200
    assert (await pihak.op.unggah(f"/api/spd-opd/{ind.id}/berkas", "a.pdf", b"isi")).status_code == 200
    berkas_id = (await pihak.op.get("/api/spd-opd")).json()["indikator"][0]["berkas"][0]["id"]
    assert (await pihak.vr.hapus(f"/api/spd/{dunia.spd[0].id}/berkas/{berkas_id}")).status_code == 404
    assert (await pihak.vr.hapus(f"/api/spd/{ind.id}/berkas/{berkas_id}")).status_code == 404   # aspeknya salah
    assert len(berkas_tersimpan(cfg)) == 1


async def test_skor_spd_seluruh_indikator_berparameter_dua(dunia: Dunia, pihak: Pihak) -> None:
    """Jumlah bobot 20 baris SPD adalah 21, maksimum 63: pilihan 2 di semuanya -> 42."""
    await isi_semua_spd(pihak.vr, dunia)
    for ind in dunia.spd:
        r = await pihak.vr.unggah(f"/api/spd/{ind.id}/berkas", f"sk-{ind.id}.pdf", b"isi SK SPD uji")
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])
    assert await total_skor_spd(pihak.vr) == pytest.approx(42.0)


@pytest.mark.parametrize("nama, status", [
    ("sk.pdf", 200), ("SK.PDF", 200), ("sk.png", 415), ("sk.jpg", 415), ("sk", 415), ("sk.pdf.exe", 415),
    ("sk.docx", 415)])
async def test_spd_pemda_hanya_menerima_pdf(cfg: Settings, dunia: Dunia, pihak: Pihak, nama: str,
                                           status: int) -> None:
    r = await pihak.vr.unggah(f"/api/spd/{dunia.spd[0].id}/berkas", nama, b"isi")
    assert r.status_code == status, r.text[:200]
    assert len(berkas_tersimpan(cfg)) == (1 if status == 200 else 0)      # yang ditolak tidak tersimpan


async def test_batas_ukuran_berkas(cfg: Settings, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    path = f"/api/spd/{dunia.spd[0].id}/berkas"
    r = await pihak.vr.unggah(path, "pas.pdf", b"x" * MAKS_UKURAN_BERKAS)          # tepat 1 MiB: diterima
    assert r.status_code == 200, r.text[:200]
    assert len(berkas_tersimpan(cfg)) == 1

    r = await pihak.vr.unggah(path, "lebih.pdf", b"x" * (MAKS_UKURAN_BERKAS + 1))  # kelebihan satu byte
    assert r.status_code == 413
    assert "1 MB" in r.json()["detail"]

    # jauh lebih besar: ditolak middleware sebelum badan dibaca dan sebelum login diperiksa
    r = await Api(klien).unggah(path, "besar.pdf", b"x" * (2 * MAKS_UKURAN_BERKAS))
    assert r.status_code == 413
    assert "1 MB" in r.json()["detail"]
    assert len(berkas_tersimpan(cfg)) == 1                 # tidak ada tambahan dari yang ditolak
