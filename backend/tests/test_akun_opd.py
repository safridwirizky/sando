"""Kelola akun operator OPD oleh verifikator (``/api/akun-opd``) dan akibatnya pada login (bagian akhir
``uji_alur.py``).

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini
dilewati.
"""
from typing import Any

from tests.conftest_db import SANDI
from tests.fabrik import Api, Dunia, Pihak, ambil, buat_inovasi, buat_pengguna, hitung, masuk

USERNAME = "uji_akun_baru"
SANDI_AWAL = "SandiPanjang123"
SANDI_BARU = "SandiBaruLagi456"


async def buat_akun(vr: Api, dunia: Dunia, *, username: str = USERNAME, sandi: str = SANDI_AWAL,
                    kode_opd: str = "DINKES", **lain: Any) -> Any:
    return await vr.post("/api/akun-opd", {
        "username": username, "password": sandi, "nama_depan": "Operator Uji",
        "opd_id": dunia.opd[kode_opd].id, **lain})


async def kode_masuk(klien: Any, username: str, sandi: str) -> int:
    r = await klien.post("/api/auth/masuk", json={"username": username, "password": sandi})
    return int(r.status_code)


async def aksi_akun(vr: Api, akun_id: int, aksi: str, isi: Any = None) -> Any:
    return await vr.post(f"/api/akun-opd/{akun_id}/{aksi}", isi)


async def test_hanya_verifikator_mengelola_akun(dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    assert (await pihak.op.get("/api/akun-opd")).status_code == 403
    assert (await buat_akun(pihak.op, dunia)).status_code == 403
    assert (await aksi_akun(pihak.op, 1, "nonaktifkan")).status_code == 403
    assert (await aksi_akun(pihak.op, 1, "aktifkan")).status_code == 403
    assert (await aksi_akun(pihak.op, 1, "reset-sandi", {"password": SANDI_BARU})).status_code == 403
    anonim = Api(klien)
    assert (await anonim.get("/api/akun-opd")).status_code == 401
    assert (await buat_akun(anonim, dunia)).status_code == 401


async def test_verifikator_membuat_akun_operator(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    from app import konstanta as k
    from app.models import Pengguna

    r = await buat_akun(pihak.vr, dunia, nip="199001012015011001", telepon="081200000000")
    assert r.status_code == 201, r.text[:200]
    akun = r.json()
    assert akun["username"] == USERNAME and akun["nama"] == "Operator Uji"
    assert akun["opd"]["kode"] == "DINKES" and akun["is_active"] is True
    assert akun["nip"] == "199001012015011001" and akun["telepon"] == "081200000000"
    assert "password" not in akun and "password_hash" not in akun

    baris = await ambil(db, Pengguna, Pengguna.username == USERNAME)
    assert baris is not None and baris.peran == k.OPERATOR and baris.opd_id == dunia.opd["DINKES"].id
    assert baris.password_hash and baris.password_hash.startswith("$argon2")      # bukan teks sandi
    assert SANDI_AWAL not in baris.password_hash
    assert await kode_masuk(klien, USERNAME, SANDI_AWAL) == 200


async def test_pembuatan_akun_ditolak(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from app.models import Pengguna

    assert (await buat_akun(pihak.vr, dunia)).status_code == 201
    r = await buat_akun(pihak.vr, dunia)                                           # username kembar
    assert r.status_code == 400 and r.json()["detail"] == "Username sudah dipakai."
    r = await buat_akun(pihak.vr, dunia, username="uji_lain", sandi="pendek")
    assert r.status_code == 400 and "10 karakter" in r.json()["detail"]
    r = await buat_akun(pihak.vr, dunia, username="uji_lain", sandi="1234567890123")
    assert r.status_code == 400 and "angka" in r.json()["detail"]

    # OPD tidak ada atau sudah nonaktif
    r = await pihak.vr.post("/api/akun-opd", {"username": "uji_lain", "password": SANDI_AWAL, "opd_id": 999999})
    assert r.status_code == 404
    lain = next(o for kode, o in dunia.opd.items() if kode not in {"DINKES", "DISTANPANGAN", "BAPPERIDA"})
    lain.aktif = False
    await db.commit()
    r = await pihak.vr.post("/api/akun-opd", {"username": "uji_lain", "password": SANDI_AWAL, "opd_id": lain.id})
    assert r.status_code == 404
    assert lain.id not in {o["id"] for o in (await pihak.vr.get("/api/opd")).json()}

    assert await hitung(db, Pengguna, Pengguna.username == "uji_lain") == 0       # penolakan tak meninggalkan akun
    assert await hitung(db, Pengguna, Pengguna.username == USERNAME) == 1


async def test_daftar_hanya_akun_operator_terurut_menurut_opd(dunia: Dunia, pihak: Pihak) -> None:
    assert (await buat_akun(pihak.vr, dunia)).status_code == 201
    daftar = (await pihak.vr.get("/api/akun-opd")).json()
    # DINKES (Dinas Kesehatan) lebih dulu dari DISTANPANGAN (Dinas Pertanian ...); satu OPD urut username
    assert [a["username"] for a in daftar] == [USERNAME, "uji_dinkes", "uji_distan"]
    assert all(a["is_active"] for a in daftar)                                    # verifikator tak ikut terdaftar


async def test_akun_baru_hanya_melihat_inovasi_opd_sendiri(
        dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    await buat_inovasi(pihak.op, "Milik DINKES")
    await buat_inovasi(pihak.op2, "Milik DISTAN", "Pangan")
    assert (await buat_akun(pihak.vr, dunia)).status_code == 201

    baru = await masuk(klien, USERNAME, SANDI_AWAL)
    daftar = (await baru.get("/api/inovasi")).json()
    assert [i["nama"] for i in daftar] == ["Milik DINKES"]
    profil = (await baru.get("/api/auth/saya")).json()
    assert profil["peran"] == "operator" and profil["bisa_verifikasi"] is False
    assert profil["opd"]["kode"] == "DINKES" and profil["nama"] == "Operator Uji"
    assert (await baru.get("/api/akun-opd")).status_code == 403                  # tak bisa mengelola akun


async def test_nonaktifkan_dan_aktifkan_akun(dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    akun = (await buat_akun(pihak.vr, dunia)).json()
    baru = await masuk(klien, USERNAME, SANDI_AWAL)                               # sudah memegang token

    r = await aksi_akun(pihak.vr, akun["id"], "nonaktifkan")
    assert r.status_code == 200 and USERNAME in r.json()["pesan"]
    assert await kode_masuk(klien, USERNAME, SANDI_AWAL) == 401                   # tak bisa masuk lagi
    assert (await baru.get("/api/auth/saya")).status_code == 401                  # token yang lama ikut mati
    daftar = {a["username"]: a for a in (await pihak.vr.get("/api/akun-opd")).json()}
    assert daftar[USERNAME]["is_active"] is False

    r = await aksi_akun(pihak.vr, akun["id"], "aktifkan")
    assert r.status_code == 200 and USERNAME in r.json()["pesan"]
    assert await kode_masuk(klien, USERNAME, SANDI_AWAL) == 200                   # sandi lama tetap berlaku
    daftar = {a["username"]: a for a in (await pihak.vr.get("/api/akun-opd")).json()}
    assert daftar[USERNAME]["is_active"] is True


async def test_aksi_hanya_berlaku_untuk_akun_operator(dunia: Dunia, pihak: Pihak, db: Any, klien: Any) -> None:
    from app.models import Pengguna

    verifikator = await ambil(db, Pengguna, Pengguna.username == "uji_verif")
    assert verifikator is not None
    for aksi, isi in (("nonaktifkan", None), ("aktifkan", None), ("reset-sandi", {"password": SANDI_BARU})):
        assert (await aksi_akun(pihak.vr, verifikator.id, aksi, isi)).status_code == 404
        assert (await aksi_akun(pihak.vr, 999999, aksi, isi)).status_code == 404
    assert await kode_masuk(klien, "uji_verif", SANDI) == 200                     # akun verifikator tak tersentuh


async def test_reset_sandi(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    from app.models import Pengguna

    akun = (await buat_akun(pihak.vr, dunia)).json()
    lama = (await ambil(db, Pengguna, Pengguna.username == USERNAME)).password_hash

    # sandi yang tak memenuhi kebijakan ditolak dan tidak mengubah apa pun
    r = await aksi_akun(pihak.vr, akun["id"], "reset-sandi", {"password": "pendek"})
    assert r.status_code == 400
    r = await aksi_akun(pihak.vr, akun["id"], "reset-sandi", {"password": USERNAME})
    assert r.status_code == 400 and "mirip" in r.json()["detail"]                 # mirip nama pengguna akun itu
    assert await kode_masuk(klien, USERNAME, SANDI_AWAL) == 200

    r = await aksi_akun(pihak.vr, akun["id"], "reset-sandi", {"password": SANDI_BARU})
    assert r.status_code == 200 and USERNAME in r.json()["pesan"]
    assert await kode_masuk(klien, USERNAME, SANDI_AWAL) == 401
    assert await kode_masuk(klien, USERNAME, SANDI_BARU) == 200
    baru = (await ambil(db, Pengguna, Pengguna.username == USERNAME)).password_hash
    assert baru != lama and baru.startswith("$argon2")


async def test_tindakan_akun_tercatat_tanpa_membocorkan_sandi(db: Any, dunia: Dunia, pihak: Pihak) -> None:
    from sqlalchemy import select

    from app.models import LogAktivitas

    akun = (await buat_akun(pihak.vr, dunia)).json()
    await aksi_akun(pihak.vr, akun["id"], "nonaktifkan")
    await aksi_akun(pihak.vr, akun["id"], "aktifkan")
    await aksi_akun(pihak.vr, akun["id"], "reset-sandi", {"password": SANDI_BARU})

    for aksi in ("buat akun operator", "nonaktifkan akun operator", "aktifkan akun operator",
                 "reset sandi akun operator"):
        assert await hitung(db, LogAktivitas, LogAktivitas.aksi == aksi) == 1, aksi
    for baris in (await db.execute(select(LogAktivitas))).scalars():
        isi = f"{baris.aksi} {baris.objek} {baris.ringkasan}"
        assert SANDI_AWAL not in isi and SANDI_BARU not in isi


# ------------------------------------------------------------------ Admin OPD (is_admin_opd)

async def test_akun_baru_bukan_admin_opd_kecuali_dibuat_demikian(
        db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Bawaan: operator baru BUKAN Admin OPD, jadi tak boleh membuka Satuan Perangkat Daerah OPD-nya; admin
    boleh menetapkannya sejak pembuatan."""
    from app.models import Pengguna

    r = await buat_akun(pihak.vr, dunia)
    assert r.status_code == 201 and r.json()["is_admin_opd"] is False
    r = await buat_akun(pihak.vr, dunia, username="uji_admin_opd", is_admin_opd=True)
    assert r.status_code == 201 and r.json()["is_admin_opd"] is True
    assert (await ambil(db, Pengguna, Pengguna.username == USERNAME)).is_admin_opd is False
    assert (await ambil(db, Pengguna, Pengguna.username == "uji_admin_opd")).is_admin_opd is True

    biasa, admin_opd = await masuk(klien, USERNAME, SANDI_AWAL), await masuk(klien, "uji_admin_opd", SANDI_AWAL)
    assert (await biasa.get("/api/auth/saya")).json()["is_admin_opd"] is False
    assert (await admin_opd.get("/api/auth/saya")).json()["is_admin_opd"] is True
    assert (await biasa.get("/api/spd-opd")).status_code == 403
    assert (await admin_opd.get("/api/spd-opd")).status_code == 200


async def test_verifikator_menetapkan_dan_mencabut_admin_opd(db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    from app.models import LogAktivitas

    akun = (await buat_akun(pihak.vr, dunia)).json()
    baru = await masuk(klien, USERNAME, SANDI_AWAL)                               # sudah memegang token
    jalur = f"/api/akun-opd/{akun['id']}/admin-opd"
    assert (await baru.get("/api/spd-opd")).status_code == 403

    r = await pihak.vr.put(jalur, {"is_admin_opd": True})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["is_admin_opd"] is True and r.json()["username"] == USERNAME and r.json()["opd"]["kode"] == "DINKES"
    assert (await baru.get("/api/spd-opd")).status_code == 200                    # berlaku segera, token yang sama
    assert (await pihak.vr.put(jalur, {"is_admin_opd": True})).status_code == 200  # diulang: tetap sama
    daftar = {a["username"]: a for a in (await pihak.vr.get("/api/akun-opd")).json()}
    assert daftar[USERNAME]["is_admin_opd"] is True

    r = await pihak.vr.put(jalur, {"is_admin_opd": False})
    assert r.status_code == 200 and r.json()["is_admin_opd"] is False
    assert (await baru.get("/api/spd-opd")).status_code == 403                    # dicabut: ditolak lagi
    assert (await baru.get("/api/auth/saya")).json()["is_admin_opd"] is False

    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "jadikan Admin OPD") == 2
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "cabut Admin OPD") == 1


async def test_menetapkan_admin_opd_hanya_oleh_admin_atau_verifikator(
        db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Admin OPD tidak bisa mengangkat dirinya sendiri atau orang lain; akun tanpa token ditolak; admin boleh;
    hanya akun operator yang bisa ditandai."""
    from app import konstanta as k
    from app.models import Pengguna

    akun = (await buat_akun(pihak.vr, dunia)).json()
    jalur = f"/api/akun-opd/{akun['id']}/admin-opd"
    for api in (pihak.op, await masuk(klien, USERNAME, SANDI_AWAL)):               # Admin OPD dan operator biasa
        assert (await api.put(jalur, {"is_admin_opd": True})).status_code == 403
    assert (await Api(klien).put(jalur, {"is_admin_opd": True})).status_code == 401
    assert (await ambil(db, Pengguna, Pengguna.username == USERNAME)).is_admin_opd is False

    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    admin = await masuk(klien, "uji_admin")
    assert (await admin.put(jalur, {"is_admin_opd": True})).status_code == 200
    assert (await ambil(db, Pengguna, Pengguna.username == USERNAME)).is_admin_opd is True

    verifikator = await ambil(db, Pengguna, Pengguna.username == "uji_verif")
    assert verifikator is not None
    assert (await pihak.vr.put(f"/api/akun-opd/{verifikator.id}/admin-opd", {"is_admin_opd": True})).status_code == 404
    assert (await pihak.vr.put("/api/akun-opd/999999/admin-opd", {"is_admin_opd": True})).status_code == 404
    assert (await pihak.vr.put(jalur, {})).status_code == 422                       # isian wajib ada
    assert (await ambil(db, Pengguna, Pengguna.username == "uji_verif")).is_admin_opd is False


async def test_akun_esa_office_ditandai_di_daftar_dan_admin_opd_diatur_admin(
        db: Any, dunia: Dunia, pihak: Pihak, klien: Any) -> None:
    """Akun yang masuk lewat Esa Office tampil dengan ``esa_office`` (tanpa sandi lokal) dan bukan Admin OPD;
    adminlah yang menetapkannya -- bendera itu tak datang dari Esa Office."""
    esa = await buat_pengguna(db, "asn_esa", opd=dunia.opd["DINKES"], sandi=None,
                              identity_provider="esa-office", external_subject="sub-asn-1")
    daftar = {a["username"]: a for a in (await pihak.vr.get("/api/akun-opd")).json()}
    assert daftar["asn_esa"]["esa_office"] is True and daftar["asn_esa"]["is_admin_opd"] is False
    assert daftar["uji_dinkes"]["esa_office"] is False                              # akun sandi lokal

    r = await pihak.vr.put(f"/api/akun-opd/{esa.id}/admin-opd", {"is_admin_opd": True})
    assert r.status_code == 200 and r.json()["esa_office"] is True and r.json()["is_admin_opd"] is True
    assert (await (await masuk(klien, "uji_dinkes")).get("/api/auth/saya")).json()["is_admin_opd"] is True
