"""Kebijakan kata sandi lokal (Admin, verifikator, dan akun non-ASN).

Setara empat validator Django yang dipakai sebelumnya (panjang minimal 10, bukan
yang umum dipakai, bukan angka semua, tidak terlalu mirip dengan data akun),
termasuk perilaku "kemiripan hanya diperiksa bila akunnya sudah ada".

Daftar kata sandi umum di sini sengaja ringkas (hanya yang >= 10 karakter, karena
yang lebih pendek sudah gugur oleh aturan panjang); Django membawa 20 ribu entri.
"""
import re
from collections.abc import Iterable
from difflib import SequenceMatcher

MIN_PANJANG = 10
BATAS_KEMIRIPAN = 0.7

UMUM = frozenset("""
1234567890 12345678910 0123456789 0987654321 1111111111 0000000000 1212121212 1122334455
1q2w3e4r5t 1qaz2wsx3edc 1q2w3e4r5t6y qwertyuiop qwertyuiop123 qwerty1234 qwerty12345 qwerty123456
asdfghjkl1 asdfghjklqwerty zxcvbnm123 zxcvbnm1234 abcdefghij abcd123456 abc1234567 abcdefg123
password123 password1234 password12345 passw0rd123 p@ssw0rd123 p@ssword123 password01 password10
password11 pass123456 passwort123 katasandi123 katasandi1 sandi123456 rahasia123 rahasia1234
admin12345 admin123456 administrator administrator1 administrator123 admin@12345 admin#12345
superadmin1 superadmin123 operator123 operator1234 verifikator verifikator1 verifikator123
welcome123 welcome1234 welcome12345 letmein123 letmein1234 iloveyou12 iloveyou123 iloveyou1234
monkey1234 dragon1234 football123 baseball123 trustno1234 sunshine123 princess123 michael1234
indonesia123 indonesia1234 indonesia12 rotendao123 rotendao1234 rotendao2024 rotendao2025
rotendao2026 sando123456 simonda123 simonda1234 sando12345 pemda12345 pemda123456 pemkab12345
inovasi123 inovasi1234 inovasi12345 bismillah123 bismillah1234 sayangkamu1 sayang12345
123456789a a123456789 1234567890a 123456789q q123456789 qwe1234567 123qweasdzxc
""".split())

_NON_KATA = re.compile(r"\W+")


def periksa_sandi(sandi: str, *, atribut: Iterable[tuple[str, str]] = ()) -> list[str]:
    """Daftar pesan galat (kosong = lolos).

    ``atribut`` berisi pasangan (nama tampilan, nilai) data akun yang sudah ada --
    username, nama, NIP, email. Berikan hanya bila akunnya sudah ada (mis. reset
    sandi); pada pembuatan akun baru tidak ada yang dibandingkan, seperti sebelumnya.
    """
    galat: list[str] = []
    if len(sandi) < MIN_PANJANG:
        galat.append(f"Kata sandi ini terlalu pendek. Minimal {MIN_PANJANG} karakter.")
    if sandi.lower().strip() in UMUM:
        galat.append("Kata sandi ini terlalu umum.")
    if sandi.isdigit():
        galat.append("Kata sandi ini seluruhnya angka.")
    rendah = sandi.lower()
    for nama, nilai in atribut:
        if not nilai:
            continue
        bagian = _NON_KATA.split(nilai) + [nilai]
        if any(SequenceMatcher(a=rendah, b=b.lower()).quick_ratio() >= BATAS_KEMIRIPAN
               for b in bagian):
            galat.append(f"Kata sandi terlalu mirip dengan {nama}.")
    return galat
