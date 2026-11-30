"""Kata sandi lokal (pwdlib: Argon2) dan token akses (PyJWT).

Kata sandi lokal tetap dipakai untuk Administrator, verifikator, dan pengguna
non-ASN; ASN masuk lewat Esa Office (OIDC). Hash PBKDF2 buatan Django yang
terbawa dari versi lama tetap diterima, lalu otomatis diganti Argon2 begitu
pemiliknya berhasil masuk (``periksa_sandi`` mengembalikan hash baru itu).

Argon2 dan PBKDF2 sengaja dikerjakan di thread pool: keduanya sengaja lambat
(puluhan sampai ratusan milidetik) dan akan menahan event loop bila dipanggil
langsung dari fungsi async. pwdlib diimpor malas supaya modul ini (token, dsb.)
tetap bisa diimpor oleh alat yang tidak memerlukannya.
"""
import asyncio
import functools
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from .config import Settings
from .django_hash import DjangoPBKDF2Hasher
from .kebijakan_sandi import periksa_sandi as periksa_kebijakan_sandi

ALGORITMA_TOKEN = "HS256"


# ------------------------------------------------------------ kata sandi

@functools.cache
def _hasher() -> Any:
    from pwdlib import PasswordHash
    from pwdlib.hashers.argon2 import Argon2Hasher

    # Hasher pertama = yang dipakai membuat hash baru; sisanya hanya memverifikasi.
    return PasswordHash((Argon2Hasher(), DjangoPBKDF2Hasher()))


@functools.cache
def _hash_bohongan() -> str:
    return _hasher().hash("bukan-kata-sandi-siapa-pun")


def _utf8_sah(sandi: str) -> bool:
    """False bila ``sandi`` memuat surrogate yatim (mis. dari ``"\\ud800"`` di JSON): tak bisa
    dikodekan ke UTF-8, dan pustaka hash akan melempar ``UnicodeEncodeError`` (jadi HTTP 500)."""
    try:
        sandi.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _periksa_sinkron(sandi: str, tersimpan: str) -> tuple[bool, str | None]:
    from pwdlib.exceptions import UnknownHashError

    try:
        return _hasher().verify_and_update(sandi, tersimpan)
    except UnknownHashError:
        return False, None


def _bohongan_sinkron(sandi: str) -> None:
    _hasher().verify(sandi, _hash_bohongan())


async def hash_sandi(sandi: str) -> str:
    return await asyncio.to_thread(_hasher().hash, sandi)


async def periksa_sandi(sandi: str, tersimpan: str | None) -> tuple[bool, str | None]:
    """``(cocok, hash_baru)``. ``hash_baru`` tidak None bila hash tersimpan perlu
    diperbarui (mis. PBKDF2 Django -> Argon2); simpan ke kolom ``password_hash``.

    Tanpa hash tersimpan (akun tak berkata sandi lokal) tetap mengerjakan satu
    verifikasi tiruan, supaya lamanya balasan tidak membedakan "akun tidak ada /
    tanpa sandi" dari "sandi salah"."""
    sah = _utf8_sah(sandi)
    if not tersimpan or not sah:
        await asyncio.to_thread(_bohongan_sinkron, sandi if sah else "")
        return False, None
    return await asyncio.to_thread(_periksa_sinkron, sandi, tersimpan)


async def tiru_periksa_sandi(sandi: str) -> None:
    """Untuk username yang tidak ada: habiskan waktu yang setara satu verifikasi."""
    await asyncio.to_thread(_bohongan_sinkron, sandi if _utf8_sah(sandi) else "")


def galat_kebijakan_sandi(sandi: str, pengguna: Any | None = None) -> list[str]:
    """Pesan galat kebijakan kata sandi (kosong = lolos). Kemiripan dengan data akun
    hanya diperiksa bila ``pengguna`` (akun yang sudah ada) diberikan."""
    if not _utf8_sah(sandi):
        return ["Kata sandi memuat karakter yang tidak valid."]
    atribut: list[tuple[str, str]] = []
    if pengguna is not None:
        atribut = [("nama pengguna", pengguna.username), ("nama", pengguna.nama),
                   ("NIP", pengguna.nip), ("email", pengguna.email)]
    return periksa_kebijakan_sandi(sandi, atribut=atribut)


# ------------------------------------------------------------ token akses

def buat_token(cfg: Settings, pengguna: Any) -> tuple[str, datetime]:
    """Token akses: ``{"sub": id, "peran": ..., "exp": ...}`` HS256 -- bentuk yang sama
    dengan versi Django, jadi token yang masih berlaku tetap sah selama SECRET_KEY sama."""
    kedaluwarsa = datetime.now(timezone.utc) + timedelta(hours=cfg.token_jam)
    muatan = {"sub": str(pengguna.id), "peran": pengguna.peran, "exp": kedaluwarsa}
    return jwt.encode(muatan, cfg.secret_key, algorithm=ALGORITMA_TOKEN), kedaluwarsa


def id_dari_token(cfg: Settings, token: str) -> int | None:
    """ID pengguna dari token akses yang sah dan belum kedaluwarsa; selain itu None."""
    try:
        muatan = jwt.decode(token, cfg.secret_key, algorithms=[ALGORITMA_TOKEN],
                            options={"require": ["exp", "sub"]})
        return int(muatan["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        return None
