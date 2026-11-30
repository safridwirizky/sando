"""Masuk lewat Esa Office (OIDC) dari ujung ke ujung dengan PostgreSQL: cookie sesi, tiket, akun, dan
pemetaan perangkat daerah (``app/esa_akun.py`` dan jembatan HTTP di ``app/routers/auth.py``).

Padanan async ``uji_esa_office.py`` versi Django. Browser pegawai diperankan
``tests.fabrik_esa.Browser`` di depan SANDO dan Esa Office tiruan (``tests/idp_palsu.py``, ID token
RS256/ES256 sungguhan), tanpa jaringan. Protokolnya sendiri (discovery, JWKS, validasi ID token, PKCE)
diuji tanpa basis data di ``test_esa_office.py``; di sini yang diuji akibatnya pada basis data dan pada
browser. Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di
sini dilewati.
"""
import asyncio
import hashlib
import hmac
from collections.abc import Callable
from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import parse_qs, quote, quote_plus, urlsplit

import jwt
import pytest

from app import konstanta as k
from app.config import Settings
from app.esa_office import NAMA_COOKIE, PENYEDIA, TiketTidakValid
from tests.conftest_db import SANDI
from tests.fabrik import Api, ambil, buat_pengguna, hitung, masuk
from tests.fabrik_esa import FRONTEND, Browser, Jejak, galat
from tests.idp_palsu import IdP, json_balasan, s256, verifier_baru

# Identitas contoh di Esa Office tiruan (NIP berawalan 99900 supaya mudah dikenali).
SUB_BUDI, NIP_BUDI = "uji-esa-budi", "999000000000000001"
SUB_SARI, NIP_SARI = "uji-esa-sari", "999000000000000002"
SUB_LAMA, NIP_LAMA = "uji-esa-lama", "999000000000000003"
SUB_VERIF, NIP_VERIF = "uji-esa-verif", "999000000000000004"
SUB_GAIB, NIP_GAIB = "uji-esa-gaib", "999000000000000005"
PD_A = {"id": "uji-pd-a", "name": "Dinas Uji Esa A"}
PD_B = {"id": "uji-pd-b", "name": "Dinas Uji Esa B"}
PD_GAIB = {"id": "uji-pd-gaib", "name": "Dinas Gaib Uji"}
SANDI_AKUN = "SandiPanjang123"         # lolos kebijakan kata sandi (10 karakter atau lebih, bukan angka semua)


# ------------------------------------------------------------------ data dan pembantu

@pytest.fixture
async def opd(db: Any, idp: IdP) -> dict[str, Any]:
    """Dua OPD uji yang belum dipetakan ke Esa Office, dan lima pegawai contoh di Esa Office tiruan:
    Budi dan Lama di OPD A, Sari di OPD B, Verif di OPD A, dan Gaib di perangkat daerah tak dikenal."""
    from app.models import OPD

    a, b = OPD(kode="UJIESA-A", nama=PD_A["name"]), OPD(kode="UJIESA-B", nama=PD_B["name"])
    db.add_all([a, b])
    await db.commit()
    for sub, nip, nama, pd in (
            (SUB_BUDI, NIP_BUDI, "Budi Uji", PD_A), (SUB_SARI, NIP_SARI, "Sari Uji", PD_B),
            (SUB_LAMA, NIP_LAMA, "Lama Uji", PD_A), (SUB_VERIF, NIP_VERIF, "Verif Uji", PD_A),
            (SUB_GAIB, NIP_GAIB, "Gaib Uji", PD_GAIB)):
        idp.pengguna[sub] = {"name": nama, "nip": nip, "phone_number": "081200000000",
                             "email": f"{sub}@example.go.id", "perangkat_daerah": dict(pd)}
    return {"A": a, "B": b}


def browser_baru(buat_klien: Callable[..., Any], idp: IdP, **setelan: Any) -> Browser:
    """Satu browser pegawai (cookie jar sendiri) di depan aplikasi yang SSO-nya menyala."""
    return Browser(buat_klien(esa=True, **setelan), idp)


@pytest.fixture
def peramban(buat_klien: Callable[..., Any], idp: IdP) -> Browser:
    return browser_baru(buat_klien, idp)


def fragmen(r: Any) -> dict[str, list[str]]:
    return parse_qs(urlsplit(r.headers["location"]).fragment)


def cookie_sesi(r: Any) -> Any:
    """Morsel cookie sesi login dari kepala Set-Cookie balasan ``r``, atau None."""
    for baris in r.headers.get_list("set-cookie"):
        cookie: SimpleCookie = SimpleCookie()
        cookie.load(baris)
        if NAMA_COOKIE in cookie:
            return cookie[NAMA_COOKIE]
    return None


def isi_cookie(cfg: Settings, nilai: str) -> dict[str, Any]:
    """Isi cookie sesi login yang sudah diverifikasi tanda tangannya. Kunci turunannya ditulis ulang di
    sini (seperti di ``test_esa_office.py``) supaya uji ini ikut mengunci formatnya."""
    kunci = hmac.new(cfg.secret_key.encode("utf-8"), b"sando.esa-office.oidc", hashlib.sha256).digest()
    return dict(jwt.decode(nilai, kunci, algorithms=["HS256"], audience="sando-esa-cookie"))


async def balikan_esa(peramban: Browser, sub: str | None, verifier: str | None = None) -> dict[str, str]:
    """Mulai login lewat ``peramban`` lalu setujui di Esa Office tiruan. Hasilnya parameter yang akan dibawa
    browser ke /callback (``code`` dan ``state``, atau ``error``)."""
    peramban.idp.masuk_sebagai = sub
    mulai = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier or verifier_baru()))
    assert mulai.status_code == 302, mulai.text[:200]
    dari_esa = peramban.idp.browser_ke(mulai.headers["location"])
    assert dari_esa.status == 302, dari_esa.status
    return {n: v[-1] for n, v in parse_qs(urlsplit(dari_esa.header["Location"]).query, keep_blank_values=True).items()}


async def akun(db: Any, sub: str) -> Any:
    """Akun SANDO yang tertaut ke ``sub`` di Esa Office (OPD-nya ikut dimuat), dibaca ulang dari basis data."""
    from sqlalchemy.orm import joinedload

    from app.models import Pengguna

    return await ambil(db, Pengguna, Pengguna.identity_provider == PENYEDIA, Pengguna.external_subject == sub,
                       muat=(joinedload(Pengguna.opd),))


async def akun_lokal(db: Any, username: str) -> Any:
    from sqlalchemy.orm import joinedload

    from app.models import Pengguna

    return await ambil(db, Pengguna, Pengguna.username == username, muat=(joinedload(Pengguna.opd),))


async def opd_dari(db: Any, kode: str) -> Any:
    from app.models import OPD

    return await ambil(db, OPD, OPD.kode == kode)


async def jumlah_log(db: Any, aksi: str, pengguna: Any = None) -> int:
    from app.models import LogAktivitas

    kondisi = [LogAktivitas.aksi == aksi]
    if pengguna is not None:
        kondisi.append(LogAktivitas.pengguna_id == pengguna.id)
    return await hitung(db, LogAktivitas, *kondisi)


async def melanggar(db: Any, buat: Callable[[], Any]) -> bool:
    """True bila menyimpan ``buat()`` melanggar batasan basis data. Dikerjakan dalam savepoint, jadi sesi
    tetap bisa dipakai sesudahnya."""
    from sqlalchemy.exc import IntegrityError

    try:
        async with db.begin_nested():
            db.add(buat())
            await db.flush()
    except IntegrityError:
        return True
    return False


# ------------------------------------------------------------------ pilihan cara masuk

async def test_opsi_cara_masuk(buat_klien: Callable[..., Any]) -> None:
    async def opsi(**ubah: Any) -> Any:
        r = await buat_klien(esa=True, **ubah).get("/api/auth/opsi")
        assert r.status_code == 200, r.text[:200]
        return r.json()

    assert await opsi() == {"esa_office": True, "login_lokal": True}
    assert await opsi(esa_login_lokal=False) == {"esa_office": True, "login_lokal": False}
    # SSO mati: tombol Esa Office tidak tampil dan pembatasan sandi lokal tidak berlaku
    assert await opsi(esa_issuer="", esa_login_lokal=False) == {"esa_office": False, "login_lokal": True}


async def test_mulai_menolak_bila_sso_mati(klien: Any) -> None:
    r = await klien.get("/api/auth/esa/mulai", params={"tantangan": s256(verifier_baru())})
    assert r.status_code == 404
    assert "Esa Office" in r.json()["detail"]


# ------------------------------------------------------------------ /auth/esa/mulai

async def test_mulai_mengalihkan_ke_esa_office(opd: Any, peramban: Browser, idp: IdP) -> None:
    verifier = verifier_baru()
    r = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier))
    assert r.status_code == 302
    lokasi = r.headers["location"]
    assert lokasi.startswith(idp.issuer + "/authorize?")
    q = {n: v[-1] for n, v in parse_qs(urlsplit(lokasi).query).items()}
    assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
    assert q["client_id"] == idp.CLIENT_ID and q["redirect_uri"] == idp.redirect_uri
    assert "openid" in q["scope"].split()
    assert len(q["state"]) >= 32 and len(q["nonce"]) >= 32 and len(q["code_challenge"]) == 43
    assert "prompt" not in q
    # rahasia klien dan milik frontend tidak ikut ke Esa Office
    for rahasia in (idp.CLIENT_SECRET, quote(idp.CLIENT_SECRET, safe=""), quote_plus(idp.CLIENT_SECRET),
                    verifier, s256(verifier)):
        assert rahasia not in lokasi
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"


async def test_mulai_ulang_menambah_prompt_login(opd: Any, peramban: Browser) -> None:
    r = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier_baru()), ulang="1")
    q = {n: v[-1] for n, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert r.status_code == 302 and q["prompt"] == "login"


async def test_cookie_sesi_login(opd: Any, peramban: Browser, cfg: Settings) -> None:
    verifier = verifier_baru()
    r = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier))
    cookie = cookie_sesi(r)
    assert cookie is not None
    assert cookie["httponly"] and cookie["samesite"].lower() == "lax"
    assert cookie["path"] == "/api/auth/esa/" and cookie["max-age"] == "600"
    assert not cookie["secure"]                       # setelan uji: debug menyala, HTTP lokal
    isi = isi_cookie(cfg, cookie.value)
    assert {"s", "n", "v", "t"} <= set(isi)
    assert isi["t"] == s256(verifier)                 # hanya tantangan frontend yang ikut, bukan verifier-nya
    assert verifier not in cookie.value and isi["v"] != verifier
    q = {n: v[-1] for n, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert isi["s"] == q["state"] and isi["n"] == q["nonce"]
    assert q["code_challenge"] == s256(isi["v"])      # PKCE ke Esa Office memakai verifier milik server


async def test_cookie_sesi_secure_di_luar_mode_debug(opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    peramban = browser_baru(buat_klien, idp, debug=False, ssl_redirect=False)
    r = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier_baru()))
    assert r.status_code == 302
    assert cookie_sesi(r)["secure"]


@pytest.mark.parametrize("param", [{}, {"tantangan": "abc"}, {"tantangan": "!" * 43}],
                         ids=["tanpa_tantangan", "tantangan_pendek", "bukan_base64url"])
async def test_mulai_dengan_tantangan_salah_kembali_ke_frontend(
        opd: Any, peramban: Browser, idp: IdP, param: dict[str, str]) -> None:
    r = await peramban.get("/api/auth/esa/mulai", **param)
    assert r.status_code == 302
    assert r.headers["location"] == FRONTEND + "#esa_galat=gagal"
    assert cookie_sesi(r) is None and NAMA_COOKIE not in peramban.klien.cookies
    assert idp.rekam == []                            # ditolak sebelum Esa Office dihubungi sama sekali


async def test_mulai_saat_esa_office_tak_terjangkau(opd: Any, peramban: Browser, idp: IdP) -> None:
    idp.putus = True
    r = await peramban.get("/api/auth/esa/mulai", tantangan=s256(verifier_baru()))
    assert r.status_code == 302
    assert r.headers["location"] == FRONTEND + "#esa_galat=tidak_tersedia"      # kode tetap, tanpa teks galat
    assert cookie_sesi(r) is None


# ------------------------------------------------------------------ login pertama

async def test_login_pertama_membuat_akun_operator(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    from app.models import TiketMasuk

    r, verifier, frag = await peramban.alur(SUB_BUDI)
    lokasi = r.headers["location"]
    assert r.status_code == 302 and lokasi.startswith(FRONTEND + "#esa_tiket=")
    assert "?" not in lokasi and list(frag) == ["esa_tiket"]           # tiket di fragmen (#), bukan di query
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert idp.CLIENT_SECRET not in lokasi and "code=" not in lokasi and "state=" not in lokasi
    hapus = cookie_sesi(r)                                             # cookie sesi sekali pakai
    assert hapus is not None and not hapus.value and hapus["max-age"] == "0"
    assert NAMA_COOKIE not in peramban.klien.cookies

    tiket = frag["esa_tiket"][0]
    assert await hitung(db, TiketMasuk, TiketMasuk.sidik == tiket) == 0          # tiket itu sendiri tak disimpan
    assert await hitung(db, TiketMasuk, TiketMasuk.sidik == hashlib.sha256(tiket.encode()).hexdigest(),
                        TiketMasuk.tantangan == s256(verifier)) == 1             # hanya SHA-256 dan pengikatnya

    t = await peramban.tukar(tiket, verifier)
    assert t.status_code == 200, t.text[:200]
    token = t.json()["akses"]
    assert token and t.json()["kedaluwarsa"]
    u = await akun(db, SUB_BUDI)
    assert await hitung(db, TiketMasuk, TiketMasuk.pengguna_id == u.id) == 0     # tiket sudah terpakai

    saya = await peramban.profil(token)
    assert saya["peran"] == "operator" and saya["bisa_verifikasi"] is False
    assert saya["opd"]["kode"] == "UJIESA-A" and saya["nama"] == "Budi Uji" and saya["username"] == NIP_BUDI
    assert u.username == NIP_BUDI and u.nama == "Budi Uji" and u.nip == NIP_BUDI
    assert u.peran == k.OPERATOR and not u.is_staff and not u.is_superuser and u.is_active
    assert u.password_hash is None and not u.punya_sandi_lokal                   # tanpa kata sandi lokal
    assert u.terakhir_masuk is not None
    assert (await opd_dari(db, "UJIESA-A")).esa_id == PD_A["id"]                 # dipasangkan saat login pertama
    assert await jumlah_log(db, "buat akun via Esa Office", u) == 1
    assert await jumlah_log(db, "petakan OPD Esa Office") == 1
    assert await jumlah_log(db, "masuk", u) == 1

    ulang = await peramban.tukar(tiket, verifier)                                # tiket hanya berlaku sekali
    assert ulang.status_code == 401 and "akses" not in ulang.json()
    assert ulang.json()["detail"] == TiketTidakValid.pesan


async def test_login_berikutnya_memakai_akun_yang_sama_dan_nama_mengikuti_esa_office(
        db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    from app.models import Pengguna

    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token
    idp.pengguna[SUB_BUDI]["name"] = "Budi Uji Baru"
    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token
    assert await hitung(db, Pengguna, Pengguna.external_subject == SUB_BUDI) == 1
    assert (await akun(db, SUB_BUDI)).nama == "Budi Uji Baru"
    assert await jumlah_log(db, "buat akun via Esa Office") == 1                 # akunnya dibuat sekali saja


# ------------------------------------------------------------------ tiket terikat ke browser

async def test_tiket_penyerang_tidak_berlaku_di_browser_korban(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    """Login CSRF: penyerang punya akun Esa Office yang sah, menyelesaikan login di browsernya sendiri, lalu
    menyuruh korban membuka ``https://sando/#esa_tiket=<tiket penyerang>``."""
    from app.models import TiketMasuk

    penyerang, korban = browser_baru(buat_klien, idp), browser_baru(buat_klien, idp)
    _, v_penyerang, frag = await penyerang.alur(SUB_SARI)
    tiket_penyerang = frag["esa_tiket"][0]
    r = await korban.tukar(tiket_penyerang, verifier_baru())          # verifier di browser korban bukan miliknya
    assert r.status_code == 401 and "akses" not in r.json()
    # setiap percobaan menghanguskan tiket: pemilik aslinya pun tak bisa memakainya lagi
    assert (await penyerang.tukar(tiket_penyerang, v_penyerang)).status_code == 401
    assert await hitung(db, TiketMasuk) == 0


async def test_pemilik_login_menukar_tiketnya(opd: Any, peramban: Browser) -> None:
    _, verifier, frag = await peramban.alur(SUB_SARI)
    r = await peramban.tukar(frag["esa_tiket"][0], verifier)
    assert r.status_code == 200 and r.json()["akses"]


async def test_dua_login_serentak_tidak_tertukar(opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    a, b = browser_baru(buat_klien, idp), browser_baru(buat_klien, idp)
    _, _va, fa = await a.alur(SUB_SARI)
    _, vb, fb = await b.alur(SUB_BUDI)
    assert (await b.tukar(fa["esa_tiket"][0], vb)).status_code == 401           # verifier B tidak membuka tiket A
    assert (await b.tukar(fb["esa_tiket"][0], vb)).status_code == 200           # tetapi membuka tiket B


@pytest.mark.parametrize("verifier", ["", "abc", "x" * 500, "!" * 43],
                         ids=["kosong", "pendek", "terlalu_panjang", "bukan_base64url"])
async def test_verifier_yang_tidak_wajar_ditolak(opd: Any, peramban: Browser, verifier: str) -> None:
    _, _, frag = await peramban.alur(SUB_SARI)
    r = await peramban.tukar(frag["esa_tiket"][0], verifier)
    assert r.status_code == 401 and "akses" not in r.json()


@pytest.mark.parametrize("isi", [
    {"tiket": "x" * 40}, {"verifier": "x" * 43}, {}, {"tiket": "x" * 513, "verifier": "x" * 43},
    {"tiket": "x" * 40, "verifier": "x" * 513}],
    ids=["tanpa_verifier", "tanpa_tiket", "kosong", "tiket_terlalu_panjang", "verifier_terlalu_panjang"])
async def test_badan_tukar_yang_cacat_ditolak_validasi(peramban: Browser, isi: dict[str, str]) -> None:
    r = await peramban.kirim("/api/auth/esa/tukar", isi)
    assert r.status_code == 422


async def test_tiket_kedaluwarsa_ditolak_dan_dibersihkan(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import TiketMasuk, utcnow

    _, verifier, frag = await peramban.alur(SUB_BUDI)
    baris = await ambil(db, TiketMasuk)
    baris.kedaluwarsa = utcnow() - timedelta(seconds=1)
    await db.commit()
    assert (await peramban.tukar(frag["esa_tiket"][0], verifier)).status_code == 401
    # tiket yang sudah lewat waktu dibersihkan saat tiket berikutnya terbit
    _, _, frag2 = await peramban.alur(SUB_SARI)
    assert "esa_tiket" in frag2
    assert await hitung(db, TiketMasuk) == 1


async def test_akun_dinonaktifkan_sebelum_tiket_ditukar(db: Any, opd: Any, peramban: Browser) -> None:
    _, verifier, frag = await peramban.alur(SUB_BUDI)
    u = await akun(db, SUB_BUDI)
    u.is_active = False
    await db.commit()
    r = await peramban.tukar(frag["esa_tiket"][0], verifier)
    assert r.status_code == 401 and "akses" not in r.json()


# ------------------------------------------------------------------ /auth/esa/callback

async def test_callback_tanpa_cookie_sesi_tidak_menukar_kode(
        opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    pemilik, orang_lain = browser_baru(buat_klien, idp), browser_baru(buat_klien, idp)
    balik = await balikan_esa(pemilik, SUB_BUDI)
    r = await orang_lain.get("/api/auth/esa/callback", **balik)                  # tanpa cookie sesi
    assert r.headers["location"] == FRONTEND + "#esa_galat=kedaluwarsa"
    assert idp.permintaan("/token") == []                                        # kodenya tidak ditukar
    # kode itu belum hangus: pemilik cookie masih bisa menyelesaikan loginnya
    ok = await pemilik.get("/api/auth/esa/callback", **balik)
    assert "esa_tiket" in fragmen(ok)


async def test_callback_dengan_state_lain_ditolak_dan_cookie_hangus(opd: Any, peramban: Browser, idp: IdP) -> None:
    balik = await balikan_esa(peramban, SUB_BUDI)
    r = await peramban.get("/api/auth/esa/callback", **{**balik, "state": "state-penyerang"})
    assert r.headers["location"] == FRONTEND + "#esa_galat=kedaluwarsa"
    assert idp.permintaan("/token") == []
    # cookie sesi sekali pakai, berhasil atau tidak: callback yang benar sesudahnya pun ditolak
    r = await peramban.get("/api/auth/esa/callback", **balik)
    assert r.headers["location"] == FRONTEND + "#esa_galat=kedaluwarsa"


async def test_callback_tanpa_parameter_apa_pun_bukan_500(opd: Any, peramban: Browser) -> None:
    r = await peramban.get("/api/auth/esa/callback")
    assert r.status_code == 302 and r.headers["location"] == FRONTEND + "#esa_galat=kedaluwarsa"


async def test_pengguna_membatalkan_di_esa_office(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import Pengguna, TiketMasuk

    _, _, frag = await peramban.alur(None)
    assert galat(frag) == "dibatalkan" and "esa_tiket" not in frag
    assert await hitung(db, Pengguna) == 0 and await hitung(db, TiketMasuk) == 0


async def test_esa_office_gagal_saat_penukaran_kode(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    from app.models import Pengguna, TiketMasuk

    idp.override["/token"] = lambda _r: json_balasan(503, {"error": "temporarily_unavailable"})
    _, _, frag = await peramban.alur(SUB_BUDI)
    assert galat(frag) == "tidak_tersedia" and "esa_tiket" not in frag           # kode tetap, tanpa teks bebas
    assert await hitung(db, Pengguna) == 0 and await hitung(db, TiketMasuk) == 0


@pytest.mark.parametrize("ubah", [
    lambda u: u.pop("name"), lambda u: u.pop("perangkat_daerah"), lambda u: u.update(nip="12ab34")],
    ids=["tanpa_nama", "tanpa_perangkat_daerah", "nip_bukan_angka"])
async def test_identitas_tidak_lengkap_ditolak_tanpa_jejak(
        db: Any, opd: Any, peramban: Browser, idp: IdP, ubah: Callable[[dict[str, Any]], Any]) -> None:
    from app.models import Pengguna, TiketMasuk

    ubah(idp.pengguna[SUB_BUDI])
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "identitas_tidak_lengkap"
    assert await hitung(db, Pengguna) == 0 and await hitung(db, TiketMasuk) == 0
    assert (await opd_dari(db, "UJIESA-A")).esa_id == ""


# ------------------------------------------------------------------ aturan akun

async def test_operator_pindah_opd_mengikuti_esa_office(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token and (await peramban.profil(token))["opd"]["kode"] == "UJIESA-A"
    idp.pengguna[SUB_BUDI]["perangkat_daerah"] = dict(PD_B)
    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token
    u = await akun(db, SUB_BUDI)
    assert u.opd.kode == "UJIESA-B"
    assert (await peramban.profil(token))["opd"]["kode"] == "UJIESA-B"
    assert await jumlah_log(db, "pindah OPD via Esa Office", u) == 1             # perpindahan tercatat
    from app.models import LogAktivitas
    pindah = await ambil(db, LogAktivitas, LogAktivitas.aksi == "pindah OPD via Esa Office")
    assert pindah.ringkasan == "UJIESA-A -> UJIESA-B"
    assert u.peran == k.OPERATOR and not u.is_staff and not u.is_superuser       # peran tak pernah dari Esa Office


async def test_perangkat_daerah_tak_dikenal_ditolak_tanpa_akun(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import Pengguna, TiketMasuk

    token, frag = await peramban.masuk_penuh(SUB_GAIB)
    assert token is None and galat(frag) == "opd_tidak_dikenal"
    assert await akun(db, SUB_GAIB) is None
    assert await hitung(db, Pengguna) == 0 and await hitung(db, TiketMasuk) == 0
    assert (await opd_dari(db, "UJIESA-A")).esa_id == "" and (await opd_dari(db, "UJIESA-B")).esa_id == ""


async def test_pemetaan_otomatis_dimatikan(db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    peramban = browser_baru(buat_klien, idp, esa_petakan_opd_otomatis=False)
    token, frag = await peramban.masuk_penuh(SUB_SARI)
    assert token is None and galat(frag) == "opd_tidak_dikenal" and await akun(db, SUB_SARI) is None
    b = await opd_dari(db, "UJIESA-B")
    assert b.esa_id == ""                                                        # tidak dipetakan diam-diam
    b.esa_id = PD_B["id"]                                                        # admin memetakannya (CLI opd-esa-id)
    await db.commit()
    token, frag = await peramban.masuk_penuh(SUB_SARI)
    assert token is not None, frag
    assert (await akun(db, SUB_SARI)).opd.kode == "UJIESA-B"


async def test_akun_nonaktif_tidak_dihidupkan_lagi_oleh_esa_office(db: Any, opd: Any, peramban: Browser) -> None:
    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token
    u = await akun(db, SUB_BUDI)
    u.is_active = False
    await db.commit()
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "akun_nonaktif"
    assert (await akun(db, SUB_BUDI)).is_active is False


async def test_operator_lama_ditautkan_lewat_nip(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    from app.models import Pengguna

    lama = await buat_pengguna(db, "uji_esa_lama", opd=opd["A"], nip=NIP_LAMA)
    hash_lama = lama.password_hash
    peramban = browser_baru(buat_klien, idp)
    token, frag = await peramban.masuk_penuh(SUB_LAMA)
    assert token is not None, frag
    u = await akun_lokal(db, "uji_esa_lama")
    assert u.id == lama.id and u.username == "uji_esa_lama"                      # akun yang sama, username tetap
    assert u.external_subject == SUB_LAMA and u.identity_provider == PENYEDIA
    assert await hitung(db, Pengguna, Pengguna.nip == NIP_LAMA) == 1
    assert u.nama == "Lama Uji" and u.opd.kode == "UJIESA-A"
    assert await jumlah_log(db, "tautkan akun Esa Office", u) == 1
    assert u.password_hash == hash_lama                                          # kata sandi lokal tidak disentuh
    assert (await masuk(peramban.klien, "uji_esa_lama")).token                   # dan masih bisa dipakai


async def test_verifikator_dengan_sandi_lokal_tidak_ditautkan_otomatis(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    from app.models import LogAktivitas

    await buat_pengguna(db, "uji_esa_verif", peran=k.VERIFIKATOR, opd=opd["B"], nip=NIP_VERIF)
    peramban = browser_baru(buat_klien, idp)
    token, frag = await peramban.masuk_penuh(SUB_VERIF)
    assert token is None and galat(frag) == "belum_ditautkan"
    # login yang ditolak tidak meninggalkan jejak apa pun
    baris = await akun_lokal(db, "uji_esa_verif")
    assert baris.external_subject == "" and baris.identity_provider == "" and baris.nama == ""
    assert (await opd_dari(db, "UJIESA-A")).esa_id == ""
    assert await hitung(db, LogAktivitas) == 0


@pytest.mark.parametrize("terdaftar", [(NIP_VERIF,), (f" {NIP_VERIF} ",), ("111", NIP_VERIF)],
                         ids=["satu_nip", "dengan_spasi", "di_antara_lainnya"])
async def test_nip_yang_didaftarkan_operator_membuat_verifikator_bisa_ditautkan(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP, terdaftar: tuple[str, ...]) -> None:
    verif = await buat_pengguna(db, "uji_esa_verif", peran=k.VERIFIKATOR, opd=opd["B"], nip=NIP_VERIF)
    peramban = browser_baru(buat_klien, idp, esa_tautkan_nip=terdaftar)
    token, frag = await peramban.masuk_penuh(SUB_VERIF)
    assert token is not None, frag
    u = await akun(db, SUB_VERIF)
    assert u.id == verif.id and u.peran == k.VERIFIKATOR and u.opd.kode == "UJIESA-B"   # verifikator tak dipindahkan
    assert (await peramban.profil(token))["bisa_verifikasi"] is True
    assert (await masuk(peramban.klien, "uji_esa_verif")).token                  # kata sandi lokalnya tetap berlaku


async def test_verifikator_tanpa_sandi_lokal_ditautkan_lewat_nip(db: Any, opd: Any, peramban: Browser) -> None:
    await buat_pengguna(db, "uji_esa_verif", peran=k.VERIFIKATOR, opd=opd["B"], nip=NIP_VERIF, sandi=None)
    token, frag = await peramban.masuk_penuh(SUB_VERIF)
    assert token is not None, frag
    assert (await akun(db, SUB_VERIF)).username == "uji_esa_verif"


async def test_opd_tak_dikenal_tidak_menghalangi_verifikator(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    await buat_pengguna(db, "uji_esa_verif", peran=k.VERIFIKATOR, opd=opd["B"], nip=NIP_VERIF)
    idp.pengguna[SUB_VERIF]["perangkat_daerah"] = dict(PD_GAIB)
    peramban = browser_baru(buat_klien, idp, esa_tautkan_nip=(NIP_VERIF,))
    token, frag = await peramban.masuk_penuh(SUB_VERIF)                          # verifikator melihat semua OPD
    assert token is not None, frag
    assert (await akun(db, SUB_VERIF)).opd.kode == "UJIESA-B"


async def test_dua_akun_lokal_ber_nip_sama_membuat_login_ditolak(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import Pengguna

    await buat_pengguna(db, "uji_esa_k1", opd=opd["A"], nip=NIP_BUDI)
    await buat_pengguna(db, "uji_esa_k2", opd=opd["A"], nip=NIP_BUDI)
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "akun_ganda"
    assert await hitung(db, Pengguna, Pengguna.external_subject != "") == 0      # tak satu pun ditautkan
    assert await hitung(db, Pengguna) == 2


async def test_nip_yang_sudah_ditautkan_ke_subject_lain_ditolak(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import Pengguna

    await buat_pengguna(db, "uji_esa_k3", opd=opd["A"], nip=NIP_BUDI, identity_provider=PENYEDIA,
                        external_subject="uji-esa-orang-lain")
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "akun_ganda"
    assert await akun(db, SUB_BUDI) is None and await hitung(db, Pengguna) == 1


async def test_nip_baru_yang_dipakai_akun_lain_tidak_dipindahkan(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    assert (await peramban.masuk_penuh(SUB_BUDI))[0]
    assert (await peramban.masuk_penuh(SUB_SARI))[0]
    idp.pengguna[SUB_SARI]["nip"] = NIP_BUDI                                     # NIP Sari di Esa Office jadi milik Budi
    token, _ = await peramban.masuk_penuh(SUB_SARI)
    assert token                                                                 # login tetap jalan
    assert (await akun(db, SUB_SARI)).nip == NIP_SARI and (await akun(db, SUB_BUDI)).nip == NIP_BUDI


async def test_username_bentrok_memakai_turunan_subject(db: Any, opd: Any, peramban: Browser) -> None:
    await buat_pengguna(db, NIP_BUDI, opd=opd["B"])                              # username sama dengan NIP, tanpa NIP
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is not None, frag
    baru = await akun(db, SUB_BUDI)
    assert baru.username == "esa-" + hashlib.sha256((PENYEDIA + "|" + SUB_BUDI).encode()).hexdigest()[:24]
    assert baru.nip == NIP_BUDI and baru.opd.kode == "UJIESA-A"
    lama = await akun_lokal(db, NIP_BUDI)
    assert lama.id != baru.id and lama.external_subject == "" and lama.opd.kode == "UJIESA-B"   # akun lama tak tersentuh


async def test_login_tanpa_nip(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    del idp.pengguna[SUB_BUDI]["nip"]
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is not None, frag
    u = await akun(db, SUB_BUDI)
    assert u.nip == "" and u.username == "esa-" + hashlib.sha256(SUB_BUDI.encode()).hexdigest()[:16]


@pytest.mark.parametrize("nama_esa", [
    "DINAS  PENDIDIKAN.", "Dinas Pendidikan Kabupaten Rote Ndao", "disdikuji", "ujiesa-c"],
    ids=["huruf_dan_tanda_baca", "imbuhan_wilayah", "singkatan", "kode"])
async def test_nama_perangkat_daerah_dicocokkan_tanpa_peduli_huruf_dan_tanda_baca(
        db: Any, opd: Any, peramban: Browser, idp: IdP, nama_esa: str) -> None:
    from app.models import OPD

    db.add(OPD(kode="UJIESA-C", nama="Dinas Pendidikan", singkatan="DISDIKUJI"))
    await db.commit()
    idp.pengguna[SUB_BUDI]["perangkat_daerah"] = {"id": "uji-pd-c", "name": nama_esa}
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is not None, frag
    assert (await akun(db, SUB_BUDI)).opd.kode == "UJIESA-C"
    assert (await opd_dari(db, "UJIESA-C")).esa_id == "uji-pd-c"


async def test_nama_yang_hanya_mirip_tidak_dipetakan(db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    from app.models import OPD

    db.add(OPD(kode="UJIESA-C", nama="Dinas Pendidikan"))
    await db.commit()
    idp.pengguna[SUB_BUDI]["perangkat_daerah"] = {"id": "uji-pd-c", "name": "Dinas Pendidikan dan Kebudayaan"}
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "opd_tidak_dikenal"                  # tidak ada tebakan "mirip"
    assert (await opd_dari(db, "UJIESA-C")).esa_id == ""


async def test_dua_opd_bernama_sama_tidak_dipetakan_otomatis(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import OPD, Pengguna

    db.add(OPD(kode="UJIESA-C", nama=PD_A["name"]))
    await db.commit()
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "opd_tidak_dikenal"
    assert (await opd_dari(db, "UJIESA-A")).esa_id == "" and (await opd_dari(db, "UJIESA-C")).esa_id == ""
    assert await hitung(db, Pengguna) == 0


async def test_pasangan_opd_yang_sudah_terpasang_tidak_diubah_oleh_login(
        db: Any, opd: Any, peramban: Browser, idp: IdP) -> None:
    assert (await peramban.masuk_penuh(SUB_BUDI))[0]                             # OPD A dipasangkan ke uji-pd-a
    idp.pengguna[SUB_BUDI]["perangkat_daerah"] = {"id": "uji-pd-baru", "name": PD_A["name"]}
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "opd_tidak_dikenal"
    assert (await opd_dari(db, "UJIESA-A")).esa_id == PD_A["id"]                 # perbaikan lewat admin (CLI opd-esa-id)


async def test_opd_nonaktif_tidak_dikenali(db: Any, opd: Any, peramban: Browser) -> None:
    from app.models import Pengguna

    a = await opd_dari(db, "UJIESA-A")
    a.esa_id, a.aktif = PD_A["id"], False
    await db.commit()
    token, frag = await peramban.masuk_penuh(SUB_BUDI)
    assert token is None and galat(frag) == "opd_tidak_dikenal"
    assert await hitung(db, Pengguna) == 0


async def test_login_serentak_identitas_sama_hanya_membuat_satu_akun(
        db: Any, opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    """Dua login pertama serentak untuk subject yang sama: yang kalah balapan mengulang dari awal dan
    memakai akun milik pemenangnya (bukan gagal dan bukan membuat akun kedua)."""
    from app.models import Pengguna, TiketMasuk

    a, b = browser_baru(buat_klien, idp), browser_baru(buat_klien, idp)
    balik_a, balik_b = await balikan_esa(a, SUB_BUDI), await balikan_esa(b, SUB_BUDI)
    ra, rb = await asyncio.gather(a.get("/api/auth/esa/callback", **balik_a),
                                  b.get("/api/auth/esa/callback", **balik_b))
    for r in (ra, rb):
        assert "esa_tiket" in fragmen(r), r.headers["location"]
    assert await hitung(db, Pengguna, Pengguna.external_subject == SUB_BUDI) == 1
    assert await hitung(db, TiketMasuk) == 2
    assert await jumlah_log(db, "buat akun via Esa Office") == 1


# ------------------------------------------------------------------ sandi lokal

async def test_login_lokal_terbuka_untuk_semua_peran(db: Any, opd: Any, peramban: Browser) -> None:
    await buat_pengguna(db, "uji_esa_op", opd=opd["A"])
    await buat_pengguna(db, "uji_esa_admin", peran=k.ADMIN)
    assert (await masuk(peramban.klien, "uji_esa_op")).token
    assert (await masuk(peramban.klien, "uji_esa_admin")).token


async def test_login_lokal_dibatasi_untuk_administrator(
        db: Any, opd: Any, buat_klien: Callable[..., Any]) -> None:
    from app.models import Pengguna

    op = await buat_pengguna(db, "uji_esa_op", opd=opd["A"])
    await buat_pengguna(db, "uji_esa_admin", peran=k.ADMIN)
    klien = buat_klien(esa=True, esa_login_lokal=False)

    async def masuk_lokal(nama: str, sandi: str = SANDI) -> Any:
        return await klien.post("/api/auth/masuk", json={"username": nama, "password": sandi})

    r = await masuk_lokal("uji_esa_op")
    assert r.status_code == 401 and "Esa Office" in r.json()["detail"]           # petunjuk memakai Esa Office
    salah, tak_ada = await masuk_lokal("uji_esa_op", "sandi-salah"), await masuk_lokal("uji_tak_ada")
    assert salah.status_code == tak_ada.status_code == 401
    assert r.json() == salah.json() == tak_ada.json()                            # sandi benar tak bisa dibedakan dari salah

    r = await masuk_lokal("uji_esa_admin")                                       # administrator tetap bisa masuk
    assert r.status_code == 200
    admin = Api(klien, r.json()["akses"])
    r = await admin.post("/api/akun-opd", {"username": "uji_esa_baru", "password": SANDI_AKUN, "opd_id": opd["A"].id})
    assert r.status_code == 409 and "Esa Office" in r.json()["detail"]
    assert await hitung(db, Pengguna, Pengguna.username == "uji_esa_baru") == 0
    r = await admin.post(f"/api/akun-opd/{op.id}/reset-sandi", {"password": SANDI_AKUN})
    assert r.status_code == 409


async def test_akun_operator_dikelola_seperti_semula_bila_login_lokal_terbuka(
        db: Any, opd: Any, peramban: Browser) -> None:
    await buat_pengguna(db, "uji_esa_admin", peran=k.ADMIN)
    admin = await masuk(peramban.klien, "uji_esa_admin")
    r = await admin.post("/api/akun-opd", {"username": "uji_esa_baru", "password": SANDI_AKUN, "opd_id": opd["A"].id})
    assert r.status_code == 201, r.text[:200]


async def test_pembatasan_login_lokal_tidak_berlaku_saat_sso_mati(
        db: Any, opd: Any, buat_klien: Callable[..., Any]) -> None:
    await buat_pengguna(db, "uji_esa_op", opd=opd["A"])
    klien = buat_klien(esa=True, esa_issuer="", esa_login_lokal=False)
    assert (await masuk(klien, "uji_esa_op")).token


async def test_akun_dari_esa_office_tidak_bisa_masuk_dengan_sandi(db: Any, opd: Any, peramban: Browser) -> None:
    token, _ = await peramban.masuk_penuh(SUB_BUDI)
    assert token
    for sandi in (SANDI, "apa-saja", "x" * 1024):
        r = await peramban.klien.post("/api/auth/masuk", json={"username": NIP_BUDI, "password": sandi})
        assert r.status_code == 401, sandi


# ------------------------------------------------------------------ batasan basis data

async def test_identitas_eksternal_unik_per_penyedia(db: Any) -> None:
    from app.models import Pengguna

    db.add(Pengguna(username="uji_esa_dup1", identity_provider=PENYEDIA, external_subject="uji-esa-dup"))
    await db.commit()
    assert await melanggar(db, lambda: Pengguna(
        username="uji_esa_dup2", identity_provider=PENYEDIA, external_subject="uji-esa-dup"))
    assert not await melanggar(db, lambda: Pengguna(
        username="uji_esa_dup3", identity_provider="lain", external_subject="uji-esa-dup"))    # penyedia lain: boleh
    assert not await melanggar(db, lambda: Pengguna(username="uji_esa_dup4"))                  # tanpa identitas: boleh
    assert not await melanggar(db, lambda: Pengguna(username="uji_esa_dup5"))
    await db.commit()
    assert await hitung(db, Pengguna) == 4


async def test_esa_id_opd_unik(db: Any) -> None:
    from app.models import OPD

    db.add(OPD(kode="UJIESA-X", nama="Uji X", esa_id="uji-pd-x"))
    await db.commit()
    assert await melanggar(db, lambda: OPD(kode="UJIESA-Y", nama="Uji Y", esa_id="uji-pd-x"))
    assert not await melanggar(db, lambda: OPD(kode="UJIESA-Z", nama="Uji Z"))                 # banyak OPD tanpa esa_id: boleh
    assert not await melanggar(db, lambda: OPD(kode="UJIESA-W", nama="Uji W"))
    await db.commit()
    assert await hitung(db, OPD) == 3


# ------------------------------------------------------------------ kebocoran rahasia

async def test_rahasia_tidak_bocor_ke_browser(opd: Any, buat_klien: Callable[..., Any], idp: IdP) -> None:
    jejak = Jejak()
    awal = {nama: len(isi) for nama, isi in idp.arsip.items()}
    peramban = Browser(buat_klien(esa=True), idp, jejak)
    for sub in (SUB_BUDI, SUB_SARI, SUB_BUDI):
        token, _ = await peramban.masuk_penuh(sub)
        assert token
    await peramban.alur(None)                                                    # dibatalkan di Esa Office
    await peramban.get("/api/auth/esa/callback")                                 # tanpa cookie sesi
    await peramban.tukar("x" * 40, verifier_baru())                              # tiket asal-asalan

    semua = "\n".join(jejak.balasan)
    assert len(jejak.balasan) > 10
    for bentuk in (idp.CLIENT_SECRET, quote(idp.CLIENT_SECRET, safe=""), quote_plus(idp.CLIENT_SECRET)):
        assert bentuk not in semua                                               # rahasia klien tidak pernah keluar
    assert len(jejak.token) == 3                                                 # JWT SANDO tidak pernah di alamat pengalihan
    assert all(t not in alamat for t in jejak.token for alamat in jejak.lokasi)
    assert all("esa_tiket=" not in alamat.split("#")[0] for alamat in jejak.lokasi)      # tiket hanya di fragmen
    baru = {nama: isi[awal[nama]:] for nama, isi in idp.arsip.items()}
    assert len(baru["id_token"]) == 3 and len(baru["kode"]) == 3 and len(baru["akses"]) == 3
    for nama, isi in baru.items():                                               # tak satu pun rahasia Esa Office diteruskan
        assert all(x not in semua for x in isi), nama
