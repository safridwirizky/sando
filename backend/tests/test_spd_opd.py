"""Indikator Satuan *Perangkat* Daerah (SPD per OPD, IIPD) lewat API (``/api/spd-opd``).

Enam indikator ekosistem inovasi, nilai 0-4, dinilai untuk SETIAP Perangkat Daerah/Unit Pelaksana. Semua ASN
boleh masuk SANDO lewat Esa Office, tetapi hanya operator yang ditandai ``is_admin_opd`` (Admin OPD) yang boleh
mengisi dan membuktikan SPD OPD-nya sendiri; verifikator dan admin membuka OPD mana pun lewat ``?opd_id=`` dan
memutuskan tiap indikator. Satu baris bernilai bila ada bukti (berkas atau tautan), sama seperti indikator
SIPD. Isian Satuan *Pemerintah* Daerah kabupaten (IID) diuji di ``test_spd.py``. Perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from typing import Any

import pytest

from app import konstanta as k
from app.config import MAKS_UKURAN_BERKAS, Settings
from tests.fabrik import (
    URL_BUKTI, Api, Dunia, Pihak, ambil, baris_spd_pd, berkas_tersimpan, buat_pengguna, hitung, isi_spd_pd, masuk,
    spd_pd, verifikasi_semua_spd_pd)

KIRI, KANAN = "DINKES", "DISTANPANGAN"        # operator ``pihak.op`` dan ``pihak.op2`` (keduanya Admin OPD)
RUTE = "/api/spd-opd"


def jalur(dunia: Dunia, nomor: int, opd: str | None = None, akhiran: str = "") -> str:
    ind = dunia.spd_pd[nomor - 1]
    return f"{RUTE}/{ind.id}{akhiran}" + (f"?opd_id={dunia.opd[opd].id}" if opd else "")


# ------------------------------------------------------------------ katalog dan hak akses

async def test_isian_satu_opd_memuat_enam_indikator(dunia: Dunia, pihak: Pihak) -> None:
    katalog = (await pihak.op.get("/api/indikator")).json()
    for i in katalog:
        if i["aspek"] == k.SPD_PD:
            assert i["parameter_0"] and i["parameter_4"] and i["panduan"]      # uraian skor 0-4 dan data dukung

    data = await spd_pd(pihak.op)
    assert len(data["indikator"]) == 6 and data["opd"]["kode"] == KIRI and data["tahun"] == 2027
    assert [b["nomor"] for b in data["indikator"]] == [1, 2, 3, 4, 5, 6]
    assert [b["indikator_id"] for b in data["indikator"]] == [i.id for i in dunia.spd_pd]
    assert all(b["skor_maks"] == 4 and b["pilihan"] == 0 and b["verifikasi"] == "menunggu"
               for b in data["indikator"])
    assert data["jumlah_nilai_maks"] == 24 and data["skor_spd_klaim"] == 0


async def test_operator_hanya_boleh_spd_opd_sendiri(db: Any, cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import NilaiSPD

    lain = f"?opd_id={dunia.opd[KANAN].id}"
    path = f"{RUTE}/{dunia.spd_pd[0].id}"
    assert (await pihak.op.get(f"{RUTE}{lain}")).status_code == 403
    assert (await pihak.op.put(f"{path}{lain}", {"pilihan": 3})).status_code == 403
    assert (await pihak.op.unggah(f"{path}/berkas{lain}", "x.pdf")).status_code == 403
    assert (await pihak.op.hapus(f"{path}/berkas/1{lain}")).status_code == 403
    assert berkas_tersimpan(cfg) == []
    assert await hitung(db, NilaiSPD) == 0              # penolakan terjadi sebelum baris apa pun dibuat
    # menyebut OPD-nya sendiri secara eksplisit tidak apa-apa
    assert (await pihak.op.get(f"{RUTE}?opd_id={dunia.opd[KIRI].id}")).status_code == 200


async def test_operator_tanpa_opd_ditolak(db: Any, dunia: Dunia, klien: Any) -> None:
    await buat_pengguna(db, "tanpa_opd", is_admin_opd=True)
    api = await masuk(klien, "tanpa_opd")
    r = await api.get(RUTE)
    assert r.status_code == 403 and "belum terhubung" in r.json()["detail"]
    assert (await api.put(f"{RUTE}/{dunia.spd_pd[0].id}", {"pilihan": 1})).status_code == 403


async def test_verifikator_wajib_memilih_opd(dunia: Dunia, pihak: Pihak) -> None:
    r = await pihak.vr.get(RUTE)
    assert r.status_code == 400 and "Perangkat Daerah" in r.json()["detail"]
    assert (await pihak.vr.put(f"{RUTE}/{dunia.spd_pd[0].id}", {"pilihan": 1})).status_code == 400
    assert (await pihak.vr.get(f"{RUTE}?opd_id=999999")).status_code == 404
    ok = await spd_pd(pihak.vr, dunia.opd[KANAN].id)
    assert ok["opd"]["kode"] == KANAN


async def test_tanpa_login_semua_endpoint_spd_opd_menolak(dunia: Dunia, klien: Any) -> None:
    anonim = Api(klien)
    path = f"{RUTE}/{dunia.spd_pd[0].id}"
    assert (await anonim.get(RUTE)).status_code == 401
    assert (await anonim.put(path, {"pilihan": 1})).status_code == 401
    assert (await anonim.unggah(f"{path}/berkas", "x.pdf")).status_code == 401
    assert (await anonim.hapus(f"{path}/berkas/1")).status_code == 401
    assert (await anonim.post(f"{path}/verifikasi", {"keputusan": "diterima"})).status_code == 401


async def test_operator_tidak_boleh_memverifikasi_walau_admin_opd(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    await isi_spd_pd(pihak.op, dunia.spd_pd[:1])
    r = await pihak.op.post(jalur(dunia, 1, akhiran="/verifikasi"), {"keputusan": "diterima"})
    assert r.status_code == 403
    assert (await baris_spd_pd(pihak.op, dunia.spd_pd[0].id))["verifikasi"] == "menunggu"


# ------------------------------------------------------------------ gerbang Admin OPD (is_admin_opd)

async def test_operator_biasa_ditolak_di_semua_endpoint(db: Any, cfg: Settings, dunia: Dunia, klien: Any) -> None:
    """Akun SSO baru (``is_admin_opd`` mati) di OPD yang sama tidak boleh melihat apalagi mengubah SPD OPD-nya."""
    from app.models import NilaiSPD

    await buat_pengguna(db, "asn_biasa", opd=dunia.opd[KIRI], is_admin_opd=False)
    biasa = await masuk(klien, "asn_biasa")
    path = f"{RUTE}/{dunia.spd_pd[0].id}"
    for r in (await biasa.get(RUTE), await biasa.get(f"{RUTE}?opd_id={dunia.opd[KIRI].id}"),
              await biasa.put(path, {"pilihan": 3, "tautan": URL_BUKTI}),
              await biasa.unggah(f"{path}/berkas", "x.pdf"), await biasa.hapus(f"{path}/berkas/1"),
              await biasa.post(f"{path}/verifikasi", {"keputusan": "diterima"})):
        assert r.status_code == 403, r.text[:200]
    assert "Admin OPD" in (await biasa.get(RUTE)).json()["detail"]
    assert berkas_tersimpan(cfg) == []
    assert await hitung(db, NilaiSPD) == 0


async def test_status_admin_opd_berlaku_seketika(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Token tidak memuat status Admin OPD: dicabut atau diberikan, efeknya langsung pada permintaan berikutnya."""
    from app.models import Pengguna

    op = await ambil(db, Pengguna, Pengguna.username == "uji_dinkes")
    assert (await pihak.op.get(RUTE)).status_code == 200
    op.is_admin_opd = False
    await db.commit()
    assert (await pihak.op.get(RUTE)).status_code == 403
    assert (await pihak.op2.get(RUTE)).status_code == 200                      # akun lain tidak ikut berubah
    op.is_admin_opd = True
    await db.commit()
    assert (await pihak.op.get(RUTE)).status_code == 200


async def test_admin_opd_tak_melihat_opd_lain_walau_sesama_admin_opd(dunia: Dunia, pihak: Pihak) -> None:
    assert (await pihak.op.get(f"{RUTE}?opd_id={dunia.opd[KANAN].id}")).status_code == 403
    assert (await pihak.op2.get(f"{RUTE}?opd_id={dunia.opd[KIRI].id}")).status_code == 403


async def test_admin_sando_membuka_dan_mengisi_opd_mana_pun(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    admin = await masuk(klien, "uji_admin")
    assert (await admin.get(RUTE)).status_code == 400                           # wajib menyebut OPD
    await isi_spd_pd(admin, dunia.spd_pd, pilihan=3, opd_id=dunia.opd[KANAN].id)
    assert (await spd_pd(admin, dunia.opd[KANAN].id))["jumlah_nilai_klaim"] == 18
    assert (await spd_pd(pihak.op2))["jumlah_nilai_klaim"] == 18                # terlihat oleh Admin OPD pemilik
    assert (await spd_pd(pihak.op))["jumlah_nilai_klaim"] == 0
    await verifikasi_semua_spd_pd(admin, dunia.spd_pd, dunia.opd[KANAN].id)
    assert (await spd_pd(pihak.op2))["jumlah_nilai_terverifikasi"] == 18


# ------------------------------------------------------------------ isian nilai

@pytest.mark.parametrize("pilihan", [-1, 5, 99])
async def test_pilihan_di_luar_rentang_nol_sampai_empat_ditolak(dunia: Dunia, pihak: Pihak, pilihan: int) -> None:
    r = await pihak.op.put(jalur(dunia, 1), {"pilihan": pilihan})
    assert r.status_code == 400
    assert "0 sampai 4" in r.json()["detail"]
    assert (await baris_spd_pd(pihak.op, dunia.spd_pd[0].id))["pilihan"] == 0


@pytest.mark.parametrize("pilihan", [0, 1, 2, 3, 4])
async def test_pilihan_nol_sampai_empat_diterima(dunia: Dunia, pihak: Pihak, pilihan: int) -> None:
    r = await pihak.op.put(jalur(dunia, 2), {"pilihan": pilihan, "tautan": URL_BUKTI, "keterangan": "ada SK"})
    assert r.status_code == 200, r.text[:200]
    baris = r.json()
    assert baris["pilihan"] == pilihan and baris["skor"] == pytest.approx(pilihan) and baris["skor_maks"] == 4
    assert baris["keterangan"] == "ada SK" and baris["tautan"] == URL_BUKTI


async def test_indikator_aspek_lain_bukan_indikator_spd_pd(dunia: Dunia, pihak: Pihak) -> None:
    """Indikator SIPD dan indikator SPD pemda tidak bisa diisi lewat jalur SPD OPD: dicari menurut aspeknya."""
    assert (await pihak.op.put(f"{RUTE}/{dunia.sid[0].id}", {"pilihan": 1})).status_code == 404
    assert (await pihak.op.put(f"{RUTE}/{dunia.spd[0].id}", {"pilihan": 1})).status_code == 404
    assert (await pihak.op.put(f"{RUTE}/999999", {"pilihan": 1})).status_code == 404


async def test_indikator_spd_pd_nonaktif_tidak_tampil_dan_tidak_bisa_diisi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    ind = dunia.spd_pd[0]
    ind.aktif = False
    await db.commit()
    data = await spd_pd(pihak.op)
    assert [b["nomor"] for b in data["indikator"]] == [2, 3, 4, 5, 6]
    assert (await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 1})).status_code == 404


async def test_skor_nol_selama_belum_ada_bukti(dunia: Dunia, pihak: Pihak) -> None:
    for ind in dunia.spd_pd:
        r = await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 3, "keterangan": "dokumen terlampir"})
        assert r.status_code == 200, (ind.nomor, r.text[:200])
    data = await spd_pd(pihak.op)
    assert all(b["pilihan"] == 3 and b["keterangan"] == "dokumen terlampir" for b in data["indikator"])
    assert data["jumlah_nilai_klaim"] == 0 and data["skor_spd_klaim"] == 0      # terisi, tetapi belum ada bukti


async def test_tautan_menggantikan_berkas(dunia: Dunia, pihak: Pihak) -> None:
    """Dokumen di atas 1 MB cukup dibuktikan dengan tautan."""
    ind = dunia.spd_pd[2]
    r = await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 3, "tautan": URL_BUKTI})
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert baris["skor"] == pytest.approx(3) and baris["tautan"] == URL_BUKTI
    assert baris["berkas"] == []                          # murni tautan, tidak ada berkas tersimpan

    await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 3, "tautan": ""})
    assert (await baris_spd_pd(pihak.op, ind.id))["skor"] == 0


async def test_skor_spd_enam_indikator(dunia: Dunia, pihak: Pihak) -> None:
    """6 indikator x nilai 4 = 24 -> Skor SPD 100; nilai 2 di semuanya -> 12 -> 50."""
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=2)
    data = await spd_pd(pihak.op)
    assert data["jumlah_nilai_klaim"] == 12 and data["skor_spd_klaim"] == pytest.approx(50.0)
    assert data["jumlah_nilai_terverifikasi"] == 0 and data["skor_spd_terverifikasi"] == 0
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=4)
    data = await spd_pd(pihak.op)
    assert data["jumlah_nilai_klaim"] == 24 and data["skor_spd_klaim"] == pytest.approx(100.0)


async def test_setiap_opd_punya_isian_sendiri(dunia: Dunia, pihak: Pihak) -> None:
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=4)
    await isi_spd_pd(pihak.op2, dunia.spd_pd[:2], pilihan=1)
    assert (await spd_pd(pihak.op))["jumlah_nilai_klaim"] == 24
    assert (await spd_pd(pihak.op2))["jumlah_nilai_klaim"] == 2
    # verifikator melihat keduanya, dan OPD ketiga masih kosong
    assert (await spd_pd(pihak.vr, dunia.opd[KIRI].id))["jumlah_nilai_klaim"] == 24
    assert (await spd_pd(pihak.vr, dunia.opd[KANAN].id))["jumlah_nilai_klaim"] == 2
    assert (await spd_pd(pihak.vr, dunia.opd["BAPPERIDA"].id))["jumlah_nilai_klaim"] == 0


async def test_verifikator_boleh_mengisi_atas_nama_opd(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import LogAktivitas, NilaiSPD

    r = await pihak.vr.put(jalur(dunia, 1, KANAN), {"pilihan": 3, "tautan": URL_BUKTI})
    assert r.status_code == 200, r.text[:200]
    assert (await baris_spd_pd(pihak.op2, dunia.spd_pd[0].id))["pilihan"] == 3
    assert (await baris_spd_pd(pihak.op, dunia.spd_pd[0].id))["pilihan"] == 0
    baris = await ambil(db, NilaiSPD, NilaiSPD.opd_id == dunia.opd[KANAN].id)
    assert baris.indikator_id == dunia.spd_pd[0].id and baris.periode_id == dunia.periode.id
    log = await ambil(db, LogAktivitas, LogAktivitas.aksi == "ubah nilai SPD OPD")
    assert log.objek == f"{KANAN}/{dunia.spd_pd[0].kode}"


async def test_isian_per_opd_tidak_menyentuh_spd_kabupaten(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    """Baris per OPD punya ``opd_id``; SPD kabupaten (``opd_id`` kosong) tidak muncul di isian OPD mana pun."""
    from app.models import NilaiSPD
    from tests.fabrik import buat_spd_pemda

    await buat_spd_pemda(db, dunia, pilihan=3)
    assert all(b["pilihan"] == 0 for b in (await spd_pd(pihak.op))["indikator"])
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=4)
    assert await hitung(db, NilaiSPD, NilaiSPD.opd_id.is_(None)) == len(dunia.spd)
    assert await hitung(db, NilaiSPD, NilaiSPD.opd_id == dunia.opd[KIRI].id) == len(dunia.spd_pd)


# ------------------------------------------------------------------ berkas bukti

async def test_berkas_membuka_skor(cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    ind = dunia.spd_pd[1]
    path = f"{RUTE}/{ind.id}"
    await pihak.op.put(path, {"pilihan": 3})
    assert (await baris_spd_pd(pihak.op, ind.id))["skor"] == 0

    r = await pihak.op.unggah(f"{path}/berkas", "sk-spd.pdf", b"isi SK SPD uji")
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert [b["nama_asli"] for b in baris["berkas"]] == ["sk-spd.pdf"]
    assert baris["berkas"][0]["url"].startswith(f"/media/spd/2027/{KIRI}/")      # kunci memuat tahun dan kode OPD
    assert baris["skor"] == pytest.approx(3)             # langsung terhitung begitu berkas ada
    assert len(berkas_tersimpan(cfg)) == 1


async def test_berkas_kedua_tidak_menimpa_dan_hapus_satu_per_satu(
        cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    ind, lain = dunia.spd_pd[1], dunia.spd_pd[0]
    path = f"{RUTE}/{ind.id}"
    await pihak.op.put(path, {"pilihan": 2})
    for nama in ("sk-spd.pdf", "sk-spd-kedua.pdf"):
        r = await pihak.op.unggah(f"{path}/berkas", nama, f"isi {nama}".encode())
        assert r.status_code == 200, r.text[:200]
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert {b["nama_asli"] for b in baris["berkas"]} == {"sk-spd.pdf", "sk-spd-kedua.pdf"}
    assert len(berkas_tersimpan(cfg)) == 2

    pertama = baris["berkas"][0]["id"]
    # operator OPD lain tak bisa menghapusnya; berkas milik indikator lain tak bisa dihapus lewat indikator ini
    assert (await pihak.op2.hapus(f"{path}/berkas/{pertama}?opd_id={dunia.opd[KIRI].id}")).status_code == 403
    assert (await pihak.op.hapus(f"{RUTE}/{lain.id}/berkas/{pertama}")).status_code == 404
    assert len(berkas_tersimpan(cfg)) == 2

    r = await pihak.op.hapus(f"{path}/berkas/{pertama}")
    assert r.status_code == 200, r.text[:200]
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert len(baris["berkas"]) == 1
    assert baris["skor"] == pytest.approx(2)              # masih ada berkas lain
    assert len(berkas_tersimpan(cfg)) == 1

    terakhir = baris["berkas"][0]["id"]
    assert (await pihak.op.hapus(f"{path}/berkas/{terakhir}")).status_code == 200
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert baris["berkas"] == [] and baris["skor"] == 0   # berkas terakhir hilang -> skor nol
    assert berkas_tersimpan(cfg) == []
    assert (await pihak.op.hapus(f"{path}/berkas/{terakhir}")).status_code == 404


async def test_verifikator_hapus_berkas_opd_lain_hanya_dengan_opd_id(cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    await pihak.op2.put(f"{RUTE}/{dunia.spd_pd[0].id}", {"pilihan": 1})
    await pihak.op2.unggah(f"{RUTE}/{dunia.spd_pd[0].id}/berkas", "a.pdf", b"isi")
    berkas_id = (await baris_spd_pd(pihak.op2, dunia.spd_pd[0].id))["berkas"][0]["id"]
    path = f"{RUTE}/{dunia.spd_pd[0].id}/berkas/{berkas_id}"
    assert (await pihak.vr.hapus(path)).status_code == 400                       # OPD belum disebut
    assert (await pihak.vr.hapus(f"{path}?opd_id={dunia.opd[KIRI].id}")).status_code == 404   # OPD yang salah
    assert len(berkas_tersimpan(cfg)) == 1
    assert (await pihak.vr.hapus(f"{path}?opd_id={dunia.opd[KANAN].id}")).status_code == 200
    assert berkas_tersimpan(cfg) == []


@pytest.mark.parametrize("nama, tipe, status", [
    ("sk.pdf", "application/pdf", 200), ("SK.PDF", "application/pdf", 200), ("foto.jpg", "image/jpeg", 200),
    ("foto.jpeg", "image/jpeg", 200), ("foto.PNG", "image/png", 200),
    ("sk", "application/pdf", 415), ("sk.pdf.exe", "application/pdf", 415), ("sk.docx", "application/pdf", 415),
    ("video.mp4", "video/mp4", 415), ("sk.gif", "image/gif", 415)])
async def test_spd_pd_menerima_pdf_dan_gambar(cfg: Settings, dunia: Dunia, pihak: Pihak, nama: str, tipe: str,
                                             status: int) -> None:
    r = await pihak.op.unggah(f"{RUTE}/{dunia.spd_pd[0].id}/berkas", nama, b"isi", tipe)
    assert r.status_code == status, r.text[:200]
    assert len(berkas_tersimpan(cfg)) == (1 if status == 200 else 0)      # yang ditolak tidak tersimpan


async def test_batas_ukuran_berkas(cfg: Settings, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    path = f"{RUTE}/{dunia.spd_pd[0].id}/berkas"
    r = await pihak.op.unggah(path, "pas.pdf", b"x" * MAKS_UKURAN_BERKAS)          # tepat 1 MiB: diterima
    assert r.status_code == 200, r.text[:200]
    assert len(berkas_tersimpan(cfg)) == 1

    r = await pihak.op.unggah(path, "lebih.pdf", b"x" * (MAKS_UKURAN_BERKAS + 1))  # kelebihan satu byte
    assert r.status_code == 413
    assert "1 MB" in r.json()["detail"]

    # jauh lebih besar: ditolak middleware sebelum badan dibaca dan sebelum login diperiksa
    r = await Api(klien).unggah(path, "besar.pdf", b"x" * (2 * MAKS_UKURAN_BERKAS))
    assert r.status_code == 413
    assert "1 MB" in r.json()["detail"]
    assert len(berkas_tersimpan(cfg)) == 1                 # tidak ada tambahan dari yang ditolak


# ------------------------------------------------------------------ verifikasi per indikator

async def test_verifikasi_menentukan_jumlah_nilai_terverifikasi(dunia: Dunia, pihak: Pihak) -> None:
    kiri = dunia.opd[KIRI].id
    await isi_spd_pd(pihak.op, dunia.spd_pd, pilihan=3)
    sebelum = await spd_pd(pihak.op)
    assert sebelum["jumlah_nilai_klaim"] == 18 and sebelum["jumlah_nilai_terverifikasi"] == 0

    r = await pihak.vr.post(jalur(dunia, 1, KIRI, "/verifikasi"), {"keputusan": "diterima", "catatan": "SK sesuai"})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["verifikasi"] == "diterima" and r.json()["catatan_verifikator"] == "SK sesuai"
    r = await pihak.vr.post(jalur(dunia, 2, KIRI, "/verifikasi"),
                            {"keputusan": "ditolak", "catatan": "Dokumen tidak sesuai periode."})
    assert r.status_code == 200 and r.json()["verifikasi"] == "ditolak"

    data = await spd_pd(pihak.op)
    assert [b["verifikasi"] for b in data["indikator"]] == ["diterima", "ditolak", *["menunggu"] * 4]
    assert data["jumlah_nilai_klaim"] == 18 and data["jumlah_nilai_terverifikasi"] == 3     # hanya yang diterima
    assert data["skor_spd_terverifikasi"] == pytest.approx(12.5)                            # 3 / 24 x 100
    assert data["indikator"][1]["catatan_verifikator"] == "Dokumen tidak sesuai periode."
    # OPD lain tidak ikut terpengaruh
    assert (await spd_pd(pihak.vr, dunia.opd[KANAN].id))["jumlah_nilai_terverifikasi"] == 0

    await verifikasi_semua_spd_pd(pihak.vr, dunia.spd_pd, kiri)
    data = await spd_pd(pihak.op)
    assert data["jumlah_nilai_terverifikasi"] == 18 and data["skor_spd_terverifikasi"] == pytest.approx(75.0)


async def test_perubahan_nilai_atau_bukti_membatalkan_keputusan(cfg: Settings, dunia: Dunia, pihak: Pihak) -> None:
    kiri = dunia.opd[KIRI].id
    ind = dunia.spd_pd[3]
    await isi_spd_pd(pihak.op, [ind], pilihan=3)
    await verifikasi_semua_spd_pd(pihak.vr, [ind], kiri)
    assert (await baris_spd_pd(pihak.op, ind.id))["verifikasi"] == "diterima"

    await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 4, "tautan": URL_BUKTI})            # nilai diubah
    baris = await baris_spd_pd(pihak.op, ind.id)
    assert baris["verifikasi"] == "menunggu" and baris["catatan_verifikator"] == ""
    assert (await spd_pd(pihak.op))["jumlah_nilai_terverifikasi"] == 0
    assert baris["skor"] == pytest.approx(4)                                                  # klaim tetap terhitung

    await verifikasi_semua_spd_pd(pihak.vr, [ind], kiri)
    await pihak.op.unggah(f"{RUTE}/{ind.id}/berkas", "baru.pdf", b"isi baru")                 # berkas ditambah
    assert (await baris_spd_pd(pihak.op, ind.id))["verifikasi"] == "menunggu"

    await verifikasi_semua_spd_pd(pihak.vr, [ind], kiri)
    await pihak.op.put(f"{RUTE}/{ind.id}", {"pilihan": 4, "tautan": URL_BUKTI + "/lain"})     # tautan diubah
    assert (await baris_spd_pd(pihak.op, ind.id))["verifikasi"] == "menunggu"

    await verifikasi_semua_spd_pd(pihak.vr, [ind], kiri)
    assert (await baris_spd_pd(pihak.op, ind.id))["verifikasi"] == "diterima"                 # diperiksa ulang
    berkas = (await baris_spd_pd(pihak.op, ind.id))["berkas"][0]["id"]
    await pihak.op.hapus(f"{RUTE}/{ind.id}/berkas/{berkas}")                                  # berkas dihapus
    assert (await baris_spd_pd(pihak.op, ind.id))["verifikasi"] == "menunggu"


async def test_penolakan_wajib_beralasan_dan_keputusan_harus_dikenal(dunia: Dunia, pihak: Pihak) -> None:
    await isi_spd_pd(pihak.op, dunia.spd_pd[:1])
    path = jalur(dunia, 1, KIRI, "/verifikasi")
    r = await pihak.vr.post(path, {"keputusan": "ditolak", "catatan": "  "})
    assert r.status_code == 400 and "alasan" in r.json()["detail"]
    assert (await pihak.vr.post(path, {"keputusan": "mungkin"})).status_code == 400
    assert (await pihak.vr.post(jalur(dunia, 1, None, "/verifikasi"), {"keputusan": "diterima"})).status_code == 400
    assert (await pihak.vr.post(f"{RUTE}/{dunia.sid[0].id}/verifikasi?opd_id={dunia.opd[KIRI].id}",
                                {"keputusan": "diterima"})).status_code == 404
    assert (await baris_spd_pd(pihak.op, dunia.spd_pd[0].id))["verifikasi"] == "menunggu"
    # boleh menarik kembali keputusan ke "menunggu"
    await pihak.vr.post(path, {"keputusan": "diterima"})
    r = await pihak.vr.post(path, {"keputusan": "menunggu"})
    assert r.status_code == 200 and r.json()["verifikasi"] == "menunggu"
