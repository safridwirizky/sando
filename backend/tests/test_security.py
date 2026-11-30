"""Token akses (PyJWT) dan kebijakan kata sandi di app/security.py.

Murni: ``pytest tests/test_security.py``. Bagian yang butuh pwdlib/Argon2 ada di
``tests/test_sandi_pwdlib.py`` (dilewati otomatis bila pwdlib belum terpasang).
"""
import base64
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest

from app.config import Settings
from app.esa_office import KlienEsaOffice
from app.security import ALGORITMA_TOKEN, buat_token, galat_kebijakan_sandi, id_dari_token

PENGGUNA = SimpleNamespace(id=7, peran="operator", username="budi.santoso", nama="Budi Santoso",
                           nip="198701012010011001", email="budi@rotendao.go.id")


def nanti(**selisih) -> datetime:
    return datetime.now(timezone.utc) + timedelta(**selisih)


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=").decode()


def tanpa_b64(teks: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(teks + "=" * (-len(teks) % 4)))


# --------------------------------------------------------------------- token akses

def test_token_bolak_balik(cfg: Settings):
    token, kedaluwarsa = buat_token(cfg, PENGGUNA)
    assert id_dari_token(cfg, token) == 7
    isi = jwt.decode(token, cfg.secret_key, algorithms=[ALGORITMA_TOKEN])
    assert isi["sub"] == "7" and isinstance(isi["sub"], str)         # sub wajib teks (PyJWT >= 2.10)
    assert isi["peran"] == "operator"
    assert set(isi) == {"sub", "peran", "exp"}                       # bentuk sama dengan versi Django
    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    assert isi["exp"] == int(kedaluwarsa.timestamp())


@pytest.mark.parametrize("jam", [1, 12, 48])
def test_masa_berlaku_mengikuti_pengaturan(cfg: Settings, jam: int):
    _, kedaluwarsa = buat_token(replace(cfg, token_jam=jam), PENGGUNA)
    sisa = (kedaluwarsa - datetime.now(timezone.utc)).total_seconds()
    assert jam * 3600 - 5 < sisa <= jam * 3600
    assert kedaluwarsa.tzinfo is not None


def test_token_kedaluwarsa_ditolak(cfg: Settings):
    lama = jwt.encode({"sub": "7", "peran": "operator", "exp": nanti(seconds=-5)}, cfg.secret_key, "HS256")
    assert id_dari_token(cfg, lama) is None
    baru = jwt.encode({"sub": "7", "peran": "operator", "exp": nanti(seconds=60)}, cfg.secret_key, "HS256")
    assert id_dari_token(cfg, baru) == 7


def test_kunci_lain_ditolak(cfg: Settings):
    token, _ = buat_token(cfg, PENGGUNA)
    assert id_dari_token(replace(cfg, secret_key="kunci-lain-" + "y" * 40), token) is None


@pytest.mark.parametrize("muatan", [
    {"sub": "7"},                                   # tanpa exp: token abadi tidak boleh sah
    {"exp": 4_000_000_000},                         # tanpa sub
    {"sub": "tujuh", "exp": 4_000_000_000},         # sub bukan angka
    {"sub": "", "exp": 4_000_000_000},
    {"sub": "7.5", "exp": 4_000_000_000},
])
def test_klaim_wajib_dan_sub_harus_angka(cfg: Settings, muatan):
    assert id_dari_token(cfg, jwt.encode(muatan, cfg.secret_key, "HS256")) is None


def test_algoritma_none_ditolak(cfg: Settings):
    token = jwt.encode({"sub": "7", "exp": nanti(hours=1)}, "", algorithm="none")
    assert id_dari_token(cfg, token) is None


def test_algoritma_lain_dengan_kunci_yang_sama_ditolak(cfg: Settings):
    # HS384 (kunci uji 50 byte >= 48: tanpa peringatan panjang kunci)
    token = jwt.encode({"sub": "7", "exp": nanti(hours=1)}, cfg.secret_key, algorithm="HS384")
    assert id_dari_token(cfg, token) is None


def test_muatan_diubah_tanda_tangan_lama_ditolak(cfg: Settings):
    token, _ = buat_token(cfg, PENGGUNA)
    kepala, muatan, tanda_tangan = token.split(".")
    isi = tanpa_b64(muatan)
    isi["sub"] = "1"                                 # mencoba menjadi pengguna lain (mis. admin)
    palsu = ".".join((kepala, b64(isi), tanda_tangan))
    assert id_dari_token(cfg, palsu) is None
    assert id_dari_token(cfg, ".".join((kepala, muatan, tanda_tangan))) == 7      # kontrol: aslinya sah


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "bukan.token.sama.sekali", " ", "\x00", "eyJ.eyJ.sig"])
def test_sampah_ditolak_tanpa_melempar(cfg: Settings, token: str):
    assert id_dari_token(cfg, token) is None


def test_token_cookie_oidc_bukan_token_akses(cfg: Settings):
    """Cookie sementara OIDC memakai kunci turunan dan ``aud`` sendiri: tidak boleh bisa dipakai
    sebagai token akses meski sama-sama HS256 dan sama-sama diturunkan dari SECRET_KEY."""
    kunci_cookie = KlienEsaOffice(cfg)._kunci_cookie()
    token = jwt.encode({"sub": "7", "peran": "admin", "exp": nanti(minutes=5)}, kunci_cookie, "HS256")
    assert id_dari_token(cfg, token) is None


# --------------------------------------------------------------------- kebijakan kata sandi

def test_sandi_baik_lolos_dan_akun_baru_tanpa_pembanding():
    assert galat_kebijakan_sandi("Gunung-Kelimutu-2026") == []
    assert galat_kebijakan_sandi("budisantoso1") == []                # tanpa ``pengguna``: tak ada yang dibandingkan


def test_kemiripan_dengan_data_akun_yang_sudah_ada():
    galat = galat_kebijakan_sandi("budisantoso1", PENGGUNA)
    assert any("mirip dengan nama pengguna" in g for g in galat)
    assert galat_kebijakan_sandi("Gunung-Kelimutu-2026", PENGGUNA) == []


def test_atribut_kosong_pada_pengguna_tidak_menyebabkan_galat():
    tanpa = SimpleNamespace(username="x", nama="", nip=None, email=None)
    assert galat_kebijakan_sandi("Gunung-Kelimutu-2026", tanpa) == []


def test_aturan_dasar_tetap_berlaku():
    assert any("pendek" in g for g in galat_kebijakan_sandi("Ab1!"))
    assert any("umum" in g for g in galat_kebijakan_sandi("password123"))
    assert any("angka" in g for g in galat_kebijakan_sandi("4829175306"))


def test_surrogate_yatim_ditolak_bukan_meledak():
    """JSON ``"\\ud800"`` menghasilkan str yang tak bisa dikodekan UTF-8; harus jadi galat sopan."""
    assert galat_kebijakan_sandi("abcdefghij\ud800") == ["Kata sandi memuat karakter yang tidak valid."]
    assert galat_kebijakan_sandi("abcdefghij\ud800", PENGGUNA) == ["Kata sandi memuat karakter yang tidak valid."]
