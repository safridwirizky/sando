"""Protokol OIDC Esa Office (app/esa_office.py) terhadap Esa Office tiruan di dalam proses.

Tanpa basis data dan tanpa jaringan: ``pytest tests/test_esa_office.py``. ID token ditandatangani
RS256/ES256 sungguhan, jadi yang diuji adalah verifikasi kriptografi yang nyata, termasuk pemalsuan
(alg none, HMAC dengan kunci publik, tanda tangan kunci lain, klaim cacat, rotasi JWKS).
"""
import base64
import hashlib
import hmac
import json
import logging
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest

from app import esa_office as eo
from app.config import Settings
from app.esa_office import (
    EsaOfficeError, EsaOfficeTidakTersedia, IdentitasEsa, IdentitasTidakLengkap, KlienEsaOffice,
    KonfigurasiSalah, LoginDibatalkan, SesiKedaluwarsa, TokenTidakValid,
)
from app.security import buat_token, id_dari_token
from tests.idp_palsu import Balasan, IdP, json_balasan, s256, verifier_baru


@pytest.fixture
def klien(cfg_esa: Settings, idp: IdP, jam: Any) -> KlienEsaOffice:
    return KlienEsaOffice(cfg_esa, idp, jam=jam)


def q_dari(lokasi: str) -> dict[str, str]:
    return {k: v[-1] for k, v in parse_qs(urlsplit(lokasi).query, keep_blank_values=True).items()}


def b64j(isi: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(isi).encode()).rstrip(b"=").decode()


def hs512(klaim: dict[str, Any], kunci: bytes) -> str:
    """JWT HS512 buatan tangan (PyJWT mengeluh bila kunci HMAC lebih pendek dari 64 byte)."""
    isi = b64j({"alg": "HS512", "typ": "JWT"}) + "." + b64j(klaim)
    tanda = hmac.new(kunci, isi.encode(), hashlib.sha512).digest()
    return isi + "." + base64.urlsafe_b64encode(tanda).rstrip(b"=").decode()


def kunci_cookie(cfg: Settings) -> bytes:
    """Kunci turunan cookie sesi; ditulis ulang di sini supaya uji ini mengunci formatnya."""
    return hmac.new(cfg.secret_key.encode(), b"sando.esa-office.oidc", hashlib.sha256).digest()


async def mulai(klien: KlienEsaOffice, idp: IdP, sub: str | None, *, ulang: bool = False,
                verifier: str | None = None) -> tuple[str, str, str]:
    idp.masuk_sebagai = sub
    verifier = verifier or verifier_baru()
    url, cookie = await klien.mulai_login(paksa_login=ulang, tantangan=s256(verifier))
    return url, cookie, verifier


async def selesaikan(klien: KlienEsaOffice, idp: IdP, sub: str | None = "sub-budi",
                     **opsi: Any) -> tuple[IdentitasEsa, str, str]:
    """Satu login dari sisi browser: /mulai -> /authorize di Esa Office -> /callback."""
    url, cookie, verifier = await mulai(klien, idp, sub, **opsi)
    balik = idp.browser_ke(url)
    assert balik.status == 302, (balik.status, balik.isi)
    q = q_dari(balik.header["Location"])
    identitas, tantangan = await klien.identitas_dari_callback(
        code=q.get("code", ""), state=q.get("state", ""), galat=q.get("error", ""), cookie=cookie)
    return identitas, tantangan, verifier


# ===================================================================== konfigurasi

def test_konfigurasi_lengkap_diterima(klien: KlienEsaOffice, idp: IdP):
    konfig = klien.konfigurasi()
    assert (konfig.issuer, konfig.client_id, konfig.redirect_uri) == (idp.issuer, idp.CLIENT_ID, idp.redirect_uri)
    assert konfig.scope == "openid profile" and konfig.algoritma == ("RS256", "ES256")
    assert idp.CLIENT_SECRET not in repr(konfig)               # rahasia tidak ikut repr


@pytest.mark.parametrize("ubah, pesan", [
    ({"esa_issuer": ""}, "ESA_OFFICE_ISSUER belum diisi"),
    ({"esa_issuer": "http://esa.example.go.id"}, "https://"),
    ({"esa_issuer": "https://esa.example.go.id/?x=1"}, "query"),
    ({"esa_issuer": "https://esa.example.go.id/#rute"}, "#"),
    ({"esa_issuer": "https://admin:rahasia@esa.example.go.id"}, "user:sandi"),
    ({"esa_issuer": "https://esa example.go.id"}, "spasi"),
    ({"esa_issuer": "https://esa.example.go.id:99999"}, "wajar"),
    ({"esa_client_id": ""}, "ESA_OFFICE_CLIENT_ID"),
    ({"esa_client_secret": ""}, "ESA_OFFICE_CLIENT_SECRET"),
    ({"esa_client_secret": "ra\x00hasia"}, "karakter kontrol"),
    ({"esa_redirect_uri": ""}, "ESA_OFFICE_REDIRECT_URI"),
    ({"esa_redirect_uri": "http://sando.example.go.id/cb"}, "https://"),
    ({"esa_scope": "profile email"}, "openid"),
    ({"esa_algoritma": ("HS256",)}, "asimetris"),
    ({"esa_algoritma": ("RS256", "none")}, "none"),
])
def test_konfigurasi_salah_ditolak_dengan_nama_variabel(cfg_esa: Settings, ubah: dict[str, Any], pesan: str):
    with pytest.raises(KonfigurasiSalah, match=pesan):
        eo.bangun_konfig(replace(cfg_esa, **ubah))


@pytest.mark.parametrize("alamat", ["http://127.0.0.1:8080", "http://localhost:8080", "http://[::1]:8080"])
def test_http_hanya_untuk_loopback(cfg_esa: Settings, alamat: str):
    assert eo.bangun_konfig(replace(cfg_esa, esa_issuer=alamat)).issuer == alamat


def test_algoritma_dedup_bawaan_dan_timeout(cfg_esa: Settings):
    assert eo.bangun_konfig(replace(cfg_esa, esa_algoritma=("RS256", "RS256", " ES256 "))).algoritma == ("RS256", "ES256")
    assert eo.bangun_konfig(replace(cfg_esa, esa_algoritma=())).algoritma == eo.ALGORITMA_BAWAAN
    assert eo.bangun_konfig(replace(cfg_esa, esa_timeout=0)).timeout == 8.0
    assert eo.bangun_konfig(replace(cfg_esa, esa_scope="openid   profile  email")).scope == "openid profile email"


def test_url_frontend_fragmen(cfg_esa: Settings):
    k = KlienEsaOffice(cfg_esa)
    assert k.url_frontend(esa_tiket="abc") == "http://localhost:5173/#esa_tiket=abc"
    assert k.url_frontend(esa_galat="gagal") == "http://localhost:5173/#esa_galat=gagal"
    assert KlienEsaOffice(replace(cfg_esa, esa_frontend_url="https://sando.example.go.id")).url_frontend(a="1") \
        == "https://sando.example.go.id/#a=1"
    assert KlienEsaOffice(replace(cfg_esa, esa_frontend_url="https://sando.example.go.id/app?x=1")).url_frontend(a="b c") \
        == "https://sando.example.go.id/app?x=1#a=b+c"
    for buruk in ("", "https://sando.example.go.id/#/rute", "ftp://sando.example.go.id", "http://sando.example.go.id"):
        with pytest.raises(KonfigurasiSalah):
            KlienEsaOffice(replace(cfg_esa, esa_frontend_url=buruk)).url_frontend(a="1")


def test_aktif_dan_pembatasan_login_lokal(cfg: Settings, cfg_esa: Settings):
    operator = SimpleNamespace(peran="operator", is_superuser=False)
    verifikator = SimpleNamespace(peran="verifikator", is_superuser=False)
    admin = SimpleNamespace(peran="admin", is_superuser=False)
    superuser = SimpleNamespace(peran="operator", is_superuser=True)

    mati = KlienEsaOffice(replace(cfg, esa_login_lokal=False))     # SSO mati: pembatasan tak berlaku
    assert not mati.aktif and not mati.login_lokal_dibatasi and mati.boleh_login_lokal(operator)

    terbuka = KlienEsaOffice(cfg_esa)
    assert terbuka.aktif and not terbuka.login_lokal_dibatasi and terbuka.boleh_login_lokal(operator)

    ketat = KlienEsaOffice(replace(cfg_esa, esa_login_lokal=False))
    assert ketat.aktif and ketat.login_lokal_dibatasi
    assert not ketat.boleh_login_lokal(operator) and not ketat.boleh_login_lokal(verifikator)
    assert ketat.boleh_login_lokal(admin) and ketat.boleh_login_lokal(superuser)


# ===================================================================== awal login

async def test_mulai_login_parameter_lengkap(klien: KlienEsaOffice, idp: IdP, cfg_esa: Settings):
    verifier = verifier_baru()
    url, cookie, _ = await mulai(klien, idp, "sub-budi", verifier=verifier)
    assert url.startswith(idp.issuer + "/authorize?")
    q = q_dari(url)
    assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
    assert q["client_id"] == idp.CLIENT_ID and q["redirect_uri"] == idp.redirect_uri
    assert q["scope"] == "openid profile" and len(q["state"]) >= 32 and len(q["nonce"]) >= 32
    assert "prompt" not in q
    assert idp.CLIENT_SECRET not in url and s256(verifier) not in url and verifier not in url

    isi = jwt.decode(cookie, kunci_cookie(cfg_esa), algorithms=["HS256"], audience="sando-esa-cookie")
    assert set(isi) == {"s", "n", "v", "t", "aud", "exp"}
    assert (isi["s"], isi["n"], isi["t"]) == (q["state"], q["nonce"], s256(verifier))
    assert eo.tantangan_pkce(isi["v"]) == q["code_challenge"]       # verifier PKCE milik SANDO, bukan milik frontend
    assert isi["v"] != verifier and verifier not in cookie
    assert 0 < isi["exp"] - time.time() <= eo.MASA_COOKIE


async def test_mulai_login_paksa_login_menambah_prompt(klien: KlienEsaOffice, idp: IdP):
    url, _, _ = await mulai(klien, idp, "sub-budi", ulang=True)
    assert q_dari(url)["prompt"] == "login"


async def test_mulai_login_mempertahankan_query_endpoint_otorisasi(klien: KlienEsaOffice, idp: IdP):
    idp.ubah_discovery = lambda d: d.update(authorization_endpoint=f"{idp.issuer}/authorize?tenant=abc")
    url, _, _ = await mulai(klien, idp, "sub-budi")
    q = q_dari(url)
    assert q["tenant"] == "abc" and q["response_type"] == "code"


@pytest.mark.parametrize("tantangan", ["", "abc", "!" * 43, "a" * 44, "a" * 42, None, 123])
async def test_tantangan_salah_ditolak_sebelum_menghubungi_esa_office(klien: KlienEsaOffice, idp: IdP, tantangan: Any):
    with pytest.raises(EsaOfficeError) as galat:
        await klien.mulai_login(tantangan=tantangan)
    assert galat.value.kode == "gagal"
    assert idp.rekam == []


async def test_state_dan_nonce_berbeda_tiap_login(klien: KlienEsaOffice, idp: IdP):
    a = q_dari((await mulai(klien, idp, "sub-budi"))[0])
    b = q_dari((await mulai(klien, idp, "sub-budi"))[0])
    assert a["state"] != b["state"] and a["nonce"] != b["nonce"] and a["code_challenge"] != b["code_challenge"]


# ===================================================================== discovery

async def test_discovery_disimpan_sejam(klien: KlienEsaOffice, idp: IdP, jam: Any):
    for _ in range(3):
        await mulai(klien, idp, "sub-budi")
    assert len(idp.permintaan("/.well-known/openid-configuration")) == 1
    jam.maju(3601)
    await mulai(klien, idp, "sub-budi")
    assert len(idp.permintaan("/.well-known/openid-configuration")) == 2


async def test_kegagalan_discovery_diingat_sebentar(klien: KlienEsaOffice, idp: IdP, jam: Any):
    idp.putus = True
    with pytest.raises(EsaOfficeTidakTersedia) as galat:
        await mulai(klien, idp, "sub-budi")
    assert galat.value.kode == "tidak_tersedia"
    idp.putus = False
    with pytest.raises(EsaOfficeTidakTersedia, match="baru saja gagal"):
        await mulai(klien, idp, "sub-budi")
    assert idp.rekam == []                           # kegagalan diingat: Esa Office tidak dihubungi lagi
    jam.maju(16)
    url, _, _ = await mulai(klien, idp, "sub-budi")  # sesudah jeda, dicoba lagi dan berhasil
    assert url.startswith(idp.issuer)


async def test_permintaan_serentak_discovery_hanya_satu_kali(klien: KlienEsaOffice, idp: IdP):
    import asyncio

    await asyncio.gather(*(mulai(klien, idp, "sub-budi") for _ in range(8)))
    assert len(idp.permintaan("/.well-known/openid-configuration")) == 1


@pytest.mark.parametrize("ubah, pesan", [
    (lambda d: d.update(issuer="https://lain.example.go.id"), "issuer"),
    (lambda d: d.pop("authorization_endpoint"), "authorization_endpoint"),
    (lambda d: d.update(jwks_uri=""), "jwks_uri"),
    (lambda d: d.update(token_endpoint="http://esa-office.example.go.id/token"), "https"),
    (lambda d: d.update(userinfo_endpoint=123), "userinfo_endpoint"),
    (lambda d: d.update(response_types_supported=["token"]), "response_type"),
    (lambda d: d.update(code_challenge_methods_supported=["plain"]), "PKCE"),
    (lambda d: d.update(id_token_signing_alg_values_supported=["HS256"]), "ESA_OFFICE_ALGORITMA"),
    (lambda d: d.update(token_endpoint_auth_methods_supported=["private_key_jwt"]), "client_secret"),
])
async def test_discovery_tidak_cocok_ditolak(klien: KlienEsaOffice, idp: IdP, ubah: Any, pesan: str):
    idp.ubah_discovery = ubah
    with pytest.raises(KonfigurasiSalah, match=pesan):
        await mulai(klien, idp, "sub-budi")


@pytest.mark.parametrize("balasan, pesan", [
    (Balasan(500), "HTTP 500"),
    (Balasan(404, b"tidak ada"), "HTTP 404"),
    (Balasan(200, b"<html>bukan json</html>"), "bukan objek JSON"),
    (Balasan(200, b"[1, 2]"), "bukan objek JSON"),
    (Balasan(200, b""), "bukan objek JSON"),
])
async def test_discovery_balasan_rusak_dianggap_tidak_tersedia(klien: KlienEsaOffice, idp: IdP,
                                                               balasan: Balasan, pesan: str):
    idp.override["/.well-known/openid-configuration"] = lambda r: balasan
    with pytest.raises(EsaOfficeTidakTersedia, match=pesan):
        await mulai(klien, idp, "sub-budi")


async def test_discovery_tanpa_userinfo_dan_pkce_tak_diiklankan(klien: KlienEsaOffice, idp: IdP):
    def ubah(d: dict[str, Any]) -> None:
        d.pop("userinfo_endpoint")
        d.pop("code_challenge_methods_supported")
        d.pop("token_endpoint_auth_methods_supported")
    idp.ubah_discovery = ubah
    konfig = klien.konfigurasi()
    disc = await klien.dokumen_discovery(konfig)
    assert disc.userinfo_endpoint == "" and not disc.pkce_diiklankan
    assert disc.metode_auth == "client_secret_basic"                 # bawaan OIDC bila tidak diiklankan


# ===================================================================== callback: sesi

async def test_callback_berhasil_mengembalikan_identitas_dan_tantangan(klien: KlienEsaOffice, idp: IdP):
    identitas, tantangan, verifier = await selesaikan(klien, idp, "sub-budi")
    assert identitas == IdentitasEsa(sub="sub-budi", nama="Budi Santoso", nip="198001012005011001",
                                     pd_id="pd-dinkes", pd_nama="Dinas Kesehatan")
    assert tantangan == s256(verifier)


async def test_callback_tanpa_cookie_tidak_menghubungi_esa_office(klien: KlienEsaOffice, idp: IdP):
    url, _, _ = await mulai(klien, idp, "sub-budi")
    q = q_dari(idp.browser_ke(url).header["Location"])
    sebelum = len(idp.permintaan("/token"))
    for cookie in (None, "", "bukan-jwt", "a.b.c"):
        with pytest.raises(SesiKedaluwarsa) as galat:
            await klien.identitas_dari_callback(code=q["code"], state=q["state"], galat="", cookie=cookie)
        assert galat.value.kode == "kedaluwarsa" and galat.value.status == 400
    assert len(idp.permintaan("/token")) == sebelum


async def test_state_tidak_cocok_ditolak_tanpa_menukar_kode(klien: KlienEsaOffice, idp: IdP):
    url, cookie, _ = await mulai(klien, idp, "sub-budi")
    q = q_dari(idp.browser_ke(url).header["Location"])
    for state in ("state-penyerang", "", q["state"] + "x"):
        with pytest.raises(SesiKedaluwarsa):
            await klien.identitas_dari_callback(code=q["code"], state=state, galat="", cookie=cookie)
    assert idp.permintaan("/token") == []


async def test_cookie_dari_kunci_lain_atau_kedaluwarsa_ditolak(klien: KlienEsaOffice, idp: IdP, cfg_esa: Settings):
    url, cookie, _ = await mulai(klien, idp, "sub-budi")
    q = q_dari(idp.browser_ke(url).header["Location"])
    lain = KlienEsaOffice(replace(cfg_esa, secret_key="kunci-lain-" + "y" * 40), idp)
    _, cookie_lain, _ = await mulai(lain, idp, "sub-budi")

    isi = {"s": q["state"], "n": "n", "v": "v" * 43, "t": "t" * 43, "aud": "sando-esa-cookie"}
    kunci = kunci_cookie(cfg_esa)
    cacat = {
        "dari SECRET_KEY lain": cookie_lain,
        "kedaluwarsa": jwt.encode({**isi, "exp": int(time.time()) - 5}, kunci, algorithm="HS256"),
        "tanpa exp": jwt.encode(isi, kunci, algorithm="HS256"),
        "aud salah": jwt.encode({**isi, "aud": "lain", "exp": int(time.time()) + 300}, kunci, algorithm="HS256"),
        "tanpa aud": jwt.encode({k: v for k, v in isi.items() if k != "aud"} | {"exp": int(time.time()) + 300},
                                kunci, algorithm="HS256"),
        "klaim kurang": jwt.encode({k: v for k, v in isi.items() if k != "t"} | {"exp": int(time.time()) + 300},
                                   kunci, algorithm="HS256"),
        "klaim kosong": jwt.encode({**isi, "n": "", "exp": int(time.time()) + 300}, kunci, algorithm="HS256"),
        "tanpa tanda tangan": b64j({"alg": "none"}) + "." + b64j({**isi, "exp": int(time.time()) + 300}) + ".",
        "HS512": hs512({**isi, "exp": int(time.time()) + 300}, kunci),
    }
    for nama, nilai in cacat.items():
        with pytest.raises(SesiKedaluwarsa):
            await klien.identitas_dari_callback(code=q["code"], state=q["state"], galat="", cookie=nilai)
        assert idp.permintaan("/token") == [], nama


async def test_cookie_sesi_dan_token_akses_tidak_saling_berlaku(klien: KlienEsaOffice, idp: IdP, cfg_esa: Settings):
    _, cookie, _ = await mulai(klien, idp, "sub-budi")
    assert id_dari_token(cfg_esa, cookie) is None                      # cookie bukan token akses
    token, _ = buat_token(cfg_esa, SimpleNamespace(id=7, peran="admin"))
    assert id_dari_token(cfg_esa, token) == 7
    with pytest.raises(SesiKedaluwarsa):                                # token akses bukan cookie sesi
        await klien.identitas_dari_callback(code="x", state="x", galat="", cookie=token)


async def test_galat_dari_esa_office_dipetakan_ke_kode_tetap(klien: KlienEsaOffice, idp: IdP):
    _, cookie, _ = await mulai(klien, idp, "sub-budi")
    state = jwt.decode(cookie, kunci_cookie(klien.cfg), algorithms=["HS256"], audience="sando-esa-cookie")["s"]

    async def panggil(galat: str) -> EsaOfficeError:
        with pytest.raises(EsaOfficeError) as e:
            await klien.identitas_dari_callback(code="", state=state, galat=galat, cookie=cookie)
        return e.value

    batal = await panggil("access_denied")
    assert isinstance(batal, LoginDibatalkan) and batal.kode == "dibatalkan"
    for alasan in ("server_error", "temporarily_unavailable"):
        e = await panggil(alasan)
        assert isinstance(e, EsaOfficeTidakTersedia) and e.kode == "tidak_tersedia"
    lain = await panggil("invalid_scope\nINJEKSI")
    assert type(lain) is EsaOfficeError and lain.kode == "gagal"
    assert "\n" not in str(lain) and "invalid_scopeINJEKSI" in str(lain)       # disaring ke karakter aman
    assert idp.permintaan("/token") == []


@pytest.mark.parametrize("kode", ["", "x" * 2049, "ab\ncd", "ab\x7fcd"])
async def test_kode_otorisasi_tidak_wajar_ditolak(klien: KlienEsaOffice, idp: IdP, kode: str):
    _, cookie, _ = await mulai(klien, idp, "sub-budi")
    state = jwt.decode(cookie, kunci_cookie(klien.cfg), algorithms=["HS256"], audience="sando-esa-cookie")["s"]
    with pytest.raises(EsaOfficeError) as e:
        await klien.identitas_dari_callback(code=kode, state=state, galat="", cookie=cookie)
    assert e.value.kode == "gagal"
    assert idp.permintaan("/token") == []


async def test_kode_hanya_berlaku_sekali(klien: KlienEsaOffice, idp: IdP):
    url, cookie, _ = await mulai(klien, idp, "sub-budi")
    q = q_dari(idp.browser_ke(url).header["Location"])
    await klien.identitas_dari_callback(code=q["code"], state=q["state"], galat="", cookie=cookie)
    with pytest.raises(SesiKedaluwarsa, match="invalid_grant"):
        await klien.identitas_dari_callback(code=q["code"], state=q["state"], galat="", cookie=cookie)


async def test_pengguna_membatalkan_di_esa_office(klien: KlienEsaOffice, idp: IdP):
    with pytest.raises(LoginDibatalkan):
        await selesaikan(klien, idp, None)


# ===================================================================== token endpoint

async def test_autentikasi_basic_memakai_form_urlencode(klien: KlienEsaOffice, idp: IdP):
    await selesaikan(klien, idp, "sub-budi")                 # rahasia uji berisi ":+/=&%": berhasil = benar
    t = idp.permintaan("/token", "POST")[-1]
    assert t.header["authorization"].startswith("Basic ") and "client_secret" not in t.params
    assert t.params["grant_type"] == "authorization_code" and t.params["redirect_uri"] == idp.redirect_uri


async def test_autentikasi_client_secret_post_bila_hanya_itu_yang_diiklankan(klien: KlienEsaOffice, idp: IdP):
    idp.ubah_discovery = lambda d: d.update(token_endpoint_auth_methods_supported=["client_secret_post"])
    await selesaikan(klien, idp, "sub-budi")
    t = idp.permintaan("/token", "POST")[-1]
    assert "authorization" not in t.header
    assert t.params["client_id"] == idp.CLIENT_ID and t.params["client_secret"] == idp.CLIENT_SECRET


@pytest.mark.parametrize("balasan, galat", [
    (json_balasan(400, {"error": "invalid_grant"}), SesiKedaluwarsa),
    (json_balasan(401, {"error": "invalid_client"}), KonfigurasiSalah),
    (json_balasan(400, {"error": "invalid_request"}), KonfigurasiSalah),
    (json_balasan(400, {"error": "x" * 100}), KonfigurasiSalah),
    (json_balasan(503, {"error": "temporarily_unavailable"}), EsaOfficeTidakTersedia),
    (Balasan(500), EsaOfficeTidakTersedia),
    (Balasan(200, b"bukan json"), TokenTidakValid),
    (json_balasan(200, {"access_token": "x"}), TokenTidakValid),
    (json_balasan(200, {"id_token": ""}), TokenTidakValid),
    (json_balasan(200, {"id_token": 123}), TokenTidakValid),
    (json_balasan(200, ["array"]), TokenTidakValid),
])
async def test_token_endpoint_balasan_dipetakan(klien: KlienEsaOffice, idp: IdP, balasan: Balasan, galat: type):
    idp.override["/token"] = lambda r: balasan
    with pytest.raises(galat) as e:
        await selesaikan(klien, idp, "sub-budi")
    assert type(e.value) is galat
    assert idp.CLIENT_SECRET not in str(e.value)             # rahasia tidak pernah ikut di pesan galat


async def test_salah_rahasia_klien_dilaporkan_sebagai_salah_konfigurasi(cfg_esa: Settings, idp: IdP, jam: Any):
    klien = KlienEsaOffice(replace(cfg_esa, esa_client_secret="rahasia-salah"), idp, jam=jam)
    with pytest.raises(KonfigurasiSalah, match="ESA_OFFICE_CLIENT_ID/SECRET") as e:
        await selesaikan(klien, idp, "sub-budi")
    assert "rahasia-salah" not in str(e.value)


# ===================================================================== ID token

@pytest.mark.parametrize("ubah", [
    lambda k: k.update(iss="https://lain.example.go.id"),
    lambda k: k.update(aud="klien-lain"),
    lambda k: k.update(aud=["sando-uji", "lain"]),                 # banyak audiens tanpa azp
    lambda k: k.update(azp="klien-lain"),
    lambda k: k.update(exp=int(time.time()) - 300),
    lambda k: k.update(iat=int(time.time()) + 3600),
    lambda k: k.pop("exp"), lambda k: k.pop("iat"), lambda k: k.pop("iss"), lambda k: k.pop("aud"),
    lambda k: k.pop("sub"),
    lambda k: k.update(nonce="nonce-lain"), lambda k: k.pop("nonce"), lambda k: k.update(nonce=123),
    lambda k: k.update(sub=""), lambda k: k.update(sub=" sub-budi "), lambda k: k.update(sub="sub\nbudi"),
    lambda k: k.update(sub="s" * 256), lambda k: k.update(sub="sub-\ud800"), lambda k: k.update(sub=12345),
], ids=["iss", "aud", "multi-aud", "azp", "kedaluwarsa", "iat-depan", "tanpa-exp", "tanpa-iat", "tanpa-iss",
        "tanpa-aud", "tanpa-sub", "nonce-lain", "tanpa-nonce", "nonce-angka", "sub-kosong", "sub-spasi",
        "sub-kontrol", "sub-panjang", "sub-surrogat", "sub-angka"])
async def test_id_token_cacat_ditolak(klien: KlienEsaOffice, idp: IdP, ubah: Any):
    idp.ubah_klaim = ubah
    with pytest.raises(TokenTidakValid) as e:
        await selesaikan(klien, idp, "sub-budi")
    assert e.value.kode == "gagal" and e.value.status == 502


async def test_id_token_dalam_toleransi_selisih_jam_diterima(klien: KlienEsaOffice, idp: IdP):
    idp.ubah_klaim = lambda k: k.update(exp=int(time.time()) - 30, iat=int(time.time()) + 30)
    identitas, _, _ = await selesaikan(klien, idp, "sub-budi")
    assert identitas.sub == "sub-budi"


async def test_id_token_azp_klien_ini_diterima(klien: KlienEsaOffice, idp: IdP):
    idp.ubah_klaim = lambda k: k.update(aud=["sando-uji", "lain"], azp="sando-uji")
    assert (await selesaikan(klien, idp, "sub-budi"))[0].sub == "sub-budi"


async def test_algoritma_ec_diterima(klien: KlienEsaOffice, idp: IdP):
    idp.kunci_tanda = idp.ec
    assert (await selesaikan(klien, idp, "sub-sari"))[0].sub == "sub-sari"


async def test_id_token_tanpa_tanda_tangan_ditolak(klien: KlienEsaOffice, idp: IdP):
    idp.id_token_ganti = lambda k: b64j({"alg": "none", "typ": "JWT", "kid": "rsa-1"}) + "." + b64j(k) + "."
    with pytest.raises(TokenTidakValid, match="tidak diizinkan"):
        await selesaikan(klien, idp, "sub-budi")


async def test_serangan_algorithm_confusion_hmac_dengan_kunci_publik_ditolak(klien: KlienEsaOffice, idp: IdP):
    """Penyerang mengenal kunci publik (JWKS) dan menandatangani dengan HS256 memakainya sebagai rahasia."""
    def palsu(klaim: dict[str, Any]) -> str:
        isi = b64j({"alg": "HS256", "typ": "JWT", "kid": "rsa-1"}) + "." + b64j(klaim)
        tanda = hmac.new(idp.rsa.jwk["n"].encode(), isi.encode(), hashlib.sha256).digest()
        return isi + "." + base64.urlsafe_b64encode(tanda).rstrip(b"=").decode()
    idp.id_token_ganti = palsu
    with pytest.raises(TokenTidakValid, match="tidak diizinkan"):
        await selesaikan(klien, idp, "sub-budi")


async def test_algoritma_di_luar_daftar_konfigurasi_ditolak(cfg_esa: Settings, idp: IdP, jam: Any):
    klien = KlienEsaOffice(replace(cfg_esa, esa_algoritma=("ES256",)), idp, jam=jam)
    idp.ubah_discovery = lambda d: d.update(id_token_signing_alg_values_supported=["RS256", "ES256"])
    with pytest.raises(TokenTidakValid, match="tidak diizinkan"):          # token RS256, SANDO hanya mengizinkan ES256
        await selesaikan(klien, idp, "sub-budi")


@pytest.mark.parametrize("nama_kunci, kid", [("rsa_lain", "rsa-1"), ("rsa_lain", "rsa-2"), ("rsa_lain", None)])
async def test_tanda_tangan_kunci_asing_ditolak(klien: KlienEsaOffice, idp: IdP, nama_kunci: str, kid: str | None):
    idp.id_token_ganti = lambda k: idp.tanda_tangan(k, kunci=getattr(idp, nama_kunci), kid=kid)
    with pytest.raises(TokenTidakValid):
        await selesaikan(klien, idp, "sub-budi")


async def test_kid_rsa_dengan_alg_ec_tidak_dicocokkan(klien: KlienEsaOffice, idp: IdP):
    idp.id_token_ganti = lambda k: idp.tanda_tangan(k, kunci=idp.ec, kid="rsa-1")
    with pytest.raises(TokenTidakValid, match="kunci JWKS"):
        await selesaikan(klien, idp, "sub-budi")


async def test_token_tanpa_kid_diterima_bila_kunci_tak_ambigu(klien: KlienEsaOffice, idp: IdP):
    idp.id_token_ganti = lambda k: idp.tanda_tangan(k, kid=None)
    assert (await selesaikan(klien, idp, "sub-budi"))[0].sub == "sub-budi"


async def test_token_tanpa_kid_ditolak_bila_kunci_ambigu(klien: KlienEsaOffice, idp: IdP):
    def tanpa_kid(d: dict[str, Any]) -> None:
        for kunci in d["keys"]:
            kunci.pop("kid")
    idp.jwks_isi = [idp.rsa, idp.rsa_lain]                # dua kunci RSA tanpa kid: tebakan = bahaya
    idp.ubah_jwks = tanpa_kid
    idp.id_token_ganti = lambda k: idp.tanda_tangan(k, kid=None)
    with pytest.raises(TokenTidakValid, match="kunci JWKS"):
        await selesaikan(klien, idp, "sub-budi")


@pytest.mark.parametrize("token", ["", "bukan-jwt", "a.b.c", "a.b", "....", "eyJhbGciOiJSUzI1NiJ9.e30."])
async def test_id_token_bukan_jwt_ditolak(klien: KlienEsaOffice, idp: IdP, token: str):
    idp.id_token_ganti = lambda k: token
    with pytest.raises(TokenTidakValid):
        await selesaikan(klien, idp, "sub-budi")


async def test_kid_bukan_teks_ditolak(klien: KlienEsaOffice, idp: IdP):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    def palsu(klaim: dict[str, Any]) -> str:           # PyJWT sendiri menolak menulis kid bukan teks
        isi = b64j({"alg": "RS256", "typ": "JWT", "kid": 5}) + "." + b64j(klaim)
        tanda = idp.rsa.privat.sign(isi.encode(), padding.PKCS1v15(), hashes.SHA256())
        return isi + "." + base64.urlsafe_b64encode(tanda).rstrip(b"=").decode()
    idp.id_token_ganti = palsu
    with pytest.raises(TokenTidakValid, match="bukan JWT yang wajar|kid"):    # PyJWT sudah menolaknya di header
        await selesaikan(klien, idp, "sub-budi")


# ===================================================================== JWKS

async def test_jwks_disimpan_dan_diunduh_ulang_hanya_saat_kid_tak_dikenal(klien: KlienEsaOffice, idp: IdP, jam: Any):
    await selesaikan(klien, idp, "sub-budi")
    await selesaikan(klien, idp, "sub-sari")
    assert len(idp.permintaan("/jwks")) == 1

    # Esa Office merotasi kunci penanda tangan ke kunci baru (rsa-2) yang sudah ada di JWKS-nya.
    idp.jwks_isi, idp.kunci_tanda = [idp.rsa_lain, idp.ec], idp.rsa_lain
    with pytest.raises(TokenTidakValid):                   # dalam jeda 30 detik: tidak diunduh ulang
        await selesaikan(klien, idp, "sub-budi")
    assert len(idp.permintaan("/jwks")) == 1
    jam.maju(31)
    assert (await selesaikan(klien, idp, "sub-budi"))[0].sub == "sub-budi"
    assert len(idp.permintaan("/jwks")) == 2


async def test_jwks_diunduh_ulang_setelah_sejam(klien: KlienEsaOffice, idp: IdP, jam: Any):
    await selesaikan(klien, idp, "sub-budi")
    jam.maju(3601)
    await selesaikan(klien, idp, "sub-budi")
    assert len(idp.permintaan("/jwks")) == 2


async def test_jwks_kunci_hmac_dan_rusak_diabaikan(klien: KlienEsaOffice, idp: IdP):
    def sisipkan(d: dict[str, Any]) -> None:
        d["keys"] = [{"kty": "oct", "kid": "rsa-1", "k": "c2VjcmV0", "alg": "HS256", "use": "sig"},
                     {"kty": "RSA", "kid": "rusak", "n": "!!", "e": "AQAB"},
                     {"kty": "RSA", "kid": "enc", "use": "enc", "n": "AQAB", "e": "AQAB"},
                     "bukan-objek", *d["keys"]]
    idp.ubah_jwks = sisipkan
    assert (await selesaikan(klien, idp, "sub-budi"))[0].sub == "sub-budi"


@pytest.mark.parametrize("balasan, galat", [
    (Balasan(500), EsaOfficeTidakTersedia),
    (Balasan(200, b"bukan json"), EsaOfficeTidakTersedia),
    (json_balasan(200, {"keys": []}), EsaOfficeTidakTersedia),
    (json_balasan(200, {"keys": [{"kty": "oct", "k": "c2VjcmV0"}]}), EsaOfficeTidakTersedia),
    (json_balasan(200, {"tanpa": "keys"}), EsaOfficeTidakTersedia),
])
async def test_jwks_tak_layak_dianggap_tidak_tersedia(klien: KlienEsaOffice, idp: IdP, balasan: Balasan, galat: type):
    idp.override["/jwks"] = lambda r: balasan
    with pytest.raises(galat):
        await selesaikan(klien, idp, "sub-budi")


# ===================================================================== identitas & userinfo

def test_ambil_identitas_dirapikan():
    i = eo.ambil_identitas({"sub": "s1", "name": "  Budi\n  Santoso\t", "nip": "1980 0101 2005 0110 01",
                            "perangkat_daerah": {"id": 77, "name": " Dinas  Kesehatan "}})
    assert i == IdentitasEsa("s1", "Budi Santoso", "198001012005011001", "77", "Dinas Kesehatan")
    assert eo.ambil_identitas({"sub": "s", "name": "X", "nip": 198001012005011001,
                               "perangkat_daerah": {"id": "a"}}).nip == "198001012005011001"
    assert eo.ambil_identitas({"sub": "s", "name": "X", "perangkat_daerah": {"id": "a"}}).nip == ""
    assert eo.ambil_identitas({"sub": "s", "name": "X", "nip": "", "perangkat_daerah": {"id": "a"}}).pd_nama == ""
    assert len(eo.ambil_identitas({"sub": "s", "name": "N" * 500, "perangkat_daerah": {"id": "a"}}).nama) == eo.MAKS_NAMA


@pytest.mark.parametrize("klaim", [
    {"name": "", "perangkat_daerah": {"id": "a"}},
    {"perangkat_daerah": {"id": "a"}},
    {"name": 123, "perangkat_daerah": {"id": "a"}},
    {"name": "\x00\x01", "perangkat_daerah": {"id": "a"}},
    {"name": "X"},
    {"name": "X", "perangkat_daerah": "bukan-objek"},
    {"name": "X", "perangkat_daerah": {"id": ""}},
    {"name": "X", "perangkat_daerah": {"id": True}},
    {"name": "X", "perangkat_daerah": {"id": 1.5}},
    {"name": "X", "perangkat_daerah": {"id": "a" * 101}},
    {"name": "X", "perangkat_daerah": {"id": "a\nb"}},
    {"name": "X", "nip": "12ab", "perangkat_daerah": {"id": "a"}},
    {"name": "X", "nip": "1" * 26, "perangkat_daerah": {"id": "a"}},
    {"name": "X", "nip": 12.5, "perangkat_daerah": {"id": "a"}},
    {"name": "X", "nip": True, "perangkat_daerah": {"id": "a"}},
    {"name": "X", "nip": ["1"], "perangkat_daerah": {"id": "a"}},
])
def test_identitas_tidak_lengkap_ditolak(klaim: dict[str, Any]):
    with pytest.raises(IdentitasTidakLengkap) as e:
        eo.ambil_identitas({"sub": "s", **klaim})
    assert e.value.kode == "identitas_tidak_lengkap" and e.value.status == 403


async def test_identitas_tidak_lengkap_di_alur_penuh(klien: KlienEsaOffice, idp: IdP):
    idp.pengguna["sub-budi"]["perangkat_daerah"] = {"name": "Tanpa ID"}
    with pytest.raises(IdentitasTidakLengkap):
        await selesaikan(klien, idp, "sub-budi")


async def test_userinfo_melengkapi_klaim_yang_tidak_ada_di_id_token(klien: KlienEsaOffice, idp: IdP):
    idp.sertakan_profil_di_id_token = False
    identitas, _, _ = await selesaikan(klien, idp, "sub-budi")
    assert (identitas.nama, identitas.pd_id) == ("Budi Santoso", "pd-dinkes")
    userinfo = idp.permintaan("/userinfo")
    assert len(userinfo) == 1 and userinfo[0].header["authorization"].startswith("Bearer ")


async def test_userinfo_tidak_dipanggil_bila_id_token_sudah_lengkap(klien: KlienEsaOffice, idp: IdP):
    await selesaikan(klien, idp, "sub-budi")
    assert idp.permintaan("/userinfo") == []


async def test_klaim_id_token_menang_atas_userinfo(klien: KlienEsaOffice, idp: IdP):
    idp.sertakan_profil_di_id_token = False
    idp.ubah_klaim = lambda k: k.update(name="Nama Di Token")
    identitas, _, _ = await selesaikan(klien, idp, "sub-budi")
    assert identitas.nama == "Nama Di Token" and identitas.nip == "198001012005011001"


async def test_userinfo_dengan_sub_berbeda_ditolak(klien: KlienEsaOffice, idp: IdP):
    idp.sertakan_profil_di_id_token = False
    idp.override["/userinfo"] = lambda r: json_balasan(200, {"sub": "sub-lain", "name": "X"})
    with pytest.raises(TokenTidakValid, match="sub"):
        await selesaikan(klien, idp, "sub-budi")


@pytest.mark.parametrize("balasan", [Balasan(500), Balasan(401), Balasan(200, b"bukan json"),
                                     json_balasan(200, ["x"])])
async def test_userinfo_gagal_dan_klaim_kurang_menjadi_identitas_tidak_lengkap(klien: KlienEsaOffice, idp: IdP,
                                                                              balasan: Balasan):
    idp.sertakan_profil_di_id_token = False
    idp.override["/userinfo"] = lambda r: balasan
    with pytest.raises(IdentitasTidakLengkap):
        await selesaikan(klien, idp, "sub-budi")


# ===================================================================== cookie HTTP & pelaporan

def test_pasang_dan_hapus_cookie(cfg_esa: Settings):
    from starlette.responses import Response

    for debug, aman in ((True, False), (False, True)):
        k = KlienEsaOffice(replace(cfg_esa, debug=debug))
        resp = Response()
        k.pasang_cookie(resp, "nilai-cookie")
        sc = resp.headers["set-cookie"]
        assert sc.startswith("sando_esa=nilai-cookie") and "HttpOnly" in sc and "Path=/api/auth/esa/" in sc
        assert "Max-Age=600" in sc and "samesite=lax" in sc.lower() and ("Secure" in sc) is aman
        hapus = Response()
        k.hapus_cookie(hapus)
        sh = hapus.headers["set-cookie"]
        assert "Max-Age=0" in sh and "Path=/api/auth/esa/" in sh and ("Secure" in sh) is aman


def test_laporkan_memetakan_kode_dan_tingkat_log(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG, logger="app.esa_office")
    assert KlienEsaOffice.laporkan(KonfigurasiSalah("x")) == "tidak_tersedia"
    assert caplog.records[-1].levelno == logging.ERROR
    assert KlienEsaOffice.laporkan(SesiKedaluwarsa("x")) == "kedaluwarsa"
    assert caplog.records[-1].levelno == logging.WARNING
    assert KlienEsaOffice.laporkan(eo.OPDTidakDikenal("x")) == "opd_tidak_dikenal"
    assert KlienEsaOffice.laporkan(eo.AkunDinonaktifkan("x")) == "akun_nonaktif"
    assert KlienEsaOffice.laporkan(eo.AkunGanda("x")) == "akun_ganda"
    assert KlienEsaOffice.laporkan(eo.TautanBelumDiizinkan("x")) == "belum_ditautkan"
    assert KlienEsaOffice.laporkan(EsaOfficeError("x")) == "gagal"
    try:
        raise ZeroDivisionError("bug")
    except ZeroDivisionError as e:
        assert KlienEsaOffice.laporkan(e) == "gagal"             # galat tak terduga tidak bocor ke pengguna
    assert caplog.records[-1].levelno == logging.ERROR and caplog.records[-1].exc_info


def test_laporkan_membersihkan_karakter_kontrol_di_log(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG, logger="app.esa_office")
    KlienEsaOffice.laporkan(EsaOfficeError("baris satu\nINFO palsu: login berhasil\r\x00" + "x" * 500))
    teks = caplog.records[-1].getMessage()
    assert "\n" not in teks and "\r" not in teks and "\x00" not in teks and len(teks) < 400


# ===================================================================== diagnosa

async def test_diagnosa_ok_tanpa_menampilkan_rahasia(klien: KlienEsaOffice, idp: IdP):
    baris = await klien.diagnosa()
    teks = "\n".join(baris)
    assert "Discovery          : OK" in teks and "JWKS               : OK, 2 kunci" in teks
    assert idp.redirect_uri in teks and "kid=rsa-1 kty=RSA alg=RS256" in teks
    assert idp.CLIENT_SECRET not in teks
    assert not any("GAGAL" in b or "SALAH" in b for b in baris)


async def test_diagnosa_melaporkan_masalah(cfg_esa: Settings, idp: IdP, jam: Any):
    salah = await KlienEsaOffice(replace(cfg_esa, esa_client_secret=""), idp, jam=jam).diagnosa()
    assert len(salah) == 1 and "SALAH" in salah[0] and "ESA_OFFICE_CLIENT_SECRET" in salah[0]

    klien = KlienEsaOffice(cfg_esa, idp, jam=jam)
    idp.putus = True
    mati = await klien.diagnosa()
    assert any("Discovery          : GAGAL" in b for b in mati)
    idp.putus = False

    idp.override["/jwks"] = lambda r: Balasan(500)
    jwks = await klien.diagnosa()
    assert any("JWKS               : GAGAL" in b for b in jwks) and any("Discovery          : OK" in b for b in jwks)

    idp.override.clear()
    bingung = await klien.diagnosa()
    assert not any("PERINGATAN" in b for b in bingung)
    idp.ubah_jwks = lambda d: d["keys"].append({**d["keys"][0], "kid": ""})
    idp.jwks_isi = [idp.rsa, idp.ec]
    assert any("PERINGATAN" in b for b in await klien.diagnosa())


def test_ringkas_membatasi_dan_membersihkan():
    assert eo.ringkas("a\nb\x00c") == "a b c"
    assert len(eo.ringkas("x" * 1000, 50)) == 51 and eo.ringkas("x" * 1000, 50).endswith("…")
