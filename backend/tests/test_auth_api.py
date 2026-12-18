"""Login lokal dan token akses (``/api/auth/masuk``, ``/api/auth/saya``), hash kata sandi, CORS, dan
seluruh permukaan API.

Dua uji di bawah "permukaan API" tidak butuh basis data: aplikasi dibangun dengan pabrik sesi kosong,
jadi rute yang menyentuh basis data sebelum memeriksa login jatuh sebagai 500 dan ketahuan. Selebihnya
perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``) dan dilewati tanpa itu.
"""
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest

from app import konstanta as k
from app.config import Settings
from tests.conftest_db import SANDI
from tests.fabrik import Api, ambil, buat_pengguna, hitung, masuk

PESAN_SALAH = {"detail": "Nama pengguna atau kata sandi salah."}

# Rute yang sengaja terbuka untuk pengunjung yang belum masuk.
PUBLIK = {("POST", "/api/auth/masuk"), ("GET", "/api/auth/opsi"), ("GET", "/api/auth/esa/mulai"),
          ("GET", "/api/auth/esa/callback"), ("POST", "/api/auth/esa/tukar"),
          ("GET", "/api/health"), ("HEAD", "/api/health")}      # pemeriksaan hidup untuk pinger dan Docker

# Seluruh rute yang tampil di OpenAPI (mulai/callback Esa Office sengaja tersembunyi: navigasi browser).
# Dipakai frontend (frontend/src/api.ts); rute yang hilang diam-diam berarti layar yang rusak.
PERMUKAAN_API = {
    "DELETE /api/inovasi/{inovasi_id}",
    "DELETE /api/inovasi/{inovasi_id}/nilai/{indikator_id}/berkas/{berkas_id}",
    "DELETE /api/spd/{indikator_id}/berkas/{berkas_id}",
    "DELETE /api/spd-opd/{indikator_id}/berkas/{berkas_id}",
    "GET /api/akun-opd", "GET /api/auth/opsi", "GET /api/auth/saya", "GET /api/ekspor/iga",
    "GET /api/health", "GET /api/indikator", "GET /api/inovasi", "GET /api/inovasi/{inovasi_id}",
    "GET /api/opd",
    "GET /api/periode", "GET /api/spd", "GET /api/spd-opd", "GET /api/statistik/opd",
    "GET /api/statistik/ringkasan",
    "POST /api/akun-opd", "POST /api/akun-opd/{user_id}/aktifkan",
    "POST /api/akun-opd/{user_id}/nonaktifkan", "POST /api/akun-opd/{user_id}/reset-sandi",
    "POST /api/auth/esa/tukar", "POST /api/auth/masuk", "POST /api/inovasi",
    "POST /api/inovasi/ekspor", "POST /api/inovasi/ekspor-rekap",
    "POST /api/inovasi/{inovasi_id}/ajukan",
    "POST /api/inovasi/{inovasi_id}/nilai/{indikator_id}/berkas",
    "POST /api/inovasi/{inovasi_id}/nilai/{indikator_id}/verifikasi",
    "POST /api/inovasi/{inovasi_id}/verifikasi", "POST /api/spd/{indikator_id}/berkas",
    "POST /api/spd-opd/{indikator_id}/berkas", "POST /api/spd-opd/{indikator_id}/verifikasi",
    "PUT /api/akun-opd/{user_id}/admin-opd",
    "PUT /api/inovasi/{inovasi_id}", "PUT /api/inovasi/{inovasi_id}/nilai/{indikator_id}",
    "PUT /api/spd/{indikator_id}", "PUT /api/spd-opd/{indikator_id}",
}


# ------------------------------------------------------------------ permukaan API (tanpa basis data)

@pytest.fixture
def app_tanpa_db(cfg: Settings) -> Any:
    """Aplikasi sungguhan dengan pabrik sesi tanpa mesin: aman selama rute tidak menyentuh basis data."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.main import create_app
    from app.storage import PenyimpananLokal

    return create_app(cfg, session_factory=async_sessionmaker(), penyimpanan=PenyimpananLokal(cfg.media_root))


def rute_api(app: Any) -> list[tuple[str, str]]:
    """Semua (metode, path) rute ``/api``, termasuk yang disembunyikan dari OpenAPI.

    FastAPI baru tidak lagi meratakan ``include_router`` ke ``app.routes`` (isinya satu objek pembungkus);
    ``iter_route_contexts`` yang meratakannya. FastAPI lama sudah rata, jadi ``app.routes`` dipakai langsung.
    """
    from fastapi.routing import APIRoute

    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:
        rute = list(app.routes)
    else:
        rute = list(iter_route_contexts(app.routes))
    return [(metode, r.path) for r in rute
            if isinstance(getattr(r, "original_route", r), APIRoute) and r.path.startswith("/api/")
            for metode in sorted(r.methods)]


def test_permukaan_openapi_tidak_berubah_diam_diam(app_tanpa_db: Any) -> None:
    skema = app_tanpa_db.openapi()
    assert skema["info"]["title"] == "SANDO Rote Ndao"
    aktual = {f"{metode.upper()} {path}" for path, isi in skema["paths"].items() for metode in isi
              if metode in {"get", "post", "put", "patch", "delete"}}
    assert aktual - PERMUKAAN_API == set(), "rute baru (tambahkan ke PERMUKAAN_API bila disengaja)"
    assert PERMUKAAN_API - aktual == set(), "rute hilang (frontend masih memakainya?)"


async def test_semua_rute_non_publik_wajib_login(app_tanpa_db: Any) -> None:
    """Rute baru yang lupa memasang dependensi login langsung ketahuan di sini."""
    import httpx

    rute = rute_api(app_tanpa_db)
    # ditambah mulai dan callback yang tersembunyi, serta HEAD /api/health (OpenAPI tidak menghitung HEAD)
    assert len(rute) == len(PERMUKAAN_API) + 3
    transport = httpx.ASGITransport(app=app_tanpa_db)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as klien:
        for metode, path in rute:
            if (metode, path) in PUBLIK:
                continue
            r = await klien.request(metode, re.sub(r"\{[^}]+\}", "1", path))       # tanpa token dan tanpa isi
            assert r.status_code == 401, (metode, path, r.status_code, r.text[:100])
            assert r.headers["www-authenticate"] == "Bearer", (metode, path)


# ------------------------------------------------------------------ data

@pytest.fixture
async def opd(db: Any) -> Any:
    from app.models import OPD

    baris = OPD(kode="UJIAUTH", nama="Dinas Uji Auth")
    db.add(baris)
    await db.commit()
    return baris


async def kode_masuk(klien: Any, username: str, sandi: str) -> int:
    r = await klien.post("/api/auth/masuk", json={"username": username, "password": sandi})
    return int(r.status_code)


def buat_token_uji(cfg: Settings, **ubah: Any) -> str:
    """Token akses HS256 berbentuk sama dengan ``app.security.buat_token``; ``ubah`` menimpa/membuang
    (nilai ``None`` = bidang dibuang) isi muatannya."""
    muatan: dict[str, Any] = {"sub": "1", "peran": k.OPERATOR, "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    muatan.update(ubah)
    return jwt.encode({n: v for n, v in muatan.items() if v is not None}, cfg.secret_key, algorithm="HS256")


# ------------------------------------------------------------------ masuk

async def test_masuk_berhasil_mengembalikan_token_yang_sah(db: Any, opd: Any, klien: Any, cfg: Settings) -> None:
    from app.models import LogAktivitas, Pengguna

    u = await buat_pengguna(db, "uji_op", opd=opd, nama="Operator Uji", email="op@uji.go.id")
    sebelum = datetime.now(timezone.utc)
    r = await klien.post("/api/auth/masuk", json={"username": "uji_op", "password": SANDI})
    assert r.status_code == 200, r.text[:200]
    isi = r.json()
    assert set(isi) == {"akses", "kedaluwarsa"}

    # bentuk token sama dengan versi Django: {sub, peran, exp}, HS256
    muatan = jwt.decode(isi["akses"], cfg.secret_key, algorithms=["HS256"])
    assert muatan["sub"] == str(u.id) and muatan["peran"] == k.OPERATOR
    exp = datetime.fromtimestamp(muatan["exp"], timezone.utc)
    umur = timedelta(hours=cfg.token_jam)
    assert sebelum + umur - timedelta(seconds=5) <= exp <= datetime.now(timezone.utc) + umur + timedelta(seconds=5)
    assert abs((datetime.fromisoformat(isi["kedaluwarsa"]) - exp).total_seconds()) < 1

    saya = (await Api(klien, isi["akses"]).get("/api/auth/saya")).json()
    assert saya == {"id": u.id, "username": "uji_op", "nama": "Operator Uji", "peran": "operator",
                    "bisa_verifikasi": False, "is_admin_opd": False,
                    "opd": {"id": opd.id, "kode": "UJIAUTH", "nama": "Dinas Uji Auth"}}
    baris = await ambil(db, Pengguna, Pengguna.username == "uji_op")
    assert baris.terakhir_masuk is not None and abs((baris.terakhir_masuk - sebelum).total_seconds()) < 60
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "masuk", LogAktivitas.pengguna_id == u.id) == 1


async def test_profil_tanpa_opd_dan_nama_kosong(db: Any, klien: Any) -> None:
    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    saya = (await (await masuk(klien, "uji_admin")).get("/api/auth/saya")).json()
    assert saya["opd"] is None and saya["nama"] == "uji_admin"               # nama kosong -> username
    assert saya["peran"] == "admin" and saya["bisa_verifikasi"] is True


async def test_kata_sandi_unicode_dan_panjang_maksimum(db: Any, klien: Any) -> None:
    for username, sandi in (("uji_unicode", "Sandi-Ünïcode-🔑-2026"), ("uji_panjang", "x" * 1024)):
        await buat_pengguna(db, username, sandi=sandi)
        assert await kode_masuk(klien, username, sandi) == 200
        assert await kode_masuk(klien, username, sandi[:-1]) == 401


async def test_kegagalan_masuk_tidak_bisa_dibedakan(db: Any, opd: Any, klien: Any) -> None:
    from app.models import LogAktivitas, Pengguna

    await buat_pengguna(db, "uji_op", opd=opd)
    await buat_pengguna(db, "uji_nonaktif", opd=opd, is_active=False)
    await buat_pengguna(db, "uji_tanpa_sandi", opd=opd, sandi=None)             # seperti akun dari Esa Office
    percobaan = [("uji_tak_ada", SANDI), ("uji_op", "sandi-salah"), ("uji_op", ""),
                 ("uji_nonaktif", SANDI), ("uji_tanpa_sandi", SANDI), ("uji_tanpa_sandi", "")]
    for username, sandi in percobaan:
        r = await klien.post("/api/auth/masuk", json={"username": username, "password": sandi})
        assert r.status_code == 401 and r.json() == PESAN_SALAH, (username, sandi)
    assert await hitung(db, LogAktivitas, LogAktivitas.aksi == "masuk") == 0     # gagal tidak tercatat sebagai masuk
    assert await hitung(db, Pengguna, Pengguna.terakhir_masuk.is_not(None)) == 0


@pytest.mark.parametrize("isi", [
    {}, {"username": "uji_op"}, {"password": SANDI}, {"username": None, "password": SANDI},
    {"username": "u" * 151, "password": SANDI}, {"username": "uji_op", "password": "x" * 1025}],
    ids=["kosong", "tanpa_sandi", "tanpa_username", "username_null", "username_terlalu_panjang",
         "sandi_terlalu_panjang"])
async def test_badan_masuk_cacat_ditolak_validasi(klien: Any, isi: dict[str, Any]) -> None:
    r = await klien.post("/api/auth/masuk", json=isi)
    assert r.status_code == 422


async def test_galat_validasi_tidak_memantulkan_isian_pengguna(klien: Any) -> None:
    """Galat 422 bawaan FastAPI memuat ``input``; kata sandi yang dikirim tidak boleh ikut dipantulkan."""
    r = await klien.post("/api/auth/masuk", json={"username": "u" * 151, "password": "rahasia-unik-123"})
    assert r.status_code == 422
    assert "rahasia-unik-123" not in r.text and "input" not in r.text
    detail = r.json()["detail"]
    assert detail and all(set(e) == {"type", "loc", "msg"} for e in detail)
    assert ["body", "username"] in [e["loc"] for e in detail]


async def test_badan_masuk_bukan_json_ditolak(klien: Any) -> None:
    r = await klien.post("/api/auth/masuk", content=b"bukan json", headers={"content-type": "application/json"})
    assert r.status_code == 422


@pytest.mark.parametrize("username", ["uji_op", "uji_tak_ada"])
async def test_surrogate_pada_kata_sandi_bukan_galat_server(db: Any, opd: Any, klien: Any, username: str) -> None:
    """JSON ``"\\ud800"`` menghasilkan str yang tak bisa dikodekan ke UTF-8; pustaka hash akan melempar
    ``UnicodeEncodeError`` (HTTP 500) bila dibiarkan sampai ke sana."""
    await buat_pengguna(db, "uji_op", opd=opd)
    r = await klien.post("/api/auth/masuk", headers={"content-type": "application/json"},
                         content=('{"username": "%s", "password": "\\ud800"}' % username).encode())
    assert r.status_code in (401, 422), r.text[:200]            # 422 bila FastAPI menolaknya lebih awal; yang penting bukan 500


# ------------------------------------------------------------------ hash kata sandi

async def test_hash_pbkdf2_django_diterima_lalu_diganti_argon2(db: Any, klien: Any) -> None:
    from app.django_hash import buat_hash_django
    from app.models import Pengguna

    lama = buat_hash_django(SANDI, "garamuji", iterasi=1000)
    db.add(Pengguna(username="uji_lama", password_hash=lama))
    await db.commit()

    assert await kode_masuk(klien, "uji_lama", "sandi-salah") == 401
    assert (await ambil(db, Pengguna, Pengguna.username == "uji_lama")).password_hash == lama   # tak berubah

    assert await kode_masuk(klien, "uji_lama", SANDI) == 200
    baru = (await ambil(db, Pengguna, Pengguna.username == "uji_lama")).password_hash
    assert baru.startswith("$argon2") and baru != lama                      # diganti begitu terbukti benar

    assert await kode_masuk(klien, "uji_lama", SANDI) == 200                 # hash baru bekerja
    assert (await ambil(db, Pengguna, Pengguna.username == "uji_lama")).password_hash == baru
    assert await kode_masuk(klien, "uji_lama", "sandi-salah") == 401


@pytest.mark.parametrize("hash_rusak", [
    "bukan-hash", "pbkdf2_sha256$abc$garam$xyz", "pbkdf2_sha256$99999999999$garam$xyz", "pbkdf2_sha256$1000$garam",
    "pbkdf2_sha256$0$garam$xyz"],
    ids=["tak_dikenal", "iterasi_bukan_angka", "iterasi_kelewat_besar", "bagian_kurang", "iterasi_nol"])
async def test_hash_rusak_ditolak_tanpa_galat_server(db: Any, klien: Any, hash_rusak: str) -> None:
    from app.models import Pengguna

    db.add(Pengguna(username="uji_rusak", password_hash=hash_rusak))
    await db.commit()
    r = await klien.post("/api/auth/masuk", json={"username": "uji_rusak", "password": SANDI})
    assert r.status_code == 401 and r.json() == PESAN_SALAH


async def test_login_lokal_dibatasi_hanya_untuk_admin_dan_superuser(
        db: Any, opd: Any, buat_klien: Callable[..., Any]) -> None:
    await buat_pengguna(db, "uji_op", opd=opd)
    await buat_pengguna(db, "uji_verif", peran=k.VERIFIKATOR, opd=opd)
    await buat_pengguna(db, "uji_admin", peran=k.ADMIN)
    await buat_pengguna(db, "uji_super", opd=opd, is_superuser=True)
    await buat_pengguna(db, "uji_admin_nonaktif", peran=k.ADMIN, is_active=False)
    klien = buat_klien(esa=True, esa_login_lokal=False)
    assert await kode_masuk(klien, "uji_op", SANDI) == 401
    assert await kode_masuk(klien, "uji_verif", SANDI) == 401
    assert await kode_masuk(klien, "uji_admin_nonaktif", SANDI) == 401
    assert await kode_masuk(klien, "uji_admin", SANDI) == 200
    assert await kode_masuk(klien, "uji_super", SANDI) == 200
    # login lokal terbuka kembali bila SSO mati atau pembatasan dicabut
    for lain in (buat_klien(), buat_klien(esa=True)):
        assert await kode_masuk(lain, "uji_op", SANDI) == 200
        assert await kode_masuk(lain, "uji_verif", SANDI) == 200


# ------------------------------------------------------------------ token akses

async def test_token_yang_sah_diterima(db: Any, opd: Any, klien: Any, cfg: Settings) -> None:
    u = await buat_pengguna(db, "uji_op", opd=opd)
    r = await Api(klien, buat_token_uji(cfg, sub=str(u.id))).get("/api/auth/saya")
    assert r.status_code == 200 and r.json()["username"] == "uji_op"


@pytest.mark.parametrize("ubah", [
    {"exp": datetime.now(timezone.utc) - timedelta(seconds=5)},       # sudah kedaluwarsa
    {"exp": None},                                                    # tanpa masa berlaku
    {"sub": None},                                                    # tanpa pemilik
    {"sub": "bukan-angka"}, {"sub": "999999"},                        # pemilik tak dikenal
    {"sub": ""}],
    ids=["kedaluwarsa", "tanpa_exp", "tanpa_sub", "sub_bukan_angka", "pengguna_tidak_ada", "sub_kosong"])
async def test_token_cacat_ditolak(db: Any, opd: Any, klien: Any, cfg: Settings, ubah: dict[str, Any]) -> None:
    u = await buat_pengguna(db, "uji_op", opd=opd)
    r = await Api(klien, buat_token_uji(cfg, **{"sub": str(u.id), **ubah})).get("/api/auth/saya")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert r.json() == {"detail": "Unauthorized"}


async def test_token_dengan_kunci_atau_algoritma_lain_ditolak(db: Any, opd: Any, klien: Any, cfg: Settings) -> None:
    u = await buat_pengguna(db, "uji_op", opd=opd)
    muatan = {"sub": str(u.id), "peran": k.OPERATOR, "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    tokens = {
        "kunci_lain": jwt.encode(muatan, "kunci-penyerang-" + "y" * 40, algorithm="HS256"),
        "alg_none": jwt.encode(muatan, "", algorithm="none"),                   # tanpa tanda tangan sama sekali
        "algoritma_lain": jwt.encode(muatan, cfg.secret_key, algorithm="HS384"),
        "bukan_jwt": "bukan.jwt.sama-sekali",
        "kosong": "x",
    }
    for nama, token in tokens.items():
        r = await Api(klien, token).get("/api/auth/saya")
        assert r.status_code == 401, nama


@pytest.mark.parametrize("kepala", [
    {}, {"Authorization": ""}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "},
    {"Authorization": "Basic dXNlcjpwYXNz"}, {"Authorization": "bearer"}],
    ids=["tanpa_kepala", "kepala_kosong", "tanpa_token", "token_kosong", "skema_basic", "skema_saja"])
async def test_kepala_authorization_yang_salah_ditolak(klien: Any, kepala: dict[str, str]) -> None:
    r = await klien.get("/api/auth/saya", headers=kepala)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


async def test_token_di_query_string_tidak_dipakai(db: Any, opd: Any, klien: Any) -> None:
    await buat_pengguna(db, "uji_op", opd=opd)
    token = (await klien.post("/api/auth/masuk", json={"username": "uji_op", "password": SANDI})).json()["akses"]
    assert (await klien.get("/api/auth/saya", params={"token": token, "access_token": token})).status_code == 401
    assert (await klien.get("/api/auth/saya", headers={"Authorization": f"bearer {token}"})).status_code == 200


async def test_token_pengguna_yang_dihapus_atau_dinonaktifkan_mati(db: Any, opd: Any, klien: Any) -> None:
    from sqlalchemy import delete

    from app.models import Pengguna

    await buat_pengguna(db, "uji_nonaktif", opd=opd)
    await buat_pengguna(db, "uji_hapus", opd=opd)
    a, b = await masuk(klien, "uji_nonaktif"), await masuk(klien, "uji_hapus")
    assert (await a.get("/api/auth/saya")).status_code == 200 and (await b.get("/api/auth/saya")).status_code == 200
    baris = await ambil(db, Pengguna, Pengguna.username == "uji_nonaktif")
    baris.is_active = False
    await db.execute(delete(Pengguna).where(Pengguna.username == "uji_hapus"))
    await db.commit()
    assert (await a.get("/api/auth/saya")).status_code == 401
    assert (await b.get("/api/auth/saya")).status_code == 401


# ------------------------------------------------------------------ CORS

PRAPERMINTAAN = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}


@pytest.mark.parametrize("asal", ["http://localhost:5173", "http://127.0.0.1:5173", "https://sando-abc123.vercel.app"],
                         ids=["lokal", "ip_lokal", "pratinjau_vercel"])
async def test_praperiksa_cors_dari_asal_yang_dikenal(klien: Any, asal: str) -> None:
    r = await klien.options("/api/auth/masuk", headers={"Origin": asal, **PRAPERMINTAAN})
    assert r.status_code == 200, r.text[:200]
    assert r.headers["access-control-allow-origin"] == asal
    assert {"authorization", "content-type"} <= {h.strip().lower() for h in r.headers["access-control-allow-headers"].split(",")}
    assert "POST" in r.headers["access-control-allow-methods"]


@pytest.mark.parametrize("asal", ["https://penyerang.example", "https://vercel.app.penyerang.example",
                                  "http://sando-abc123.vercel.app", "null"],
                         ids=["asing", "mirip_vercel", "tanpa_tls", "null"])
async def test_praperiksa_cors_dari_asal_asing_ditolak(klien: Any, asal: str) -> None:
    r = await klien.options("/api/auth/masuk", headers={"Origin": asal, **PRAPERMINTAAN})
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


async def test_praperiksa_cors_dengan_kepala_tak_dikenal_ditolak(klien: Any) -> None:
    r = await klien.options("/api/auth/masuk", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-rahasia-penyerang"})
    assert r.status_code == 400


async def test_balasan_ke_asal_asing_tidak_membawa_izin_cors(klien: Any) -> None:
    r = await klien.get("/api/auth/opsi", headers={"Origin": "https://penyerang.example"})
    assert r.status_code == 200                                  # permintaan sampai, tetapi browser tak boleh membacanya
    assert "access-control-allow-origin" not in r.headers
    assert "access-control-allow-credentials" not in r.headers   # token memakai header, bukan cookie


async def test_header_keamanan_standar(klien: Any) -> None:
    r = await klien.get("/api/auth/opsi")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"


async def test_host_asing_ditolak(klien: Any) -> None:
    r = await klien.get("/api/auth/opsi", headers={"Host": "penyerang.example"})
    assert r.status_code == 400                                   # TrustedHostMiddleware


async def test_dokumentasi_api_tersedia(klien: Any) -> None:
    r = await klien.get("/api/openapi.json")
    assert r.status_code == 200 and r.json()["info"]["title"] == "SANDO Rote Ndao"
    assert (await klien.get("/api/docs")).status_code == 200


async def test_rute_tak_dikenal_dibalas_404_json(klien: Any) -> None:
    r = await klien.get("/api/tidak-ada")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    r = await klien.put("/api/auth/masuk", json={})
    assert r.status_code == 405
