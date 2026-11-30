"""SSO dengan Esa Office lewat OpenID Connect (OAuth 2.0 Authorization Code + PKCE).

Esa Office adalah penyedia identitas (IdP); SANDO adalah klien OIDC-nya. SANDO tidak
pernah melihat kata sandi Esa Office: pengguna mengetiknya hanya di halaman login
Esa Office. Alurnya:

  1. Frontend membuat ``verifier`` acak (disimpan di sessionStorage browser itu saja) dan
     mengarahkan browser ke /api/auth/esa/mulai?tantangan=SHA256(verifier).
     ``mulai_login()`` membuat ``state``, ``nonce``, dan pasangan PKCE, menyimpan semuanya
     beserta ``tantangan`` di cookie bertanda tangan (HttpOnly, SameSite=Lax, hanya
     terkirim ke /api/auth/esa/, 10 menit), lalu mengalihkan browser ke
     ``authorization_endpoint``.
  2. Pengguna login di Esa Office, yang mengalihkan browser kembali ke
     /api/auth/esa/callback?code=...&state=....
  3. ``identitas_dari_callback()`` mencocokkan ``state`` dengan cookie (mengikat hasil login
     ke browser yang memulainya), menukar ``code`` di ``token_endpoint`` (client secret +
     ``code_verifier``), lalu memeriksa ID token: tanda tangan lewat JWKS, ``iss``, ``aud``,
     ``exp``, ``iat``, dan ``nonce``. Nama, NIP, dan perangkat daerah dibaca dari klaim (atau
     dari ``userinfo`` bila tidak ada di ID token).
  4. ``esa_akun.sinkronkan_akun()`` mencari atau membuat akun SANDO "bayangan" (tanpa kata
     sandi) untuk (penyedia, subject) itu, dan ``esa_akun.terbitkan_tiket()`` menyimpan tiket
     sekali pakai yang terikat ke ``tantangan`` tadi. Browser dialihkan ke frontend dengan tiket
     di fragmen URL (tidak pernah dikirim ke server mana pun); frontend menukarnya bersama
     ``verifier`` lewat /api/auth/esa/tukar menjadi JWT SANDO (HS256, 12 jam) yang sama dengan
     hasil login lokal. Tanpa ``verifier`` yang cocok tiket tidak bisa ditukar, jadi tiket milik
     orang lain tidak bisa disodorkan ke korban lewat tautan.

Modul ini hanya mengurus protokol (jaringan + kriptografi) dan tidak menyentuh basis data;
aturan akun dan tiket ada di ``app/esa_akun.py``. Jaringan lewat ``Transport`` yang bisa
diganti, sehingga uji tidak membutuhkan server sungguhan.

Pembagian tugas: Esa Office menjawab "siapa orang ini" (ASN, NIP, nama, perangkat daerah);
SANDO menjawab "apa yang boleh ia lakukan di sini". Karena itu peran (admin/verifikator/
operator) tidak pernah datang dari Esa Office.

Aturan yang sengaja ketat:
  * Hanya tanda tangan asimetris (bawaan RS256/ES256) yang diterima; ID token tanpa tanda
    tangan atau ber-HMAC ditolak, dan algoritma ditentukan oleh konfigurasi SANDO, bukan oleh
    header token.
  * Kunci JWKS bertipe selain RSA/EC (mis. "oct") tidak pernah dipakai: itu pintu serangan
    "algorithm confusion".
  * Balasan Esa Office dibaca paling banyak 64 KiB dan paling lama ``ESA_OFFICE_TIMEOUT`` detik;
    pengalihan (redirect) tidak pernah diikuti, supaya kode, rahasia klien, dan token tidak
    diteruskan ke alamat lain.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import jwt

from . import konstanta as k
from .config import Settings

log = logging.getLogger("app.esa_office")

PENYEDIA = "esa-office"      # nilai Pengguna.identity_provider
NAMA_COOKIE = "sando_esa"
PATH_COOKIE = "/api/auth/esa/"
MASA_COOKIE = 600            # detik untuk menyelesaikan login di Esa Office
MASA_TIKET = 60              # detik antara callback dan penukaran tiket
MAKS_BADAN = 64 * 1024       # balasan Esa Office dibaca paling banyak sebesar ini
MAKS_SUB = 255               # panjang kolom Pengguna.external_subject
MAKS_NAMA = 200              # panjang kolom Pengguna.nama
MAKS_NIP = 25                # panjang kolom Pengguna.nip
MAKS_ID_PD = 100             # panjang kolom OPD.esa_id
LOOPBACK = ("localhost", "127.0.0.1", "::1")
POLA_TANTANGAN = re.compile(r"[A-Za-z0-9_-]{43}")        # base64url tanpa padding dari SHA-256 (32 byte)
POLA_VERIFIER = re.compile(r"[A-Za-z0-9_-]{43,128}")      # panjang yang sama dengan code_verifier RFC 7636
ASIMETRIS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512")
ALGORITMA_BAWAAN = ("RS256", "ES256")
TTL_DISCOVERY = 3600         # detik
TTL_JWKS = 3600
TTL_GAGAL = 15               # setelah discovery gagal, jangan coba lagi selama ini
JEDA_JWKS = 30               # jarak minimal antar unduhan ulang JWKS saat kid tak dikenal
TOLERANSI_JAM = 60           # detik selisih jam yang dimaafkan untuk exp/iat/nbf pada ID token
_AUD_COOKIE = "sando-esa-cookie"
_KONTEKS_KUNCI_COOKIE = b"sando.esa-office.oidc"


# ------------------------------- galat -------------------------------------

class EsaOfficeError(Exception):
    """Dasar semua galat SSO. ``kode`` dikirim ke frontend, yang memetakannya ke pesan tetap
    (teks dari luar tidak pernah tampil di UI); ``status`` dan ``pesan`` dipakai respons JSON.
    Argumen konstruktor (``detail``) hanya untuk log server."""

    kode = "gagal"
    status = 503
    pesan = "Masuk lewat Esa Office gagal. Coba lagi."

    def __init__(self, detail: str = ""):
        super().__init__(detail or self.pesan)


class KonfigurasiSalah(EsaOfficeError):
    """Setelan ESA_OFFICE_* tidak layak atau Esa Office menolak klien ini."""
    kode = "tidak_tersedia"
    pesan = "Masuk lewat Esa Office belum dikonfigurasi dengan benar. Hubungi administrator."


class EsaOfficeTidakTersedia(EsaOfficeError):
    """Jaringan, waktu habis, 5xx, atau balasan yang tidak dikenali."""
    kode = "tidak_tersedia"
    pesan = "Layanan Esa Office sedang tidak dapat dihubungi. Coba lagi beberapa saat lagi."


class SesiKedaluwarsa(EsaOfficeError):
    kode = "kedaluwarsa"
    status = 400
    pesan = "Sesi masuk kedaluwarsa atau tidak cocok. Mulai lagi dari tombol Masuk dengan Esa Office."


class LoginDibatalkan(EsaOfficeError):
    kode = "dibatalkan"
    status = 400
    pesan = "Masuk dibatalkan."


class TokenTidakValid(EsaOfficeError):
    kode = "gagal"
    status = 502
    pesan = "Jawaban Esa Office tidak dapat dipercaya. Coba lagi atau hubungi administrator."


class IdentitasTidakLengkap(EsaOfficeError):
    kode = "identitas_tidak_lengkap"
    status = 403
    pesan = "Data akun Esa Office Anda belum lengkap (nama atau perangkat daerah). Hubungi administrator."


class AkunDinonaktifkan(EsaOfficeError):
    kode = "akun_nonaktif"
    status = 403
    pesan = "Akun Anda dinonaktifkan di SANDO. Hubungi administrator."


class AkunGanda(EsaOfficeError):
    kode = "akun_ganda"
    status = 409
    pesan = "Ditemukan lebih dari satu akun SANDO untuk identitas ini. Hubungi administrator."


class TautanBelumDiizinkan(EsaOfficeError):
    kode = "belum_ditautkan"
    status = 403
    pesan = ("Akun verifikator/admin dengan NIP ini dibuat di SANDO dengan kata sandi lokal dan belum "
             "ditautkan ke Esa Office. Hubungi administrator.")


class OPDTidakDikenal(EsaOfficeError):
    kode = "opd_tidak_dikenal"
    status = 403
    pesan = "Perangkat daerah Anda di Esa Office belum terdaftar di SANDO. Hubungi administrator."


class TiketTidakValid(EsaOfficeError):
    kode = "tiket"
    status = 401
    pesan = "Tiket masuk tidak valid atau sudah kedaluwarsa. Ulangi masuk dengan Esa Office."


# ------------------------------ konfigurasi --------------------------------

@dataclass(frozen=True)
class Konfig:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str = ""
    scope: str = "openid profile"
    algoritma: tuple[str, ...] = ALGORITMA_BAWAAN
    timeout: float = 8.0


def _teks_setelan(nama: str, nilai: str, bawaan: str = "") -> str:
    nilai = (nilai or bawaan).strip()
    if not nilai:
        raise KonfigurasiSalah(f"{nama} belum diisi")
    if any(ord(c) < 32 or ord(c) == 127 for c in nilai):
        raise KonfigurasiSalah(f"{nama} memuat karakter kontrol")
    return nilai


def periksa_url(nama: str, url: str, *, boleh_query: bool = True) -> None:
    """Alamat harus https:// yang utuh (http:// hanya untuk loopback, demi pengujian lokal)."""
    if "#" in url:
        raise KonfigurasiSalah(
            f"{nama} memuat '#': bagian setelah '#' adalah rute halaman web dan tidak pernah dikirim "
            "ke server. Pakai alamat tanpa '#'.")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise KonfigurasiSalah(f"{nama} tidak boleh memuat spasi atau karakter kontrol.")
    try:
        p = urlsplit(url)
        p.port  # noqa: B018 -- memicu ValueError bila port tidak wajar
    except ValueError:
        raise KonfigurasiSalah(f"{nama} bukan alamat yang wajar.") from None
    if p.username is not None or p.password is not None:
        raise KonfigurasiSalah(f"{nama} tidak boleh memuat user:sandi di dalam alamat.")
    if not boleh_query and p.query:
        raise KonfigurasiSalah(f"{nama} tidak boleh memuat query (?...).")
    if p.scheme == "https" and p.hostname:
        return
    if p.scheme == "http" and p.hostname in LOOPBACK:  # hanya untuk pengujian lokal
        return
    raise KonfigurasiSalah(f"{nama} harus berupa alamat https:// yang utuh.")


def bangun_konfig(cfg: Settings) -> Konfig:
    """Setelan ESA_OFFICE_* yang sudah diperiksa; melempar KonfigurasiSalah yang menyebut
    variabel mana yang salah."""
    if not jwt.algorithms.has_crypto:
        raise KonfigurasiSalah('paket cryptography belum terpasang (tambahkan "PyJWT[crypto]" ke dependensi)')
    issuer = _teks_setelan("ESA_OFFICE_ISSUER", cfg.esa_issuer)
    periksa_url("ESA_OFFICE_ISSUER", issuer, boleh_query=False)
    redirect_uri = _teks_setelan("ESA_OFFICE_REDIRECT_URI", cfg.esa_redirect_uri)
    periksa_url("ESA_OFFICE_REDIRECT_URI", redirect_uri)
    scope = " ".join(_teks_setelan("ESA_OFFICE_SCOPE", cfg.esa_scope, "openid profile").split())
    if "openid" not in scope.split():
        raise KonfigurasiSalah("ESA_OFFICE_SCOPE harus memuat 'openid'")
    algoritma = tuple(dict.fromkeys(a.strip() for a in cfg.esa_algoritma if a.strip())) or ALGORITMA_BAWAAN
    salah = [a for a in algoritma if a not in ASIMETRIS]
    if salah:
        raise KonfigurasiSalah(
            f"ESA_OFFICE_ALGORITMA hanya boleh berisi algoritma asimetris ({', '.join(ASIMETRIS)}); "
            f"tidak diizinkan: {', '.join(salah)}")
    timeout = cfg.esa_timeout if cfg.esa_timeout and cfg.esa_timeout > 0 else 8.0
    return Konfig(issuer=issuer, client_id=_teks_setelan("ESA_OFFICE_CLIENT_ID", cfg.esa_client_id),
                  client_secret=_teks_setelan("ESA_OFFICE_CLIENT_SECRET", cfg.esa_client_secret),
                  redirect_uri=redirect_uri, scope=scope, algoritma=algoritma, timeout=float(timeout))


# ------------------------------ transport HTTP -----------------------------

def ringkas(v: object, n: int = 120) -> str:
    """Teks aman untuk log: tanpa karakter kontrol (cegah pemalsuan baris log) dan dipotong."""
    t = re.sub(r"[\x00-\x1f\x7f]", " ", str(v))
    return t if len(t) <= n else t[:n] + "…"


@dataclass(frozen=True)
class Respons:
    status: int
    isi: bytes


class Transport(Protocol):
    """Satu-satunya pintu jaringan klien ini. GET, atau POST form bila ``form`` diisi. Status
    apa pun dikembalikan apa adanya; galat (``EsaOfficeTidakTersedia``) dilempar hanya bila Esa
    Office tidak terjangkau atau terlalu lambat. Implementasi wajib tidak mengikuti redirect dan
    membaca isi paling banyak ``MAKS_BADAN`` byte dalam ``timeout`` detik."""

    async def kirim(self, metode: str, url: str, *, form: Mapping[str, str] | None = None,
                    header: Mapping[str, str] | None = None, timeout: float) -> Respons: ...


class TransportHttpx:
    """Transport bawaan: ``httpx.AsyncClient`` (httpx ikut terpasang bersama ``fastapi[standard]``).

    Satu klien per permintaan: login Esa Office jarang terjadi, dan tanpa kolam koneksi tidak ada
    siklus hidup yang perlu dirawat. Rahasia (client secret, kode, token) hanya lewat body/header
    dan tidak pernah masuk ke pesan galat."""

    async def kirim(self, metode: str, url: str, *, form: Mapping[str, str] | None = None,
                    header: Mapping[str, str] | None = None, timeout: float) -> Respons:
        try:
            import httpx
        except ImportError:
            raise KonfigurasiSalah('paket httpx belum terpasang (ikut dengan "fastapi[standard]")') from None
        kepala = {"Accept": "application/json", "User-Agent": "SANDO-SSO/2.0",
                  "Accept-Encoding": "identity", **(header or {})}   # tanpa kompresi: tak ada bom dekompresi
        # Pengujian lokal di loopback: jangan lewat proxy dari lingkungan.
        loopback = urlsplit(url).hostname in LOOPBACK
        try:
            # asyncio.timeout = tenggat KESELURUHAN; timeout httpx hanya membatasi tiap tahap, dan
            # server yang menetes satu byte tiap beberapa detik bisa menahan permintaan berjam-jam.
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(follow_redirects=False, trust_env=not loopback,
                                             timeout=timeout) as klien:
                    async with klien.stream(metode, url, data=dict(form) if form is not None else None,
                                            headers=kepala) as resp:
                        potongan: list[bytes] = []
                        jumlah = 0
                        async for data in resp.aiter_raw(4096):
                            potongan.append(data)
                            jumlah += len(data)
                            if jumlah >= MAKS_BADAN:
                                break
                        return Respons(resp.status_code, b"".join(potongan)[:MAKS_BADAN])
        except TimeoutError:
            raise EsaOfficeTidakTersedia(f"Esa Office terlalu lambat menjawab {ringkas(url, 80)}") from None
        except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError, OSError, ValueError) as e:
            raise EsaOfficeTidakTersedia(
                f"tidak bisa menghubungi {ringkas(url, 80)} ({type(e).__name__}: {ringkas(e)})") from None


def _json(mentah: bytes) -> Any:
    try:
        return json.loads(mentah) if mentah else None
    except (ValueError, RecursionError):  # ValueError mencakup UnicodeDecodeError dan JSONDecodeError
        return None


# ------------------------------- discovery & JWKS --------------------------

@dataclass(frozen=True)
class Discovery:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str          # "" bila Esa Office tidak menyediakannya
    metode_auth: str                # client_secret_basic | client_secret_post
    pkce_diiklankan: bool           # code_challenge_methods_supported memuat S256
    algoritma_diiklankan: tuple[str, ...]


@dataclass(frozen=True)
class KunciJWK:
    kid: str
    kty: str
    alg: str
    kunci: Any = field(repr=False)


def parse_discovery(isi: Any, konfig: Konfig, url: str = "") -> Discovery:
    """Periksa dokumen discovery; melempar KonfigurasiSalah bila Esa Office tidak cocok untuk SANDO."""
    if not isinstance(isi, dict):
        raise EsaOfficeTidakTersedia(f"dokumen discovery {url} bukan objek JSON")
    if isi.get("issuer") != konfig.issuer:
        raise KonfigurasiSalah(
            f"issuer pada dokumen discovery ({ringkas(isi.get('issuer'))!r}) tidak sama persis dengan "
            f"ESA_OFFICE_ISSUER ({konfig.issuer!r})")
    titik: dict[str, str] = {}
    for nama in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        v = isi.get(nama)
        if not isinstance(v, str) or not v:
            raise KonfigurasiSalah(f"dokumen discovery tidak memuat {nama}")
        periksa_url(nama, v)
        titik[nama] = v
    userinfo = isi.get("userinfo_endpoint") or ""
    if userinfo:
        if not isinstance(userinfo, str):
            raise KonfigurasiSalah("userinfo_endpoint pada dokumen discovery bukan teks")
        periksa_url("userinfo_endpoint", userinfo)
    jenis = isi.get("response_types_supported")
    if isinstance(jenis, list) and "code" not in jenis:
        raise KonfigurasiSalah("Esa Office tidak mendukung response_type=code")
    metode_pkce = isi.get("code_challenge_methods_supported")
    if isinstance(metode_pkce, list) and "S256" not in metode_pkce:
        raise KonfigurasiSalah("Esa Office tidak mendukung PKCE S256")
    alg = isi.get("id_token_signing_alg_values_supported")
    diiklankan = tuple(a for a in alg if isinstance(a, str)) if isinstance(alg, list) else ()
    if diiklankan and not set(diiklankan) & set(konfig.algoritma):
        raise KonfigurasiSalah(
            f"Esa Office menandatangani ID token dengan {list(diiklankan)}; tidak ada yang diizinkan "
            f"ESA_OFFICE_ALGORITMA ({', '.join(konfig.algoritma)})")
    metode = isi.get("token_endpoint_auth_methods_supported")
    if metode is None:
        pilihan = "client_secret_basic"  # bawaan OIDC bila tidak diiklankan
    elif isinstance(metode, list) and "client_secret_basic" in metode:
        pilihan = "client_secret_basic"
    elif isinstance(metode, list) and "client_secret_post" in metode:
        pilihan = "client_secret_post"
    else:
        raise KonfigurasiSalah("token endpoint Esa Office tidak menerima client_secret_basic maupun client_secret_post")
    return Discovery(
        authorization_endpoint=titik["authorization_endpoint"], token_endpoint=titik["token_endpoint"],
        jwks_uri=titik["jwks_uri"], userinfo_endpoint=userinfo, metode_auth=pilihan,
        pkce_diiklankan=isinstance(metode_pkce, list) and "S256" in metode_pkce,
        algoritma_diiklankan=diiklankan)


def parse_jwks(isi: Any) -> list[KunciJWK]:
    if not isinstance(isi, dict) or not isinstance(isi.get("keys"), list):
        raise EsaOfficeTidakTersedia('JWKS bukan {"keys": [...]}')
    hasil: list[KunciJWK] = []
    for kunci_json in isi["keys"][:32]:
        # Hanya kunci publik RSA/EC untuk tanda tangan. Kunci "oct" (HMAC) sengaja tidak pernah
        # dipakai: itu pintu serangan "algorithm confusion".
        if (not isinstance(kunci_json, dict) or kunci_json.get("kty") not in ("RSA", "EC")
                or kunci_json.get("use") not in (None, "sig")):
            continue
        try:
            kunci = jwt.PyJWK(kunci_json).key
        except Exception:  # noqa: BLE001 -- satu kunci rusak tidak boleh menggagalkan yang lain
            continue
        hasil.append(KunciJWK(kid=str(kunci_json.get("kid") or ""), kty=kunci_json["kty"],
                              alg=str(kunci_json.get("alg") or ""), kunci=kunci))
    if not hasil:
        raise EsaOfficeTidakTersedia("JWKS tidak memuat kunci tanda tangan RSA/EC yang bisa dipakai")
    return hasil


# ------------------------------ PKCE & pembantu ----------------------------

def tantangan_pkce(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def _tambah_query(url: str, pasangan: list[tuple[str, str]]) -> str:
    p = urlsplit(url)
    ada = parse_qsl(p.query, keep_blank_values=True)
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(ada + pasangan, quote_via=quote), ""))


def _kode_oauth(isi: Any) -> str:
    v = isi.get("error") if isinstance(isi, dict) else None
    return v if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", v) else ""


def tak_bisa_dikodekan(s: str) -> bool:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:  # mis. surrogat tunggal dari JSON "\ud800"
        return True
    return False


# -------------------------------- identitas ---------------------------------

@dataclass(frozen=True)
class IdentitasEsa:
    sub: str
    nama: str
    nip: str        # "" bila Esa Office tidak mengirimnya
    pd_id: str      # ID perangkat daerah yang stabil di Esa Office
    pd_nama: str


def _teks(v: object) -> str:
    """Teks bersih (tanpa karakter kontrol dan surrogat, spasi dirapikan); bukan string -> kosong."""
    if not isinstance(v, str):
        return ""
    v = v.encode("utf-8", "ignore").decode("utf-8")
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", v).split())


def _id_teks(v: object, maks: int) -> str:
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        return ""
    try:
        t = str(v).strip()
    except ValueError:  # bilangan bulat berdigit ribuan
        return ""
    if not t or len(t) > maks or any(ord(c) < 32 or ord(c) == 127 for c in t) or tak_bisa_dikodekan(t):
        return ""
    return t


def _nip(v: object) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise IdentitasTidakLengkap("klaim nip bukan teks atau angka")
    try:
        t = "".join(str(v).split())
    except ValueError:
        raise IdentitasTidakLengkap("klaim nip tidak wajar") from None
    if not re.fullmatch(r"[0-9]{1,%d}" % MAKS_NIP, t):
        raise IdentitasTidakLengkap("klaim nip tidak wajar (harus angka, tanpa spasi)")
    return t


def ambil_identitas(klaim: dict[str, Any]) -> IdentitasEsa:
    """Baca klaim ``name``, ``nip``, dan ``perangkat_daerah {id, name}``. Nama dan ID perangkat
    daerah wajib; NIP boleh kosong tetapi bila ada harus berupa angka."""
    pd = klaim.get("perangkat_daerah")
    pd = pd if isinstance(pd, dict) else {}
    nama, pd_id = _teks(klaim.get("name")), _id_teks(pd.get("id"), MAKS_ID_PD)
    if not nama:
        raise IdentitasTidakLengkap("klaim name kosong")
    if not pd_id:
        raise IdentitasTidakLengkap("klaim perangkat_daerah.id kosong")
    return IdentitasEsa(sub=klaim["sub"], nama=nama[:MAKS_NAMA], nip=_nip(klaim.get("nip")),
                        pd_id=pd_id, pd_nama=_teks(pd.get("name"))[:150])


# ------------------------------- klien --------------------------------------

class KlienEsaOffice:
    """Klien OIDC untuk satu konfigurasi (``Settings``). Cache discovery/JWKS hidup di instance
    ini (satu per aplikasi), bukan di variabel global, supaya uji dan aplikasi lain tidak saling
    memengaruhi."""

    def __init__(self, cfg: Settings, transport: Transport | None = None, *,
                 jam: Callable[[], float] = time.monotonic) -> None:
        self.cfg = cfg
        self._transport: Transport = transport or TransportHttpx()
        self._jam = jam
        self._konfig: Konfig | None = None
        self._cache: dict[tuple[str, str], tuple[Any, float]] = {}   # kunci -> (nilai, berlaku sampai)
        # Satu pengambilan pada satu waktu: bila Esa Office mati, hanya permintaan pertama yang
        # menunggu habis waktu; yang lain langsung melihat kegagalan yang baru saja dicatat.
        self._kunci_discovery = asyncio.Lock()
        self._kunci_jwks = asyncio.Lock()

    # ----------------------------- konfigurasi ------------------------------
    @property
    def aktif(self) -> bool:
        """SSO menyala bila ESA_OFFICE_ISSUER diisi; kosong = login lokal saja."""
        return bool(self.cfg.esa_issuer.strip())

    @property
    def login_lokal_dibatasi(self) -> bool:
        """True bila SSO menyala dan sandi lokal hanya untuk administrator."""
        return self.aktif and not self.cfg.esa_login_lokal

    def boleh_login_lokal(self, pengguna: Any) -> bool:
        return (not self.login_lokal_dibatasi or bool(pengguna.is_superuser)
                or pengguna.peran == k.ADMIN)

    def konfigurasi(self) -> Konfig:
        if self._konfig is None:
            self._konfig = bangun_konfig(self.cfg)
        return self._konfig

    def url_frontend(self, **fragmen: str) -> str:
        """Alamat frontend SANDO dengan ``fragmen`` di belakang '#' (mis. esa_tiket=...)."""
        url = _teks_setelan("ESA_OFFICE_FRONTEND_URL", self.cfg.esa_frontend_url)
        periksa_url("ESA_OFFICE_FRONTEND_URL", url)
        p = urlsplit(url)
        return urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, urlencode(fragmen)))

    # -------------------------------- cache ---------------------------------
    def reset_cache(self) -> None:
        self._cache.clear()

    def _cache_ambil(self, kunci: tuple[str, str]) -> Any:
        isi = self._cache.get(kunci)
        return isi[0] if isi is not None and isi[1] > self._jam() else None

    def _cache_simpan(self, kunci: tuple[str, str], nilai: Any, ttl: float) -> None:
        self._cache[kunci] = (nilai, self._jam() + ttl)

    # --------------------------------- HTTP ---------------------------------
    async def _http(self, url: str, *, form: Mapping[str, str] | None = None,
                    header: Mapping[str, str] | None = None, timeout: float) -> tuple[int, bytes]:
        r = await self._transport.kirim("POST" if form is not None else "GET", url,
                                        form=form, header=header, timeout=timeout)
        return r.status, r.isi

    # ------------------------------- discovery ------------------------------
    async def _ambil_discovery(self, konfig: Konfig) -> Discovery:
        url = konfig.issuer.rstrip("/") + "/.well-known/openid-configuration"
        status, mentah = await self._http(url, timeout=konfig.timeout)
        if status != 200:
            raise EsaOfficeTidakTersedia(f"dokumen discovery {url} dijawab HTTP {status}")
        return parse_discovery(_json(mentah), konfig, url)

    async def dokumen_discovery(self, konfig: Konfig) -> Discovery:
        """Dokumen discovery Esa Office, disimpan sejam. Kegagalan juga diingat sebentar supaya
        Esa Office yang mati tidak menahan tiap permintaan selama batas waktu penuh."""
        kunci = ("discovery", konfig.issuer)
        async with self._kunci_discovery:
            ada = self._cache_ambil(kunci)
            if ada is not None:
                if ada is False:
                    raise EsaOfficeTidakTersedia(
                        "dokumen discovery baru saja gagal diambil; dicoba lagi sebentar lagi")
                return ada
            try:
                disc = await self._ambil_discovery(konfig)
            except EsaOfficeError:
                self._cache_simpan(kunci, False, TTL_GAGAL)
                raise
            self._cache_simpan(kunci, disc, TTL_DISCOVERY)
            return disc

    # --------------------------------- JWKS ---------------------------------
    async def _muat_jwks(self, konfig: Konfig, disc: Discovery) -> list[KunciJWK]:
        status, mentah = await self._http(disc.jwks_uri, timeout=konfig.timeout)
        if status != 200:
            raise EsaOfficeTidakTersedia(f"JWKS dijawab HTTP {status}")
        return parse_jwks(_json(mentah))

    async def _jwks_segar(self, konfig: Konfig, disc: Discovery) -> list[KunciJWK]:
        daftar = await self._muat_jwks(konfig, disc)
        self._cache_simpan(("jwks", konfig.issuer), daftar, TTL_JWKS)
        self._cache_simpan(("jwks-diunduh", konfig.issuer), True, JEDA_JWKS)
        return daftar

    async def _kunci_publik(self, konfig: Konfig, disc: Discovery, kid: str | None, alg: str) -> Any:
        kty = "RSA" if alg.startswith(("RS", "PS")) else "EC"

        def pilih(daftar: list[KunciJWK]) -> KunciJWK | None:
            cocok = [x for x in daftar if x.kty == kty and (not x.alg or x.alg == alg)]
            if kid:
                cocok = [x for x in cocok if x.kid == kid]
            return cocok[0] if len(cocok) == 1 else None  # tanpa kid dan kuncinya >1: ambigu, jangan menebak

        async with self._kunci_jwks:
            daftar = self._cache_ambil(("jwks", konfig.issuer))
            segar = daftar is None
            if segar:
                daftar = await self._jwks_segar(konfig, disc)
            kunci = pilih(daftar)
            if kunci is None and not segar and self._cache_ambil(("jwks-diunduh", konfig.issuer)) is None:
                kunci = pilih(await self._jwks_segar(konfig, disc))  # Esa Office mungkin baru merotasi kunci
        if kunci is None:
            raise TokenTidakValid(f"tidak ada kunci JWKS yang cocok untuk kid={ringkas(kid, 40)!r} alg={alg}")
        return kunci.kunci

    # ------------------------------ cookie sesi -----------------------------
    def _kunci_cookie(self) -> bytes:
        """Kunci turunan: cookie sesi dan token akses SANDO sama-sama HS256 dari SECRET_KEY, jadi
        cookie diberi kunci dan ``aud`` tersendiri supaya yang satu tak pernah sah sebagai yang lain."""
        return hmac.new(self.cfg.secret_key.encode("utf-8"), _KONTEKS_KUNCI_COOKIE, hashlib.sha256).digest()

    def _tulis_cookie(self, isi: dict[str, str]) -> str:
        kedaluwarsa = datetime.now(timezone.utc) + timedelta(seconds=MASA_COOKIE)
        return jwt.encode({**isi, "aud": _AUD_COOKIE, "exp": kedaluwarsa}, self._kunci_cookie(), algorithm="HS256")

    def _baca_cookie(self, nilai: str | None) -> dict[str, str]:
        if not nilai:
            raise SesiKedaluwarsa("cookie sesi login tidak ada")
        try:
            isi = jwt.decode(nilai, self._kunci_cookie(), algorithms=["HS256"], audience=_AUD_COOKIE,
                             options={"require": ["exp", "aud"]})
        except (jwt.PyJWTError, ValueError, TypeError):  # kedaluwarsa pun turunan PyJWTError
            raise SesiKedaluwarsa("cookie sesi login tidak sah atau sudah kedaluwarsa") from None
        if not all(isinstance(isi.get(x), str) and isi[x] for x in ("s", "n", "v", "t")):
            raise SesiKedaluwarsa("isi cookie sesi login tidak lengkap")
        return isi

    def pasang_cookie(self, resp: Any, nilai: str) -> None:
        resp.set_cookie(NAMA_COOKIE, nilai, max_age=MASA_COOKIE, path=PATH_COOKIE,
                        secure=self.cfg.cookie_aman, httponly=True, samesite="lax")

    def hapus_cookie(self, resp: Any) -> None:
        resp.delete_cookie(NAMA_COOKIE, path=PATH_COOKIE, secure=self.cfg.cookie_aman,
                           httponly=True, samesite="lax")

    # ------------------------------- awal login -----------------------------
    async def mulai_login(self, *, paksa_login: bool = False, tantangan: str = "") -> tuple[str, str]:
        """Awal login. Mengembalikan (alamat otorisasi di Esa Office, nilai cookie sesi untuk
        ``pasang_cookie``). ``paksa_login`` meminta Esa Office menanyakan kata sandi lagi
        (prompt=login), mis. setelah pengguna keluar dari SANDO di komputer bersama.

        ``tantangan`` (wajib) adalah SHA-256 dari ``verifier`` acak yang dibuat dan disimpan
        frontend di browsernya sendiri. Ia ikut di cookie bertanda tangan, lalu dipasang pada tiket
        yang terbit di callback: tiket itu hanya bisa ditukar oleh pemegang ``verifier`` yang sama
        (lihat ``esa_akun.tukar_tiket``)."""
        konfig = self.konfigurasi()
        if not isinstance(tantangan, str) or not POLA_TANTANGAN.fullmatch(tantangan):
            raise EsaOfficeError("tantangan pengikat dari frontend tidak ada atau bentuknya salah")
        disc = await self.dokumen_discovery(konfig)
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        pasangan = [("response_type", "code"), ("client_id", konfig.client_id),
                    ("redirect_uri", konfig.redirect_uri), ("scope", konfig.scope),
                    ("state", state), ("nonce", nonce),
                    ("code_challenge", tantangan_pkce(verifier)), ("code_challenge_method", "S256")]
        if paksa_login:
            pasangan.append(("prompt", "login"))
        cookie = self._tulis_cookie({"s": state, "n": nonce, "v": verifier, "t": tantangan})
        return _tambah_query(disc.authorization_endpoint, pasangan), cookie

    # ------------------------------ token endpoint --------------------------
    async def tukar_kode(self, konfig: Konfig, disc: Discovery, kode: str, verifier: str) -> dict[str, Any]:
        form = {"grant_type": "authorization_code", "code": kode, "redirect_uri": konfig.redirect_uri,
                "code_verifier": verifier}
        header: dict[str, str] = {}
        if disc.metode_auth == "client_secret_post":
            form["client_id"], form["client_secret"] = konfig.client_id, konfig.client_secret
        else:  # RFC 6749 2.3.1: id dan rahasia di-form-urlencode dulu, baru Base64
            kredensial = f"{quote(konfig.client_id, safe='')}:{quote(konfig.client_secret, safe='')}"
            header["Authorization"] = "Basic " + base64.b64encode(kredensial.encode("utf-8")).decode("ascii")
        status, mentah = await self._http(disc.token_endpoint, form=form, header=header, timeout=konfig.timeout)
        isi = _json(mentah)
        if status != 200:
            galat = _kode_oauth(isi)
            if status == 400 and galat == "invalid_grant":  # kode kedaluwarsa, terpakai, atau PKCE tak cocok
                raise SesiKedaluwarsa("token endpoint menolak kode (invalid_grant)")
            if status in (400, 401):
                raise KonfigurasiSalah(
                    f"token endpoint menolak permintaan (HTTP {status}, error={galat or '-'}); periksa "
                    "ESA_OFFICE_CLIENT_ID/SECRET, ESA_OFFICE_REDIRECT_URI, dan pendaftaran klien di Esa Office")
            raise EsaOfficeTidakTersedia(f"token endpoint dijawab HTTP {status}")
        if not isinstance(isi, dict) or not isinstance(isi.get("id_token"), str) or not isi["id_token"]:
            raise TokenTidakValid("balasan token endpoint tidak memuat id_token")
        return isi

    async def periksa_id_token(self, token: str, konfig: Konfig, disc: Discovery, nonce: str) -> dict[str, Any]:
        """Klaim ID token yang sudah terbukti sah, atau TokenTidakValid."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise TokenTidakValid("ID token bukan JWT yang wajar") from None
        alg, kid = header.get("alg"), header.get("kid")
        if not isinstance(alg, str) or alg not in konfig.algoritma:  # termasuk "none" dan HS*
            raise TokenTidakValid(f"algoritma ID token {ringkas(alg, 20)!r} tidak diizinkan")
        if kid is not None and not isinstance(kid, str):
            raise TokenTidakValid("kid pada header ID token bukan teks")
        kunci = await self._kunci_publik(konfig, disc, kid, alg)
        try:
            klaim = jwt.decode(
                token, kunci, algorithms=[alg], audience=konfig.client_id, issuer=konfig.issuer,
                leeway=TOLERANSI_JAM, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except (jwt.PyJWTError, ValueError, TypeError) as e:
            raise TokenTidakValid(f"ID token ditolak: {type(e).__name__}") from None
        n = klaim.get("nonce")
        if not isinstance(n, str) or not hmac.compare_digest(n.encode("utf-8", "replace"), nonce.encode("utf-8")):
            raise TokenTidakValid("nonce ID token tidak cocok")
        aud, azp = klaim.get("aud"), klaim.get("azp")
        if (isinstance(aud, list) and len(aud) > 1 and azp != konfig.client_id) or (
                azp is not None and azp != konfig.client_id):
            raise TokenTidakValid("azp ID token bukan klien ini")
        sub = klaim.get("sub")
        if (not isinstance(sub, str) or not sub or len(sub) > MAKS_SUB or sub != sub.strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in sub) or tak_bisa_dikodekan(sub)):
            raise TokenTidakValid("sub ID token tidak wajar")
        return klaim

    async def ambil_userinfo(self, konfig: Konfig, disc: Discovery, access_token: str, sub: str) -> dict[str, Any]:
        status, mentah = await self._http(disc.userinfo_endpoint, header={"Authorization": "Bearer " + access_token},
                                          timeout=konfig.timeout)
        if status != 200:
            raise EsaOfficeTidakTersedia(f"userinfo dijawab HTTP {status}")
        isi = _json(mentah)
        if not isinstance(isi, dict):
            raise EsaOfficeTidakTersedia("userinfo bukan objek JSON")
        if isi.get("sub") != sub:  # wajib sama (OIDC Core 5.3.2); beda berarti token tertukar
            raise TokenTidakValid("sub pada userinfo tidak sama dengan sub ID token")
        return isi

    async def _identitas_dari(self, klaim: dict[str, Any], access_token: Any, konfig: Konfig,
                              disc: Discovery) -> IdentitasEsa:
        """Dari klaim ID token; bila ada yang belum ada dan Esa Office punya userinfo, dilengkapi
        dari sana (klaim ID token yang bertanda tangan tetap menang)."""
        tambahan: dict[str, Any] = {}
        kurang = [x for x in ("name", "nip", "perangkat_daerah") if not klaim.get(x)]
        if kurang and disc.userinfo_endpoint and isinstance(access_token, str) and access_token:
            try:
                tambahan = await self.ambil_userinfo(konfig, disc, access_token, klaim["sub"])
            except EsaOfficeTidakTersedia as e:  # kelengkapannya diperiksa di bawah; sub tak cocok tetap menggagalkan
                log.warning("SSO Esa Office: userinfo tidak bisa diambil (%s)", e)
        return ambil_identitas({**tambahan, **klaim})

    # ------------------------------- callback -------------------------------
    async def identitas_dari_callback(self, *, code: str, state: str, galat: str,
                                      cookie: str | None) -> tuple[IdentitasEsa, str]:
        """Bagian jaringan dari penyelesaian login setelah Esa Office mengalihkan browser kembali.
        Mengembalikan (identitas terverifikasi, ``tantangan`` pengikat untuk tiket); melempar
        EsaOfficeError (``kode``) bila gagal. Urutan pemeriksaan disengaja: cookie, lalu state,
        baru Esa Office dihubungi -- callback tanpa cookie tidak menghabiskan kode siapa pun."""
        konfig = self.konfigurasi()
        sesi = self._baca_cookie(cookie)
        # Pengikat ke browser: tanpa ini, orang lain bisa menyuruh korban membuka tautan
        # callback berisi kode miliknya sendiri, dan korban masuk sebagai orang itu.
        if not state or not hmac.compare_digest(state.encode("utf-8", "replace"), sesi["s"].encode("utf-8")):
            raise SesiKedaluwarsa("state tidak cocok dengan cookie sesi")
        if galat:
            alasan = re.sub(r"[^A-Za-z0-9_.:-]", "", galat)[:64]
            if alasan == "access_denied":
                raise LoginDibatalkan("pengguna membatalkan login di Esa Office")
            if alasan in ("temporarily_unavailable", "server_error"):
                raise EsaOfficeTidakTersedia(f"Esa Office melaporkan {alasan}")
            raise EsaOfficeError(f"Esa Office menolak permintaan otorisasi: {alasan or '-'}")
        if not code or len(code) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in code):
            raise EsaOfficeError("kode otorisasi tidak ada atau tidak wajar")
        disc = await self.dokumen_discovery(konfig)
        tanggapan = await self.tukar_kode(konfig, disc, code, sesi["v"])
        klaim = await self.periksa_id_token(tanggapan["id_token"], konfig, disc, sesi["n"])
        identitas = await self._identitas_dari(klaim, tanggapan.get("access_token"), konfig, disc)
        return identitas, sesi["t"]

    # ------------------------------- pelaporan ------------------------------
    @staticmethod
    def laporkan(e: Exception) -> str:
        """Catat galat di log server dan kembalikan kode untuk frontend. Dipanggil dari dalam blok
        ``except``; galat yang tak terduga (bug) dicatat lengkap dengan tracebacknya tetapi ke
        pengguna hanya tampil sebagai "gagal"."""
        if isinstance(e, EsaOfficeError):
            # Yang dipicu pengguna cukup peringatan; yang menandakan masalah di sisi
            # konfigurasi/Esa Office/token adalah galat yang perlu dilihat admin.
            tingkat = log.error if isinstance(e, (KonfigurasiSalah, EsaOfficeTidakTersedia, TokenTidakValid)) \
                else log.warning
            tingkat("SSO Esa Office: %s [%s]", ringkas(e, 300), e.kode)
            return e.kode
        log.exception("SSO Esa Office: galat tak terduga")
        return "gagal"

    # -------------------------------- diagnosa ------------------------------
    async def diagnosa(self) -> list[str]:
        """Periksa konfigurasi dan Esa Office apa adanya (discovery, JWKS), lalu jelaskan apa yang
        perlu dilakukan. Tidak menulis ke basis data dan tidak pernah menampilkan rahasia."""
        try:
            konfig = self.konfigurasi()
        except EsaOfficeError as e:
            return [f"Konfigurasi        : SALAH -- {e}"]
        baris = [
            f"Issuer             : {konfig.issuer}",
            f"Client ID          : {konfig.client_id}",
            "Client secret      : terisi (tidak ditampilkan)",
            f"Redirect URI       : {konfig.redirect_uri}   <- daftarkan PERSIS ini di Esa Office",
            f"Scope              : {konfig.scope}",
            f"Algoritma diizinkan: {', '.join(konfig.algoritma)}",
        ]
        try:
            baris.append(f"Alamat frontend    : {self.url_frontend()}")
        except EsaOfficeError as e:
            baris.append(f"Alamat frontend    : SALAH -- {e}")
        self.reset_cache()
        try:
            disc = await self.dokumen_discovery(konfig)
        except EsaOfficeError as e:
            return baris + [f"Discovery          : GAGAL -- {e}",
                            "Jalankan perintah ini dari server SANDO: firewall/daftar putih domain keluar "
                            "atau pembatas IP di Esa Office bisa menghalangi."]
        baris += [
            "Discovery          : OK",
            f"  authorize        : {disc.authorization_endpoint}",
            f"  token            : {disc.token_endpoint}  (autentikasi klien: {disc.metode_auth})",
            f"  jwks             : {disc.jwks_uri}",
            f"  userinfo         : {disc.userinfo_endpoint or '(tidak ada)'}",
            "  PKCE S256        : " + ("diiklankan" if disc.pkce_diiklankan else
                                       "TIDAK diiklankan (code_challenge_methods_supported kosong); pastikan "
                                       "Esa Office menegakkannya"),
            f"  algoritma token  : {', '.join(disc.algoritma_diiklankan) or '(tidak diiklankan)'}",
        ]
        try:
            kunci = await self._muat_jwks(konfig, disc)
            baris.append(f"JWKS               : OK, {len(kunci)} kunci tanda tangan")
            baris += [f"  kid={x.kid or '(tanpa kid)'} kty={x.kty} alg={x.alg or '(tidak dinyatakan)'}" for x in kunci]
            if len(kunci) > 1 and not all(x.kid for x in kunci):
                baris.append("  PERINGATAN: ada lebih dari satu kunci tetapi sebagian tanpa kid; "
                             "token tidak bisa dicocokkan.")
        except EsaOfficeError as e:
            baris.append(f"JWKS               : GAGAL -- {e}")
        baris += ["", "Klaim yang dibutuhkan SANDO (ID token atau userinfo): sub, name, perangkat_daerah.id; "
                      "disarankan nip dan perangkat_daerah.name."]
        return baris
