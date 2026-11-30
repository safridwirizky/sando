"""Esa Office tiruan (penyedia identitas OpenID Connect) untuk uji SSO, tanpa jaringan.

``IdP`` adalah ``app.esa_office.Transport``: permintaan klien SANDO ditangani langsung di proses
yang sama, jadi tidak ada soket, port, atau proxy. Ia menirukan Esa Office secukupnya: dokumen
discovery, JWKS, /authorize (menolak parameter yang kurang), /token (autentikasi klien, kode sekali
pakai, PKCE S256), /userinfo, dan ID token bertanda tangan RS256/ES256 sungguhan. Tidak ada halaman
login: /authorize langsung menyetujui ``IdP.masuk_sebagai`` (atau menjawab access_denied bila None).

``browser_ke(url)`` memerankan browser yang membuka alamat /authorize.

Ini bukan bagian aplikasi dan tidak boleh dipakai di luar pengujian.
"""
import base64
import functools
import hashlib
import json
import os
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote_plus, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app.esa_office import EsaOfficeTidakTersedia, Respons

# Perangkat daerah dan pegawai contoh di Esa Office tiruan.
PD_DINKES = {"id": "pd-dinkes", "name": "Dinas Kesehatan"}
PD_DISTAN = {"id": "pd-distan", "name": "Dinas Ketahanan Pangan"}
PENGGUNA = {
    "sub-budi": {"name": "Budi Santoso", "nip": "198001012005011001", "phone_number": "081234567890",
                 "email": "budi@example.go.id", "perangkat_daerah": PD_DINKES},
    "sub-sari": {"name": "Sari Wulandari", "nip": "198505052010012002", "phone_number": "081298765432",
                 "email": "sari@example.go.id", "perangkat_daerah": PD_DISTAN},
}


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def s256(verifier: str) -> str:
    return b64(hashlib.sha256(verifier.encode("ascii")).digest())


def verifier_baru() -> str:
    """Seperti yang dibuat frontend: 32 byte acak dalam base64url = 43 karakter."""
    return b64(os.urandom(32))


class Kunci:
    """Pasangan kunci penandatangan beserta JWK publiknya."""

    def __init__(self, jenis: str, kid: str):
        self.kid, self.jenis = kid, jenis
        self.privat: Any                        # RSA atau EC: tipenya ditentukan cabang di bawah
        algo: Any
        if jenis == "RSA":
            self.privat, self.alg, algo = rsa.generate_private_key(65537, 2048), "RS256", RSAAlgorithm
        else:
            self.privat, self.alg, algo = ec.generate_private_key(ec.SECP256R1()), "ES256", ECAlgorithm
        self.jwk = {**algo.to_jwk(self.privat.public_key(), as_dict=True), "kid": kid, "use": "sig", "alg": self.alg}


@functools.cache
def kunci_tetap(nama: str) -> Kunci:
    """Pembangkitan kunci RSA 2048 lambat; satu set cukup untuk seluruh sesi uji."""
    return {"rsa": lambda: Kunci("RSA", "rsa-1"), "ec": lambda: Kunci("EC", "ec-1"),
            "rsa_lain": lambda: Kunci("RSA", "rsa-2")}[nama]()


@dataclass
class Permintaan:
    metode: str
    path: str
    params: dict[str, str]
    header: dict[str, str]


@dataclass
class Balasan:
    status: int
    isi: bytes = b""
    header: dict[str, str] = field(default_factory=dict)


def json_balasan(status: int, isi: Any, **header: str) -> Balasan:
    return Balasan(status, json.dumps(isi).encode(), dict(header))


class IdP:
    CLIENT_ID = "sando-uji"
    # Sengaja memuat karakter yang harus di-form-urlencode pada autentikasi Basic (RFC 6749 2.3.1).
    CLIENT_SECRET = "rahasia uji:+/=&%"
    ISSUER = "https://esa-office.example.go.id"
    REDIRECT_URI = "https://sando.example.go.id/api/auth/esa/callback"

    def __init__(self) -> None:
        self.rsa, self.ec, self.rsa_lain = kunci_tetap("rsa"), kunci_tetap("ec"), kunci_tetap("rsa_lain")
        self.issuer, self.redirect_uri = self.ISSUER, self.REDIRECT_URI
        # Semua rahasia yang pernah terbit (tidak ikut reset): untuk memeriksa kebocoran.
        self.arsip: dict[str, list[str]] = {"kode": [], "akses": [], "id_token": []}
        self.reset()

    # -------------------------------- keadaan ---------------------------------
    def reset(self) -> None:
        self.rekam: list[Permintaan] = []
        self.kode: dict[str, dict[str, Any]] = {}            # kode otorisasi -> info
        self.token_akses: dict[str, str] = {}                # access_token -> sub
        self.masuk_sebagai: str | None = None                # sub yang "sedang login" di Esa Office
        self.pengguna: dict[str, dict[str, Any]] = {k: json.loads(json.dumps(v)) for k, v in PENGGUNA.items()}
        self.kunci_tanda = self.rsa                          # kunci penandatangan ID token
        self.jwks_isi = [self.rsa, self.ec]
        self.override: dict[str, Callable[[Permintaan], Balasan | None]] = {}
        self.ubah_klaim: Callable[[dict[str, Any]], None] | None = None
        self.ubah_discovery: Callable[[dict[str, Any]], None] | None = None
        self.ubah_jwks: Callable[[dict[str, Any]], None] | None = None
        self.id_token_ganti: Callable[[dict[str, Any]], str] | None = None   # teks ID token yang dikirim apa adanya
        self.masa_id_token = 300
        self.sertakan_profil_di_id_token = True
        self.putus = False                                   # True: semua permintaan gagal seperti jaringan mati

    def permintaan(self, path: str | None = None, metode: str | None = None) -> list[Permintaan]:
        return [r for r in self.rekam if (path is None or r.path == path) and (metode is None or r.metode == metode)]

    # ------------------------------- dokumen ----------------------------------
    def discovery(self) -> dict[str, Any]:
        d = {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/authorize",
             "token_endpoint": f"{self.issuer}/token", "userinfo_endpoint": f"{self.issuer}/userinfo",
             "jwks_uri": f"{self.issuer}/jwks", "response_types_supported": ["code"],
             "subject_types_supported": ["public"],
             "id_token_signing_alg_values_supported": ["RS256", "ES256"],
             "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
             "code_challenge_methods_supported": ["S256"],
             "scopes_supported": ["openid", "profile", "email", "phone"]}
        if self.ubah_discovery:
            self.ubah_discovery(d)
        return d

    def jwks(self) -> dict[str, Any]:
        d = {"keys": [dict(k.jwk) for k in self.jwks_isi]}   # salinan: uji boleh mengubahnya tanpa merusak kunci
        if self.ubah_jwks:
            self.ubah_jwks(d)
        return d

    def klaim_profil(self, sub: str) -> dict[str, Any]:
        return dict(self.pengguna[sub])

    def klaim_id_token(self, sub: str, nonce: str) -> dict[str, Any]:
        sekarang = int(time.time())
        klaim: dict[str, Any] = {"iss": self.issuer, "sub": sub, "aud": self.CLIENT_ID, "iat": sekarang,
                                 "exp": sekarang + self.masa_id_token, "nonce": nonce}
        if self.sertakan_profil_di_id_token:
            klaim.update(self.klaim_profil(sub))
        if self.ubah_klaim:
            self.ubah_klaim(klaim)
        return klaim

    def tanda_tangan(self, klaim: dict[str, Any], *, alg: str | None = None, kunci: Kunci | None = None,
                     kid: str | None = "-") -> str:
        """ID token bertanda tangan. ``kunci`` bawaannya kunci aktif; ``kid`` "-" = kid kunci itu, None = tanpa kid."""
        kunci = kunci or self.kunci_tanda
        kid = kunci.kid if kid == "-" else kid
        return jwt.encode(klaim, kunci.privat, algorithm=alg or kunci.alg, headers={"kid": kid} if kid else None)

    def terbitkan_kode(self, q: Mapping[str, str], sub: str) -> str:
        kode = secrets.token_urlsafe(24)
        self.kode[kode] = {"sub": sub, "nonce": q["nonce"], "challenge": q["code_challenge"],
                           "redirect_uri": q["redirect_uri"], "client_id": q["client_id"],
                           "kedaluwarsa": time.time() + 60, "dipakai": False}
        self.arsip["kode"].append(kode)
        return kode

    # ---------------------------- Transport (SANDO) ---------------------------
    async def kirim(self, metode: str, url: str, *, form: Mapping[str, str] | None = None,
                    header: Mapping[str, str] | None = None, timeout: float) -> Respons:
        if self.putus:
            raise EsaOfficeTidakTersedia("tidak bisa menghubungi Esa Office tiruan (jaringan diputus)")
        b = self.tangani(metode, url, form=form, header=header)
        return Respons(b.status, b.isi)

    def browser_ke(self, url: str) -> Balasan:
        """Browser membuka ``url`` (tanpa mengikuti pengalihan)."""
        return self.tangani("GET", url)

    # ------------------------------- penangan ---------------------------------
    def tangani(self, metode: str, url: str, *, form: Mapping[str, str] | None = None,
                header: Mapping[str, str] | None = None) -> Balasan:
        p = urlsplit(url)
        if f"{p.scheme}://{p.netloc}" != self.issuer:
            raise EsaOfficeTidakTersedia(f"tidak bisa menghubungi {p.netloc} (host tidak dikenal oleh Esa Office tiruan)")
        q = {k: v[-1] for k, v in parse_qs(p.query, keep_blank_values=True).items()}
        form_d = dict(form or {})
        header_d = {k.lower(): v for k, v in (header or {}).items()}
        req = Permintaan(metode, p.path, {**q, **form_d}, header_d)
        self.rekam.append(req)
        ganti = self.override.get(p.path)
        if ganti is not None:
            hasil = ganti(req)
            if hasil is not None:
                return hasil
        if metode == "GET" and p.path == "/.well-known/openid-configuration":
            return json_balasan(200, self.discovery())
        if metode == "GET" and p.path == "/jwks":
            return json_balasan(200, self.jwks())
        if metode == "GET" and p.path == "/authorize":
            return self._otorisasi(q)
        if metode == "POST" and p.path == "/token":
            return self._token(form_d, header_d)
        if metode == "GET" and p.path == "/userinfo":
            auth = header_d.get("authorization", "")
            sub = self.token_akses.get(auth[7:]) if auth.startswith("Bearer ") else None
            if sub is None:
                return json_balasan(401, {"error": "invalid_token"})
            return json_balasan(200, {"sub": sub, **self.klaim_profil(sub)})
        return json_balasan(404, {"error": "tidak_ada"})

    def _otorisasi(self, q: Mapping[str, str]) -> Balasan:
        # Galat pada client_id/redirect_uri tidak boleh dialihkan (OIDC Core 3.1.2.6).
        if q.get("client_id") != self.CLIENT_ID:
            return Balasan(400, b"client_id tidak dikenal", {"Content-Type": "text/plain"})
        if q.get("redirect_uri") != self.redirect_uri:
            return Balasan(400, b"redirect_uri tidak terdaftar", {"Content-Type": "text/plain"})

        def balas(**isi: str) -> Balasan:
            if q.get("state"):
                isi["state"] = q["state"]
            return Balasan(302, b"", {"Location": self.redirect_uri + "?" + urlencode(isi)})

        if q.get("response_type") != "code":
            return balas(error="unsupported_response_type")
        if "openid" not in q.get("scope", "").split():
            return balas(error="invalid_scope")
        if not q.get("state") or not q.get("nonce"):
            return balas(error="invalid_request", error_description="state dan nonce wajib")
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return balas(error="invalid_request", error_description="PKCE S256 wajib")
        if self.masuk_sebagai is None:
            return balas(error="access_denied")
        return balas(code=self.terbitkan_kode(q, self.masuk_sebagai))

    def _token(self, form: Mapping[str, str], header: Mapping[str, str]) -> Balasan:
        # Autentikasi klien: Basic (id:rahasia, masing-masing di-form-urlencode) atau di badan form.
        id_: str | None = form.get("client_id")
        rahasia: str | None = form.get("client_secret")
        auth = header.get("authorization", "")
        if auth.startswith("Basic "):
            try:
                id_, _, rahasia = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                id_, rahasia = unquote_plus(id_), unquote_plus(rahasia)
            except ValueError:
                id_ = rahasia = None
        if (id_, rahasia) != (self.CLIENT_ID, self.CLIENT_SECRET):
            return json_balasan(401, {"error": "invalid_client"}, **{"WWW-Authenticate": "Basic"})
        if form.get("grant_type") != "authorization_code":
            return json_balasan(400, {"error": "unsupported_grant_type"})
        info = self.kode.get(form.get("code", ""))
        if info is None or info["dipakai"] or info["kedaluwarsa"] < time.time() or info["client_id"] != id_:
            return json_balasan(400, {"error": "invalid_grant"})
        info["dipakai"] = True
        verifier = form.get("code_verifier", "")
        if (form.get("redirect_uri") != info["redirect_uri"] or not 43 <= len(verifier) <= 128
                or b64(hashlib.sha256(verifier.encode("ascii", "replace")).digest()) != info["challenge"]):
            return json_balasan(400, {"error": "invalid_grant"})
        akses = secrets.token_urlsafe(24)
        self.token_akses[akses] = info["sub"]
        klaim = self.klaim_id_token(info["sub"], info["nonce"])
        id_token = self.id_token_ganti(klaim) if self.id_token_ganti else self.tanda_tangan(klaim)
        self.arsip["akses"].append(akses)
        self.arsip["id_token"].append(id_token)
        return json_balasan(200, {"access_token": akses, "token_type": "Bearer", "expires_in": 300,
                                  "id_token": id_token})
