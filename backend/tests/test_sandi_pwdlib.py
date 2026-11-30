"""Kata sandi lokal dengan pwdlib: Argon2 untuk hash baru, PBKDF2 Django lama tetap diterima lalu
ditingkatkan otomatis (app/security.py). Dilewati bila pwdlib/argon2 belum terpasang::

    uv run pytest tests/test_sandi_pwdlib.py
"""
import pytest

pytest.importorskip("pwdlib")
pytest.importorskip("argon2")

from app import security  # noqa: E402
from app.django_hash import buat_hash_django  # noqa: E402

SANDI = "RahasiaKuat2026"
SALAH = "SalahSalah-2026"


async def test_hash_baru_adalah_argon2_dan_terverifikasi():
    tersimpan = await security.hash_sandi(SANDI)
    assert tersimpan.startswith("$argon2id$")
    assert await security.periksa_sandi(SANDI, tersimpan) == (True, None)      # tak perlu diperbarui
    assert await security.periksa_sandi(SALAH, tersimpan) == (False, None)


async def test_hash_berulang_berbeda_karena_garam_acak():
    assert await security.hash_sandi(SANDI) != await security.hash_sandi(SANDI)


async def test_hash_django_lama_diterima_lalu_ditingkatkan_ke_argon2():
    lama = buat_hash_django(SANDI, "garamlama", iterasi=1000)
    cocok, baru = await security.periksa_sandi(SANDI, lama)
    assert cocok is True and baru is not None and baru.startswith("$argon2id$")
    assert await security.periksa_sandi(SANDI, baru) == (True, None)           # hash baru sudah final
    assert await security.periksa_sandi(SALAH, lama) == (False, None)          # salah: tidak ada hash baru


@pytest.mark.parametrize("tersimpan", [None, "", "!", "!tanpa-sandi-lokal", "teks-biasa", "$2b$12$bukanargon"])
async def test_tanpa_hash_atau_format_tak_dikenal_ditolak_tanpa_melempar(tersimpan):
    assert await security.periksa_sandi(SANDI, tersimpan) == (False, None)


async def test_surrogate_yatim_tidak_menjadi_galat_server():
    tersimpan = await security.hash_sandi(SANDI)
    assert await security.periksa_sandi("abc\ud800", tersimpan) == (False, None)
    assert await security.periksa_sandi("abc\ud800", None) == (False, None)
    assert await security.tiru_periksa_sandi("abc\ud800") is None


async def test_tiru_periksa_sandi_tidak_melempar():
    assert await security.tiru_periksa_sandi("apa-saja") is None
