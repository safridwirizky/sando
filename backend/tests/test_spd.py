"""Indikator SPD daerah lewat API (bagian SPD dari ``uji_alur.py``).

SPD adalah instrumen tingkat daerah: hanya verifikator yang boleh membaca dan mengisinya. Satu baris
baru bernilai bila ada bukti (berkas atau tautan), sama seperti indikator SID. Perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from typing import Any

import pytest

from app.config import MAKS_UKURAN_BERKAS, Settings
from tests.fabrik import (
    URL_BUKTI, Api, Dunia, Pihak, baris_spd, berkas_tersimpan, hitung, total_skor_spd)


async def isi_semua_spd(vr: Api, dunia: Dunia, *, pilihan: int = 2) -> None:
    for ind in dunia.spd:
        r = await vr.put(f"/api/spd/{ind.id}", {"pilihan": pilihan, "keterangan": "dokumen terlampir"})
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])


async def test_katalog_tersedia_lewat_api(pihak: Pihak) -> None:
    assert len((await pihak.op.get("/api/indikator")).json()) == 40
    assert len((await pihak.vr.get("/api/spd")).json()) == 20


async def test_operator_tidak_boleh_membaca_atau_mengisi_spd(
        db: Any, cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import NilaiSPD

    path = f"/api/spd/{dunia.spd[0].id}"
    assert (await pihak.op.get("/api/spd")).status_code == 403
    assert (await pihak.op.put(path, {"pilihan": 3})).status_code == 403
    assert (await pihak.op.unggah(f"{path}/berkas", "x.pdf")).status_code == 403
    assert (await pihak.op.hapus(f"{path}/berkas/1")).status_code == 403
    assert berkas_tersimpan(cfg) == []
    assert await hitung(db, NilaiSPD) == 0              # penolakan terjadi sebelum baris apa pun dibuat


async def test_tanpa_login_semua_endpoint_spd_menolak(dunia: Dunia, klien: Any) -> None:
    anonim = Api(klien)
    path = f"/api/spd/{dunia.spd[0].id}"
    assert (await anonim.get("/api/spd")).status_code == 401
    assert (await anonim.put(path, {"pilihan": 1})).status_code == 401
    assert (await anonim.unggah(f"{path}/berkas", "x.pdf")).status_code == 401
    assert (await anonim.hapus(f"{path}/berkas/1")).status_code == 401


@pytest.mark.parametrize("pilihan", [-1, 4, 99])
async def test_pilihan_di_luar_rentang_ditolak(dunia: Dunia, pihak: Pihak, pilihan: int) -> None:
    r = await pihak.vr.put(f"/api/spd/{dunia.spd[0].id}", {"pilihan": pilihan})
    assert r.status_code == 400
    assert r.json()["detail"]
    assert (await baris_spd(pihak.vr, dunia.spd[0].id))["pilihan"] == 0


async def test_indikator_sid_bukan_indikator_spd(dunia: Dunia, pihak: Pihak) -> None:
    """Indikator SID tidak bisa diisi lewat jalur SPD (dan sebaliknya): dicari menurut aspeknya."""
    assert (await pihak.vr.put(f"/api/spd/{dunia.sid[0].id}", {"pilihan": 1})).status_code == 404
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


async def test_berkas_membuka_skor(cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    ind = dunia.spd[1]
    path = f"/api/spd/{ind.id}"
    await pihak.vr.put(path, {"pilihan": 2})
    assert (await baris_spd(pihak.vr, ind.id))["skor"] == 0

    r = await pihak.vr.unggah(f"{path}/berkas", "sk-spd.pdf", b"isi SK SPD uji")
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd(pihak.vr, ind.id)
    assert [b["nama_asli"] for b in baris["berkas"]] == ["sk-spd.pdf"]
    assert baris["berkas"][0]["url"].startswith("/media/spd/")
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


async def test_skor_spd_seluruh_indikator_berparameter_dua(dunia: Dunia, pihak: Pihak) -> None:
    """Jumlah bobot 20 baris SPD adalah 21, maksimum 63: pilihan 2 di semuanya -> 42."""
    await isi_semua_spd(pihak.vr, dunia)
    for ind in dunia.spd:
        r = await pihak.vr.unggah(f"/api/spd/{ind.id}/berkas", f"sk-{ind.id}.pdf", b"isi SK SPD uji")
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])
    assert await total_skor_spd(pihak.vr) == pytest.approx(42.0)


@pytest.mark.parametrize("nama, status", [
    ("sk.pdf", 200), ("SK.PDF", 200), ("sk.png", 415), ("sk", 415), ("sk.pdf.exe", 415), ("sk.docx", 415)])
async def test_spd_hanya_menerima_pdf(cfg: Settings, dunia: Dunia, pihak: Pihak, nama: str, status: int) -> None:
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
