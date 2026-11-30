"""Pemeriksa hash kata sandi format Django (``pbkdf2_sha256$iterasi$garam$hash``).

Akun hasil migrasi dari versi Django membawa hash PBKDF2-nya apa adanya, jadi
pengguna tetap bisa masuk dengan kata sandi lama tanpa reset. Begitu berhasil
masuk, ``pwdlib`` (``PasswordHash.verify_and_update``) menggantinya dengan Argon2.

Modul ini murni stdlib dan memenuhi protokol ``pwdlib.hashers.base.HasherProtocol``
(``identify``, ``hash``, ``verify``, ``check_needs_rehash``) tanpa mengimpor pwdlib,
sehingga bisa diuji tanpa pustaka itu.
"""
import base64
import hashlib
import hmac

ALGORITMA = "pbkdf2_sha256"
# Batas atas iterasi: hash datang dari basis data kita sendiri, tetapi angka yang
# rusak (mis. 10**12) tidak boleh mengunci satu worker berjam-jam.
MAKS_ITERASI = 20_000_000


class DjangoPBKDF2Hasher:
    """Hanya untuk memverifikasi hash lama; tidak pernah dipakai membuat hash baru."""

    @classmethod
    def identify(cls, hash: str | bytes) -> bool:
        if isinstance(hash, bytes):
            hash = hash.decode("utf-8", "replace")
        return hash.startswith(f"{ALGORITMA}$")

    def hash(self, password: str | bytes, *, salt: bytes | None = None) -> str:
        raise NotImplementedError("Hash baru selalu dibuat dengan Argon2.")

    def verify(self, password: str | bytes, hash: str | bytes) -> bool:
        if isinstance(password, str):
            password = password.encode("utf-8")
        if isinstance(hash, bytes):
            hash = hash.decode("utf-8", "replace")
        try:
            algoritma, iterasi_teks, garam, tersimpan = hash.split("$", 3)
            iterasi = int(iterasi_teks)
        except ValueError:
            return False
        if algoritma != ALGORITMA or not 0 < iterasi <= MAKS_ITERASI:
            return False
        turunan = hashlib.pbkdf2_hmac("sha256", password, garam.encode("utf-8"), iterasi)
        hitung = base64.b64encode(turunan).decode("ascii").strip()
        return hmac.compare_digest(hitung.encode("ascii"), tersimpan.encode("utf-8", "replace"))

    def check_needs_rehash(self, hash: str | bytes) -> bool:
        return True   # selalu pindah ke Argon2 begitu kata sandinya terbukti benar


def buat_hash_django(password: str, garam: str, iterasi: int = 1_000_000) -> str:
    """Hanya untuk uji dan skrip migrasi: bentuk hash seperti Django membuatnya."""
    turunan = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), garam.encode("utf-8"), iterasi)
    return f"{ALGORITMA}${iterasi}${garam}${base64.b64encode(turunan).decode('ascii').strip()}"
