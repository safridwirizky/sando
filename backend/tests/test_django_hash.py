"""Pemeriksa hash PBKDF2 gaya Django (app/django_hash.py).
Murni (hanya stdlib): ``pytest tests/test_django_hash.py``.

Selain vektor uji baku di bawah, pemeriksa ini sudah dicocokkan satu kali dengan hash buatan Django
sungguhan (1.000.000 iterasi) dari ``backend/db.sqlite3`` lama: semua akun operator yang kata
sandinya belum diganti terverifikasi. Hasil itu tidak dijadikan uji tetap supaya uji tidak
bergantung pada data akun asli.
"""
import base64
import hashlib
import hmac
import time

import pytest

from app import django_hash
from app.django_hash import ALGORITMA, MAKS_ITERASI, DjangoPBKDF2Hasher, buat_hash_django

H = DjangoPBKDF2Hasher()

# Vektor uji PBKDF2-HMAC-SHA256 yang diterbitkan luas: kata sandi "password", garam "salt", 32 byte.
VEKTOR = {
    1: "120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b",
    2: "ae4d0c95af6b46d32d0adff928f06dd02a303f8ef3c251dfd6e2d85a95474c43",
    4096: "c5e478d59288c841aa530db6845c4c8d962893a001ce4e11a4963873aa98134a",
}


def hash_vektor(iterasi: int) -> str:
    return f"{ALGORITMA}${iterasi}$salt${base64.b64encode(bytes.fromhex(VEKTOR[iterasi])).decode()}"


@pytest.mark.parametrize("iterasi", sorted(VEKTOR))
def test_vektor_baku_diterima_dan_salah_ditolak(iterasi):
    tersimpan = hash_vektor(iterasi)
    assert H.verify("password", tersimpan) is True
    assert H.verify("Password", tersimpan) is False
    assert H.verify("", tersimpan) is False


def test_buat_hash_django_berbentuk_django_dan_terverifikasi():
    tersimpan = buat_hash_django("RahasiaKuat2026", "garamku", iterasi=1000)
    algoritma, iterasi, garam, hasil = tersimpan.split("$")
    assert (algoritma, iterasi, garam) == ("pbkdf2_sha256", "1000", "garamku")
    assert base64.b64decode(hasil) == hashlib.pbkdf2_hmac("sha256", b"RahasiaKuat2026", b"garamku", 1000)
    assert H.verify("RahasiaKuat2026", tersimpan) and not H.verify("rahasiakuat2026", tersimpan)


def test_bawaan_satu_juta_iterasi_seperti_django():
    assert buat_hash_django.__defaults__ == (1_000_000,)


def test_kata_sandi_unicode_dan_bytes():
    sandi = "lètmein-ñ-日本語"
    tersimpan = buat_hash_django(sandi, "g", 10)
    assert H.verify(sandi, tersimpan)
    assert H.verify(sandi.encode("utf-8"), tersimpan)
    assert H.verify(sandi, tersimpan.encode("ascii"))                  # hash dalam bentuk bytes
    assert not H.verify("lètmein-n-日本語", tersimpan)


def test_garam_berbeda_menghasilkan_hash_berbeda_tetapi_keduanya_sah():
    a, b = buat_hash_django("sama", "garam-a", 10), buat_hash_django("sama", "garam-b", 10)
    assert a != b and H.verify("sama", a) and H.verify("sama", b)
    # hash yang garamnya ditukar tidak boleh lolos
    palsu = a.replace("garam-a", "garam-b")
    assert not H.verify("sama", palsu)


@pytest.mark.parametrize("tersimpan", [
    "",
    "pbkdf2_sha256",
    "pbkdf2_sha256$1000$garam",                       # bagian hash hilang
    "pbkdf2_sha256$abc$garam$AAAA",                  # iterasi bukan angka
    "pbkdf2_sha256$0$garam$AAAA",                    # iterasi nol
    "pbkdf2_sha256$-5$garam$AAAA",                   # iterasi negatif
    "pbkdf2_sha256$" + "9" * 5000 + "$garam$AAAA",    # angka terlalu panjang untuk int()
    f"pbkdf2_sha256${MAKS_ITERASI + 1}$garam$AAAA",  # di atas batas: tidak boleh menghitung
    "pbkdf2_sha1$1000$garam$AAAA",                   # algoritma lain
    "PBKDF2_SHA256$1000$garam$AAAA",                 # huruf besar-kecil dibedakan
    "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA",
    "x" * 10_000,
    "pbkdf2_sha256$1000$garam$é-bukan-base64",       # karakter non-ASCII pada hash tersimpan
])
def test_hash_rusak_ditolak_tanpa_melempar(tersimpan):
    assert H.verify("apa-saja", tersimpan) is False


def test_batas_iterasi_ditolak_seketika_bukan_dihitung():
    mulai = time.perf_counter()
    assert H.verify("x", f"pbkdf2_sha256${MAKS_ITERASI + 1}$garam$AAAA") is False
    assert H.verify("x", "pbkdf2_sha256$99999999999999$garam$AAAA") is False
    assert time.perf_counter() - mulai < 0.5


def test_perbandingan_memakai_compare_digest(monkeypatch):
    dipanggil = []
    asli = hmac.compare_digest
    monkeypatch.setattr(django_hash.hmac, "compare_digest", lambda a, b: dipanggil.append((a, b)) or asli(a, b))
    assert H.verify("password", hash_vektor(1))
    assert len(dipanggil) == 1 and all(isinstance(x, bytes) for x in dipanggil[0])


def test_identify():
    assert H.identify("pbkdf2_sha256$1$g$h") is True
    assert H.identify(b"pbkdf2_sha256$1$g$h") is True
    assert H.identify(b"\xff\xfe-bukan-utf8") is False
    for bukan in ("", "pbkdf2_sha256", "pbkdf2_sha1$1$g$h", "$argon2id$v=19$...", "!"):
        assert H.identify(bukan) is False, bukan


def test_tidak_pernah_membuat_hash_baru_dan_selalu_minta_ganti():
    with pytest.raises(NotImplementedError):
        H.hash("apa-saja")
    assert H.check_needs_rehash(hash_vektor(1)) is True
