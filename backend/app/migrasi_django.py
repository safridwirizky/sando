"""Pindahkan data dari basis data Django (SQLite atau PostgreSQL) ke skema SANDO yang baru.

    uv run python -m app.cli migrasi-django db.sqlite3 --dry-run
    uv run python -m app.cli migrasi-django postgresql://pengguna:sandi@host/db_django

Yang dipindahkan: OPD, pengguna (hash kata sandi PBKDF2 Django dibawa apa adanya -- pemiliknya tetap
bisa masuk dengan kata sandi lama, lalu hash-nya otomatis diganti Argon2), periode, indikator, nilai
SPD dan SID beserta berkas buktinya, inovasi, dan log aktivitas. Indikator ikut penomoran juknis IID/IIPD
(sama dengan migrasi Alembic 0003 dan 0004): SID Pedoman IGA nomor 16-35 menjadi SIPD 1-20, sedangkan 15
indikator SPD pemda tetap bernomor 1-15 dan aktif (nilainya ikut sebagai isian tingkat kabupaten, tanpa
Perangkat Daerah). Indikator Satuan Perangkat Daerah (IIPD, aspek ``spd_pd``) belum ada di Django: muat
sesudahnya dengan ``indikator-muat``. Parameter IID tiap periode (pembagi minimal dan minimal urusan wajib
pelayanan dasar) diturunkan dari tahunnya (``iga.parameter_iid``). Akun operator dengan sandi lokal
(bukan tautan Esa Office) ditandai Admin OPD (``is_admin_opd``). ``id`` semua baris dipertahankan:
kunci berkas bukti memuat id inovasi, dan ``verifikasi_bukti_berkas`` menyimpan id berkas. Kunci berkas
disalin apa adanya (tata letaknya sama dengan ``upload_to`` Django), jadi berkasnya sendiri tidak perlu
dipindah -- cukup arahkan ``MEDIA_ROOT``/``R2_*`` ke penyimpanan yang sama.

Tidak dipindahkan: sesi, grup/izin, log admin Django, dan tiket masuk Esa Office (berumur semenit).

Basis data tujuan harus kosong (sesudah ``alembic upgrade head``, tanpa ``seed``). Seluruh isinya dimuat
dalam satu transaksi: gagal berarti tidak ada yang tersimpan. ``--dry-run`` menjalankan seluruh
pemuatan, sehingga batasan basis data (kunci asing, unik, CHECK, lebar kolom) ikut teruji, lalu
membatalkannya.

Modul ini tidak mengimpor SQLAlchemy/asyncpg saat dimuat: pembacaan sumber, perubahan bentuk, dan
laporan murni dan diuji tanpa keduanya (``tests/test_migrasi_django.py``); hanya ``muat`` yang menyentuh
basis data tujuan.
"""
import asyncio
import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

from . import iga
from . import konstanta as k
from .django_hash import ALGORITMA as ALGORITMA_DJANGO
from .django_hash import MAKS_ITERASI

UKURAN_BATCH = 500
MAKS_CONTOH = 8                       # contoh baris bermasalah per jenis masalah dalam laporan
BIGINT_MAKS = 2**63 - 1


class GalatMigrasi(Exception):
    """Sumber tak bisa dibaca/dipindahkan, atau tujuan tak siap. Pesannya ditampilkan apa adanya."""


class _Salah(Exception):
    """Satu nilai tak bisa diubah ke tipe kolom tujuan; pesannya masuk laporan."""


# ============================================================================ laporan

@dataclass
class Masalah:
    level: str                        # "galat" | "peringatan" | "info"
    pesan: str
    jumlah: int = 0
    contoh: list[str] = field(default_factory=list)


class Laporan:
    """Hitungan per tabel dan daftar masalah yang dikelompokkan menurut jenisnya (bukan per baris),
    supaya basis data besar tidak menghasilkan laporan sepanjang ribuan baris."""

    def __init__(self) -> None:
        self.sumber: dict[str, int] = {}
        self.tujuan: dict[str, int] = {}
        self._masalah: dict[tuple[str, str], Masalah] = {}

    def _catat(self, level: str, pesan: str, contoh: str) -> None:
        m = self._masalah.setdefault((level, pesan), Masalah(level, pesan))
        m.jumlah += 1
        if contoh and len(m.contoh) < MAKS_CONTOH:
            m.contoh.append(contoh)

    def galat(self, pesan: str, contoh: str = "") -> None:
        self._catat("galat", pesan, contoh)

    def peringatan(self, pesan: str, contoh: str = "") -> None:
        self._catat("peringatan", pesan, contoh)

    def info(self, pesan: str, contoh: str = "") -> None:
        self._catat("info", pesan, contoh)

    def masalah(self, level: str) -> list[Masalah]:
        return [m for m in self._masalah.values() if m.level == level]

    @property
    def ada_galat(self) -> bool:
        return any(m.level == "galat" for m in self._masalah.values())


# ============================================================================ spesifikasi

WAJIB: Any = object()                 # tanda: kolom tak punya nilai bawaan, sumbernya harus ada


@dataclass(frozen=True)
class Kolom:
    """Satu kolom tabel TUJUAN dan cara mengisinya dari baris Django."""

    nama: str
    tipe: str                         # int | str | teks | bool | tanggal | waktu | desimal | daftar_int
    lebar: int = 0                    # str: panjang maksimum; desimal: jumlah digit seluruhnya
    skala: int = 0                    # desimal: digit di belakang koma
    boleh_null: bool = False
    bawaan: Any = WAJIB               # dipakai bila kolom sumber tak ada atau NULL
    sumber: str | None = None         # nama kolom Django bila berbeda
    fk: str | None = None             # tabel tujuan yang dirujuk
    fk_ketat: bool = False            # rujukan hilang = galat (bukan dikosongkan)
    antara: tuple[int, int] | None = None
    pilihan: tuple[str, ...] | None = None
    lunak: bool = False               # nilai rusak diganti ``bawaan`` dengan peringatan, bukan galat
    hitung: bool = False              # diisi fungsi ``hitung`` tabelnya, bukan disalin


def _id() -> Kolom:
    return Kolom("id", "int", antara=(1, BIGINT_MAKS))


def _kunci(nama: str, tujuan: str, *, null: bool = False, ketat: bool = False) -> Kolom:
    return Kolom(nama, "int", antara=(1, BIGINT_MAKS), boleh_null=null, fk=tujuan, fk_ketat=ketat)


def _teks(nama: str, lebar: int, bawaan: Any = "", **kw: Any) -> Kolom:
    return Kolom(nama, "str", lebar=lebar, bawaan=bawaan, **kw)


def _panjang(nama: str) -> Kolom:
    return Kolom(nama, "teks", bawaan="")


def _angka(nama: str, bawaan: Any = 0, antara: tuple[int, int] = (0, 32767)) -> Kolom:
    return Kolom(nama, "int", antara=antara, bawaan=bawaan)


def _bool(nama: str, bawaan: bool) -> Kolom:
    return Kolom(nama, "bool", bawaan=bawaan)


def _tanggal(nama: str) -> Kolom:
    return Kolom(nama, "tanggal", boleh_null=True)


def _waktu(nama: str, *, null: bool = False, sumber: str | None = None) -> Kolom:
    return Kolom(nama, "waktu", boleh_null=null, sumber=sumber)


def _desimal(nama: str, presisi: int, skala: int, *, null: bool = False) -> Kolom:
    return Kolom(nama, "desimal", lebar=presisi, skala=skala, boleh_null=null)


def _kode(pasangan: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    return tuple(kode for kode, _ in pasangan)


@dataclass
class _Konteks:
    lap: Laporan
    potong: bool
    ids: dict[str, set[int]] = field(default_factory=dict)


@dataclass(frozen=True)
class Tabel:
    tujuan: str                       # nama tabel baru
    sumber: str                       # nama tabel Django
    kolom: tuple[Kolom, ...]
    unik: tuple[tuple[str, ...], ...] = ()
    hitung: Callable[[Mapping[str, Any], dict[str, Any], str, _Konteks], bool] | None = None
    sesudah: Callable[[list[dict[str, Any]], Laporan], None] | None = None


# ----------------------------------------------------------------------- kata sandi

LEBAR_HASH = 255                      # lebar kolom pengguna.password_hash

# Nama algoritma pada hasher bawaan Django. Hanya nama dari daftar ini yang boleh muncul di laporan:
# basis data yang salah isi bisa menyimpan kata sandi mentah ("rahasia$1"), dan potongan sebelum "$"
# tidak boleh ikut tercetak.
ALGORITMA_DJANGO_DIKENAL = frozenset({
    "pbkdf2_sha256", "pbkdf2_sha1", "argon2", "bcrypt_sha256", "bcrypt", "scrypt", "md5", "sha1",
    "unsalted_md5", "unsalted_sha1", "crypt",
})


def klasifikasi_hash(password: Any) -> tuple[str | None, str]:
    """Hash kata sandi Django -> (hash untuk kolom ``password_hash`` atau None, kategori).

    Kategori: ``pbkdf2`` (dibawa apa adanya), ``kosong`` (kosong atau ``!...`` = tidak dapat dipakai),
    ``rusak`` (PBKDF2 yang bentuknya salah), ``asing:<algoritma>`` (algoritma lain, mis. bcrypt;
    ``asing:tak dikenal`` bila namanya tidak ada di ``ALGORITMA_DJANGO_DIKENAL``).
    Hash tidak pernah ikut ke pesan: hanya nama algoritmanya."""
    if not isinstance(password, str) or not password.strip() or password.startswith("!"):
        return None, "kosong"
    if password.startswith(f"{ALGORITMA_DJANGO}$"):
        bagian = password.split("$", 3)
        try:
            iterasi = int(bagian[1])
        except (IndexError, ValueError):
            return None, "rusak"
        if len(bagian) == 4 and bagian[2] and bagian[3] and 0 < iterasi <= MAKS_ITERASI \
                and len(password) <= LEBAR_HASH:
            return password, "pbkdf2"
        return None, "rusak"
    nama = password.split("$", 1)[0].lower() if "$" in password else ""
    return None, f"asing:{nama if nama in ALGORITMA_DJANGO_DIKENAL else 'tak dikenal'}"


def _hitung_pengguna(m: Mapping[str, Any], b: dict[str, Any], contoh: str, ctx: _Konteks) -> bool:
    """Isi ``nama`` dan ``password_hash``; False bila baris tak bisa dipindahkan (sudah tercatat)."""
    depan, belakang = (str(m.get(x) or "").strip() for x in ("first_name", "last_name"))
    nama = _pas(f"{depan} {belakang}".strip(), 200, "pengguna", "nama", contoh, ctx)
    if nama is None:
        return False
    b["nama"] = nama
    # Akun operator berkata sandi lokal = akun resmi OPD -> Admin OPD; akun tertaut Esa Office diatur admin.
    b["is_admin_opd"] = b["peran"] == k.OPERATOR and not b["external_subject"]
    hash_baru, kategori = klasifikasi_hash(m.get("password"))
    b["password_hash"] = hash_baru
    if kategori == "pbkdf2":
        ctx.lap.info("pengguna: akun dengan hash PBKDF2 Django -- dibawa apa adanya; kata sandi lama tetap "
                     "berlaku dan otomatis diganti Argon2 saat pemiliknya masuk")
    elif kategori == "kosong":
        ctx.lap.info("pengguna: akun tanpa kata sandi lokal (kosong atau tidak dapat dipakai) -- hanya bisa "
                     "masuk lewat Esa Office")
    elif kategori == "rusak":
        ctx.lap.peringatan("pengguna: hash PBKDF2 rusak -- dipindahkan tanpa kata sandi lokal; atur ulang "
                           "dengan `pengguna-sandi`", contoh)
    else:
        ctx.lap.peringatan(f"pengguna: hash kata sandi memakai algoritma tak didukung ({kategori[6:]}) -- "
                           "dipindahkan tanpa kata sandi lokal; atur ulang dengan `pengguna-sandi`", contoh)
    return True


def _hitung_periode(m: Mapping[str, Any], b: dict[str, Any], contoh: str, ctx: _Konteks) -> bool:
    """Parameter IID periode menurut tahunnya (``iga.parameter_iid``). Kolom ``pembagi_minimal`` dan
    ``min_urusan_yandas`` Django hanya informatif (bawaan 14 dan 6) dan tak pernah dipakai menghitung."""
    b["pembagi_minimal"], b["min_urusan_yandas"] = iga.parameter_iid(b["tahun"])
    return True


def _hitung_indikator(m: Mapping[str, Any], b: dict[str, Any], contoh: str, ctx: _Konteks) -> bool:
    """Penomoran juknis IID/IIPD: SID Pedoman IGA nomor 16-35 menjadi SIPD 1-20. Indikator SPD pemda tetap."""
    if b["aspek"] != k.SID:
        return True
    if 16 <= b["nomor"] <= 35:
        b["nomor"] -= iga.SELISIH_NOMOR_SID
    else:
        ctx.lap.peringatan("indikator: nomor SID di luar 16-35 (penomoran Pedoman IGA) -- nomornya dibiarkan",
                           contoh)
    return True


# ----------------------------------------------------------------------- pemeriksaan sesudah

def _cari_kembar(baris: list[dict[str, Any]], kolom: tuple[str, ...], tabel: str, lap: Laporan,
                 *, kecuali: Callable[[dict[str, Any]], bool] | None = None) -> None:
    lihat: dict[tuple[Any, ...], int] = {}
    for b in baris:
        kunci = tuple(b.get(c) for c in kolom)
        if None in kunci or (kecuali and kecuali(b)):
            continue
        if kunci in lihat:
            lap.galat(f"{tabel}: ({', '.join(kolom)}) kembar -- basis data baru menolaknya", f"{tabel}#{lihat[kunci]}"
                      f" dan {tabel}#{b['id']}")
        else:
            lihat[kunci] = b["id"]


def _sesudah_opd(baris: list[dict[str, Any]], lap: Laporan) -> None:
    for b in baris:
        if not b["kode"].strip():
            lap.galat("opd: kode kosong", f"opd#{b['id']}")
    _cari_kembar(baris, ("kode",), "opd", lap)
    _cari_kembar(baris, ("esa_id",), "opd", lap, kecuali=lambda b: not b["esa_id"])


def _sesudah_pengguna(baris: list[dict[str, Any]], lap: Laporan) -> None:
    for b in baris:
        if not b["username"].strip():
            lap.galat("pengguna: username kosong", f"pengguna#{b['id']}")
        if b["peran"] == k.OPERATOR and b["opd_id"] is None:
            lap.peringatan("pengguna: operator OPD tanpa OPD -- tidak bisa memakai aplikasi sebelum diberi OPD "
                           "(`pengguna-ubah --opd`)", f"pengguna#{b['id']}")
    _cari_kembar(baris, ("username",), "pengguna", lap)
    _cari_kembar(baris, ("identity_provider", "external_subject"), "pengguna", lap,
                 kecuali=lambda b: not b["external_subject"])
    if baris and not any(b["peran"] == k.ADMIN and b["is_active"] for b in baris):
        lap.peringatan("pengguna: tidak ada administrator aktif -- buat dengan `pengguna-buat --peran admin`")


def _sesudah_periode(baris: list[dict[str, Any]], lap: Laporan) -> None:
    _cari_kembar(baris, ("tahun",), "periode", lap)
    aktif = [b["id"] for b in baris if b["aktif"]]
    if len(aktif) > 1:
        lap.galat("periode: lebih dari satu periode aktif -- basis data baru hanya mengizinkan satu",
                  ", ".join(f"periode#{i}" for i in aktif))


def _sesudah_indikator(baris: list[dict[str, Any]], lap: Laporan) -> None:
    if baris and not any(b["aspek"] == k.SPD_PD for b in baris):
        lap.info("indikator: indikator Satuan Perangkat Daerah (IIPD, aspek spd_pd, 6 indikator tiap periode) "
                 "belum ada di Django -- muat sesudah migrasi dengan `indikator-muat` (satu kali per periode)")


# ----------------------------------------------------------------------- tabel

_PILIHAN_PERAN = _kode(k.PERAN)
_PILIHAN_ASPEK = _kode(k.ASPEK)
_PILIHAN_STATUS = _kode(k.STATUS)
_PILIHAN_VERIFIKASI = _kode(k.VERIFIKASI)

SPESIFIKASI: tuple[Tabel, ...] = (
    Tabel("opd", "inovasi_opd", (
        _id(), _teks("kode", 20, WAJIB), _teks("nama", 150, WAJIB), _teks("singkatan", 40),
        _teks("esa_id", 100), _bool("aktif", True),
    ), sesudah=_sesudah_opd),

    Tabel("pengguna", "inovasi_user", (
        _id(), _teks("username", 150, WAJIB),
        Kolom("password_hash", "str", lebar=255, boleh_null=True, hitung=True),
        Kolom("nama", "str", lebar=200, hitung=True),
        Kolom("is_admin_opd", "bool", hitung=True),
        _teks("email", 254), _teks("peran", 20, k.OPERATOR, pilihan=_PILIHAN_PERAN),
        _kunci("opd_id", "opd", null=True, ketat=True), _teks("nip", 25), _teks("telepon", 25),
        _teks("identity_provider", 40), _teks("external_subject", 255),
        _bool("is_active", True), _bool("is_staff", False), _bool("is_superuser", False),
        _waktu("terakhir_masuk", null=True, sumber="last_login"), _waktu("dibuat_pada", sumber="date_joined"),
    ), hitung=_hitung_pengguna, sesudah=_sesudah_pengguna),

    Tabel("periode", "inovasi_periode", (
        _id(), Kolom("tahun", "int", antara=(1, 2**31 - 1)), _tanggal("window_buka"), _tanggal("window_tutup"),
        Kolom("pembagi_minimal", "int", antara=(1, 32767), hitung=True),
        Kolom("min_urusan_yandas", "int", antara=(1, 32767), hitung=True),
        _bool("aktif", False), _panjang("catatan"),
    ), hitung=_hitung_periode, sesudah=_sesudah_periode),

    Tabel("indikator", "inovasi_indikator", (
        _id(), _kunci("periode_id", "periode"), _teks("aspek", 8, WAJIB, pilihan=_PILIHAN_ASPEK),
        Kolom("nomor", "int", antara=(1, 32767)), _teks("sub", 2), _teks("variabel", 60, WAJIB),
        _teks("nama", 200, WAJIB), _desimal("bobot", 4, 2), _bool("wajib", False),
        _teks("parameter_0", 250), _teks("parameter_1", 250, WAJIB), _teks("parameter_2", 250, WAJIB),
        _teks("parameter_3", 250, WAJIB), _teks("parameter_4", 250),
        _panjang("panduan"), _bool("aktif", True),
    ), hitung=_hitung_indikator, sesudah=_sesudah_indikator, unik=(("periode_id", "aspek", "nomor", "sub"),)),

    # Nilai SPD pemda (Pedoman IGA): satu isian tingkat daerah, jadi tanpa Perangkat Daerah (``opd_id`` kosong).
    # Kolom ``opd_id`` dan kolom verifikasi tidak ada di Django, sehingga terisi NULL/nilai bawaannya
    # ("menunggu"): SPD pemda tak melalui keputusan verifikasi. Unik (periode, indikator): NULL pada ``opd_id``
    # membuat kunci (periode, OPD, indikator) tak mengikatnya, tetapi indeks unik parsial
    # ``uq_nilai_spd_kabupaten`` di tabel baru menjaganya, dan Django sendiri sudah menjamin keunikannya.
    Tabel("nilai_spd", "inovasi_nilaispd", (
        _id(), _kunci("periode_id", "periode"), _kunci("opd_id", "opd", null=True),
        _kunci("indikator_id", "indikator"),
        _angka("pilihan", 0, (0, 3)), _panjang("keterangan"), _teks("tautan", 500),
        _teks("verifikasi", 15, k.MENUNGGU, pilihan=_PILIHAN_VERIFIKASI), _panjang("catatan_verifikator"),
        _kunci("diverifikasi_oleh_id", "pengguna", null=True),
        Kolom("verifikasi_bukti_berkas", "daftar_int", bawaan=[], lunak=True),
        _teks("verifikasi_bukti_tautan", 500), _angka("verifikasi_bukti_pilihan"),
        _kunci("diperbarui_oleh_id", "pengguna", null=True), _waktu("diperbarui_pada"),
    ), unik=(("periode_id", "indikator_id"),)),

    Tabel("berkas_spd", "inovasi_berkasspd", (
        _id(), _kunci("nilai_id", "nilai_spd"), _teks("berkas", 500, WAJIB), _teks("nama_asli", 255),
        _kunci("diunggah_oleh_id", "pengguna", null=True), _waktu("diunggah_pada"),
    )),

    Tabel("inovasi", "inovasi_inovasi", (
        _id(), _kunci("periode_id", "periode"), _kunci("opd_id", "opd"), _teks("nama", 250, WAJIB),
        _teks("tahapan", 25, k.INISIATIF), _teks("inisiator", 25, "perangkat_daerah"), _teks("nama_inisiator", 200),
        _teks("klasifikasi", 25, "perangkat_daerah"), _teks("jenis", 25, "non_digital"),
        _teks("bentuk", 25, "pelayanan_publik"), _teks("urusan", 255),
        _desimal("lintang", 9, 6, null=True), _desimal("bujur", 9, 6, null=True),
        _teks("asta_cita", 2), _teks("pkpn_klaster", 20), _teks("pkpn_program", 200),
        _tanggal("mulai_uji_coba"), _tanggal("mulai_penerapan"), _tanggal("pengembangan_terbaru"),
        _panjang("rancang_bangun"), _panjang("tujuan"), _panjang("manfaat"), _panjang("hasil"),
        _desimal("anggaran", 15, 2, null=True), _teks("sumber_anggaran", 100), _teks("pic_nama", 120),
        _teks("pic_kontak", 60), _panjang("catatan_internal"),
        _teks("status", 20, k.DRAFT, pilihan=_PILIHAN_STATUS), _panjang("catatan_verifikasi"),
        _kunci("diverifikasi_oleh_id", "pengguna", null=True), _waktu("diverifikasi_pada", null=True),
        _waktu("diajukan_pada", null=True), _kunci("dibuat_oleh_id", "pengguna", null=True),
        _waktu("dibuat_pada"), _waktu("diperbarui_pada"),
    )),

    Tabel("nilai_sid", "inovasi_nilaisid", (
        _id(), _kunci("inovasi_id", "inovasi"), _kunci("indikator_id", "indikator"),
        _angka("pilihan", 0, (0, 3)), _teks("basis_ukur", 2), _panjang("catatan"), _teks("tautan", 500),
        _teks("nomor_dokumen", 150), _tanggal("tanggal_dokumen"),
        _teks("verifikasi", 15, k.MENUNGGU, pilihan=_PILIHAN_VERIFIKASI), _panjang("catatan_verifikator"),
        _kunci("diverifikasi_oleh_id", "pengguna", null=True),
        Kolom("verifikasi_bukti_berkas", "daftar_int", bawaan=[], lunak=True),
        _teks("verifikasi_bukti_tautan", 500), _angka("verifikasi_bukti_pilihan"),
        _kunci("diperbarui_oleh_id", "pengguna", null=True), _waktu("diperbarui_pada"),
    ), unik=(("inovasi_id", "indikator_id"),)),

    Tabel("berkas_sid", "inovasi_berkassid", (
        _id(), _kunci("nilai_id", "nilai_sid"), _teks("berkas", 500, WAJIB), _teks("nama_asli", 255),
        _kunci("diunggah_oleh_id", "pengguna", null=True), _waktu("diunggah_pada"),
    )),

    Tabel("log_aktivitas", "inovasi_logaktivitas", (
        _id(), _kunci("pengguna_id", "pengguna", null=True), _teks("aksi", 60, WAJIB), _teks("objek", 120),
        _panjang("ringkasan"), _waktu("waktu"),
    )),
)

URUTAN: tuple[str, ...] = tuple(t.tujuan for t in SPESIFIKASI)
TABEL_SUMBER: tuple[str, ...] = tuple(t.sumber for t in SPESIFIKASI)


# ============================================================================ konversi nilai

def _ke_int(nilai: Any) -> int:
    if isinstance(nilai, bool):
        return int(nilai)
    if isinstance(nilai, int):
        return nilai
    if isinstance(nilai, (float, Decimal)):
        if not math.isfinite(nilai) or nilai != int(nilai):
            raise _Salah("bukan bilangan bulat")
        return int(nilai)
    if isinstance(nilai, str):
        try:
            return int(nilai.strip())
        except ValueError:
            raise _Salah("bukan bilangan bulat") from None
    raise _Salah(f"bukan bilangan bulat ({type(nilai).__name__})")


def _ke_bool(nilai: Any) -> bool:
    if isinstance(nilai, bool):
        return nilai
    if isinstance(nilai, int) and nilai in (0, 1):
        return bool(nilai)
    if isinstance(nilai, str):
        n = nilai.strip().lower()
        if n in {"1", "t", "true", "y", "yes"}:
            return True
        if n in {"0", "f", "false", "n", "no"}:
            return False
    raise _Salah("bukan boolean")


def _ke_waktu(nilai: Any) -> datetime:
    """Django (USE_TZ=True) menyimpan UTC; SQLite tanpa keterangan zona, jadi yang naif dianggap UTC."""
    if isinstance(nilai, datetime):
        waktu = nilai
    elif isinstance(nilai, str):
        try:
            waktu = datetime.fromisoformat(nilai.strip())
        except ValueError:
            raise _Salah("bukan tanggal-waktu") from None
    else:
        raise _Salah(f"bukan tanggal-waktu ({type(nilai).__name__})")
    return waktu if waktu.tzinfo else waktu.replace(tzinfo=timezone.utc)


def _ke_tanggal(nilai: Any) -> date:
    if isinstance(nilai, datetime):
        return nilai.date()
    if isinstance(nilai, date):
        return nilai
    if isinstance(nilai, str):
        try:
            return date.fromisoformat(nilai.strip()[:10])
        except ValueError:
            raise _Salah("bukan tanggal") from None
    raise _Salah(f"bukan tanggal ({type(nilai).__name__})")


def _ke_desimal(nilai: Any, presisi: int, skala: int) -> Decimal:
    if isinstance(nilai, bool):
        raise _Salah("bukan angka")
    try:
        d = nilai if isinstance(nilai, Decimal) else Decimal(str(nilai).strip())
    except InvalidOperation:
        raise _Salah("bukan angka") from None
    if not d.is_finite():
        raise _Salah("bukan angka terhingga")
    with localcontext() as konteks:
        konteks.prec = 80
        d = d.quantize(Decimal(1).scaleb(-skala), rounding=ROUND_HALF_UP)
    if abs(d) >= Decimal(10) ** (presisi - skala):
        raise _Salah(f"di luar rentang kolom (maksimum {presisi - skala} digit di depan koma)")
    return d


def _ke_teks(nilai: Any) -> str:
    if isinstance(nilai, (bytes, bytearray, memoryview)):      # BLOB di kolom teks (SQLite tak memaksakan tipe)
        return bytes(nilai).decode("utf-8", "replace")
    return nilai if isinstance(nilai, str) else str(nilai)


def _ke_daftar_int(nilai: Any) -> list[int]:
    if isinstance(nilai, (bytes, bytearray)):
        nilai = bytes(nilai).decode("utf-8", "replace")
    if isinstance(nilai, str):
        if not nilai.strip():
            return []
        try:
            nilai = json.loads(nilai)
        except ValueError:
            raise _Salah("JSON rusak") from None
    if not isinstance(nilai, list):
        raise _Salah("bukan daftar")
    if any(isinstance(x, bool) or not isinstance(x, int) for x in nilai):
        raise _Salah("isi daftar bukan bilangan bulat")
    return list(nilai)


def _pas(teks: str, lebar: int, tabel: str, kolom: str, contoh: str, ctx: _Konteks) -> str | None:
    """Pastikan ``teks`` muat di kolom: karakter NUL dibuang (PostgreSQL menolaknya); yang terlalu panjang
    dipotong bila ``--potong``, bila tidak itu galat. None bila galat."""
    if "\x00" in teks:
        teks = teks.replace("\x00", "")
        ctx.lap.info(f"{tabel}.{kolom}: karakter NUL dibuang (PostgreSQL tidak menerimanya)", contoh)
    if len(teks) > lebar:
        if not ctx.potong:
            ctx.lap.galat(f"{tabel}.{kolom}: teks lebih panjang dari {lebar} karakter (pakai --potong untuk "
                          "memotongnya)", contoh)
            return None
        ctx.lap.peringatan(f"{tabel}.{kolom}: teks dipotong menjadi {lebar} karakter", contoh)
        teks = teks[:lebar]
    return teks


def _ubah_nilai(kol: Kolom, mentah: Any) -> Any:
    if kol.tipe == "int":
        nilai: Any = _ke_int(mentah)
        if kol.antara and not kol.antara[0] <= nilai <= kol.antara[1]:
            raise _Salah(f"di luar rentang {kol.antara[0]}..{kol.antara[1]}")
        return nilai
    if kol.tipe in ("str", "teks"):
        return _ke_teks(mentah)
    if kol.tipe == "bool":
        return _ke_bool(mentah)
    if kol.tipe == "tanggal":
        return _ke_tanggal(mentah)
    if kol.tipe == "waktu":
        return _ke_waktu(mentah)
    if kol.tipe == "desimal":
        return _ke_desimal(mentah, kol.lebar, kol.skala)
    if kol.tipe == "daftar_int":
        return _ke_daftar_int(mentah)
    raise AssertionError(f"tipe kolom tak dikenal: {kol.tipe}")


def _kosong(kol: Kolom, mentah: Any) -> bool:
    if mentah is None:
        return True
    return kol.tipe in ("int", "tanggal", "waktu", "desimal") and isinstance(mentah, str) and not mentah.strip()


def _isi_kolom(spek: Tabel, kol: Kolom, m: Mapping[str, Any], contoh: str, ctx: _Konteks) -> tuple[bool, Any]:
    """-> (berhasil, nilai). Kegagalan sudah dicatat di laporan."""
    mentah = m.get(kol.sumber or kol.nama)
    if _kosong(kol, mentah):
        if kol.boleh_null:
            return True, None
        if kol.bawaan is WAJIB:
            ctx.lap.galat(f"{spek.tujuan}.{kol.nama}: kosong padahal wajib diisi", contoh)
            return False, None
        return True, copy(kol.bawaan)
    try:
        nilai = _ubah_nilai(kol, mentah)
    except _Salah as e:
        if kol.lunak and kol.bawaan is not WAJIB:
            ctx.lap.peringatan(f"{spek.tujuan}.{kol.nama}: {e}; diganti nilai bawaan", contoh)
            return True, copy(kol.bawaan)
        ctx.lap.galat(f"{spek.tujuan}.{kol.nama}: {e}", contoh)
        return False, None

    if kol.tipe == "str":
        nilai = _pas(nilai, kol.lebar, spek.tujuan, kol.nama, contoh, ctx)
        if nilai is None:
            return False, None
    elif kol.tipe == "teks" and "\x00" in nilai:
        nilai = _pas(nilai, 10**9, spek.tujuan, kol.nama, contoh, ctx)
    if kol.pilihan is not None and nilai not in kol.pilihan:
        ctx.lap.galat(f"{spek.tujuan}.{kol.nama}: nilai tak dikenal (sah: {', '.join(kol.pilihan)})", contoh)
        return False, None
    if kol.fk is not None and nilai not in ctx.ids.get(kol.fk, set()):
        if kol.boleh_null and not kol.fk_ketat:
            ctx.lap.peringatan(f"{spek.tujuan}.{kol.nama}: merujuk {kol.fk} yang tak ada; dikosongkan", contoh)
            return True, None
        ctx.lap.galat(f"{spek.tujuan}.{kol.nama}: merujuk {kol.fk} yang tak ada", contoh)
        return False, None
    return True, nilai


def _ubah_baris(spek: Tabel, m: Mapping[str, Any], ctx: _Konteks) -> dict[str, Any] | None:
    contoh = f"{spek.tujuan}#{m.get('id')}"
    b: dict[str, Any] = {}
    ok = True
    for kol in spek.kolom:
        if kol.hitung:
            continue
        berhasil, nilai = _isi_kolom(spek, kol, m, contoh, ctx)
        if berhasil:
            b[kol.nama] = nilai
        else:
            ok = False
    if ok and spek.hitung is not None:       # kolom turunan: hanya untuk baris yang lain-lainnya sudah beres
        ok = spek.hitung(m, b, contoh, ctx)
    return b if ok else None


# ============================================================================ perubahan bentuk

@dataclass
class Hasil:
    laporan: Laporan
    tabel: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def _id_sumber(baris: Sequence[Mapping[str, Any]]) -> set[int]:
    ids: set[int] = set()
    for m in baris:
        try:
            ids.add(_ke_int(m.get("id")))
        except _Salah:
            pass
    return ids


def ubah(mentah: Mapping[str, Sequence[Mapping[str, Any]]], *, potong: bool = False) -> Hasil:
    """Baris Django (per tabel Django) -> baris tabel baru (per tabel baru) beserta laporannya.

    Murni: tidak menyentuh basis data. ``potong`` memotong teks yang lebih panjang dari kolom barunya
    (bila tidak, itu galat). Hasilnya hanya boleh dimuat bila ``laporan.ada_galat`` False."""
    lap = Laporan()
    ctx = _Konteks(lap, potong)
    hasil = Hasil(lap)

    for tabel in ("inovasi_nilaispd", "inovasi_nilaisid"):
        baris = mentah.get(tabel) or ()
        if baris and "berkas" in baris[0]:
            lap.galat(f"{tabel} masih berformat lama (kolom `berkas` langsung pada nilai): jalankan "
                      "`python manage.py migrate` pada proyek Django sampai selesai, lalu ulangi")

    for spek in SPESIFIKASI:
        sumber = mentah.get(spek.sumber) or ()
        lap.sumber[spek.tujuan] = len(sumber)
        baris_baru = [b for m in sumber if (b := _ubah_baris(spek, m, ctx)) is not None]
        for kolom in spek.unik:
            _cari_kembar(baris_baru, kolom, spek.tujuan, lap)
        if spek.sesudah is not None:
            spek.sesudah(baris_baru, lap)
        ctx.ids[spek.tujuan] = _id_sumber(sumber)
        hasil.tabel[spek.tujuan] = baris_baru
        lap.tujuan[spek.tujuan] = len(baris_baru)
    return hasil


# ============================================================================ pembacaan sumber

_POLA_DSN = re.compile(r"^postgres(?:ql)?(?:\+\w+)?://", re.IGNORECASE)


def _jalur_sqlite(sumber: str) -> Path:
    jalur = sumber[len("sqlite:///"):] if sumber.lower().startswith("sqlite:///") else sumber
    jalur_resmi = Path(jalur).expanduser()
    if not jalur_resmi.is_file():
        raise GalatMigrasi(f"Berkas SQLite tidak ditemukan: {jalur_resmi}")
    return jalur_resmi.resolve()


def _baca_sqlite(sumber: str) -> dict[str, list[dict[str, Any]]]:
    jalur = _jalur_sqlite(sumber)
    try:
        con = sqlite3.connect(f"{jalur.as_uri()}?mode=ro", uri=True)       # hanya-baca: sumber tak pernah berubah
    except sqlite3.Error as e:
        raise GalatMigrasi(f"Berkas SQLite tidak dapat dibuka: {e}") from e
    try:
        con.row_factory = sqlite3.Row
        con.text_factory = lambda b: b.decode("utf-8", "replace")
        try:
            ada = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        except sqlite3.DatabaseError as e:
            raise GalatMigrasi(f"Berkas ini bukan basis data SQLite yang valid: {e}") from e
        _pastikan_tabel_ada(ada)
        try:
            return {tabel: [dict(r) for r in con.execute(f'SELECT * FROM "{tabel}" ORDER BY id')]
                    for tabel in TABEL_SUMBER}
        except sqlite3.Error as e:
            raise GalatMigrasi(f"Berkas SQLite tidak dapat dibaca sampai habis: {e}") from e
    finally:
        con.close()


async def _baca_postgres(dsn: str) -> dict[str, list[dict[str, Any]]]:
    import asyncpg

    dsn = re.sub(r"^postgres(?:ql)?\+\w+://", "postgresql://", dsn, flags=re.IGNORECASE)
    try:
        con = await asyncpg.connect(dsn)
    except (OSError, asyncpg.PostgresError) as e:           # pesannya tidak memuat kata sandi; DSN tak pernah dicetak
        raise GalatMigrasi(f"Tidak dapat terhubung ke basis data Django: {e}") from e
    except ValueError as e:
        raise GalatMigrasi(f"DSN PostgreSQL basis data Django tidak valid: {e}") from e
    try:
        ada = {r["table_name"] for r in await con.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
        _pastikan_tabel_ada(ada)
        return {tabel: [dict(r) for r in await con.fetch(f'SELECT * FROM "{tabel}" ORDER BY id')]
                for tabel in TABEL_SUMBER}
    except asyncpg.PostgresError as e:
        raise GalatMigrasi(f"Basis data Django tidak dapat dibaca: {e}") from e
    finally:
        await con.close()


def _pastikan_tabel_ada(ada: set[str]) -> None:
    hilang = [t for t in TABEL_SUMBER if t not in ada]
    if hilang:
        raise GalatMigrasi("Basis data ini tidak berisi tabel SANDO versi Django: " + ", ".join(hilang)
                           + ". Pastikan sumbernya benar dan `python manage.py migrate` sudah dijalankan padanya.")


async def baca_sumber(sumber: str) -> dict[str, list[dict[str, Any]]]:
    """Baca seluruh tabel Django yang dipindahkan. ``sumber``: jalur berkas SQLite (atau ``sqlite:///jalur``)
    atau DSN PostgreSQL. Baris berupa dict hanya berisi kolom yang ada: sumber dari migrasi Django yang
    lebih lama boleh kekurangan kolom, ``ubah`` mengisinya dengan nilai bawaan."""
    if _POLA_DSN.match(sumber):
        return await _baca_postgres(sumber)
    return await asyncio.to_thread(_baca_sqlite, sumber)


# ============================================================================ laporan teks

def cetak_laporan(lap: Laporan, cetak: Callable[[str], None]) -> None:
    cetak(f"{'TABEL':<15}{'SUMBER':>8}{'DIPINDAH':>10}")
    for tabel in URUTAN:
        cetak(f"{tabel:<15}{lap.sumber.get(tabel, 0):>8}{lap.tujuan.get(tabel, 0):>10}")
    for level, judul in (("galat", "GALAT -- migrasi tidak dijalankan"), ("peringatan", "PERINGATAN"),
                         ("info", "CATATAN")):
        daftar = lap.masalah(level)
        if not daftar:
            continue
        cetak(f"\n{judul}:")
        for m in daftar:
            sisa = f" (contoh: {', '.join(m.contoh)})" if m.contoh else ""
            cetak(f"  - {m.pesan} [{m.jumlah}]{sisa}")


# ============================================================================ pemuatan

async def muat(db: Any, hasil: Hasil, *, dry_run: bool, cetak: Callable[[str], None]) -> None:
    """Masukkan ``hasil`` ke basis data tujuan dalam satu transaksi (caller membuka sesi).

    Tujuan harus kosong. Sesudah semua baris masuk, jumlahnya diperiksa dan urutan ``id`` dilanjutkan
    dari id terbesar (identity BY DEFAULT tidak maju sendiri saat id diisi eksplisit), baru commit.
    ``dry_run``: semuanya dijalankan kecuali menaikkan urutan id, lalu dibatalkan."""
    from sqlalchemy import func, insert, select, text

    from .models import Base

    tabel = Base.metadata.tables
    belum_kosong = []
    for nama in URUTAN:
        n = (await db.execute(select(func.count()).select_from(tabel[nama]))).scalar_one()
        if n:
            belum_kosong.append(f"{nama} ({n} baris)")
    if belum_kosong:
        raise GalatMigrasi(
            "Basis data tujuan harus kosong, tetapi sudah berisi: " + ", ".join(belum_kosong) + ". Pakai basis "
            "data baru yang hanya dijalankan `uv run alembic upgrade head` (tanpa `seed`), lalu ulangi.")

    try:
        for nama in URUTAN:
            baris = hasil.tabel[nama]
            for awal in range(0, len(baris), UKURAN_BATCH):          # daftar kosong akan menjadi DEFAULT VALUES
                await db.execute(insert(tabel[nama]), baris[awal:awal + UKURAN_BATCH])
            cetak(f"  {nama}: {len(baris)} baris dimasukkan")
        for nama in URUTAN:
            n = (await db.execute(select(func.count()).select_from(tabel[nama]))).scalar_one()
            if n != len(hasil.tabel[nama]):
                raise GalatMigrasi(f"Jumlah baris {nama} sesudah dimuat ({n}) tidak sama dengan yang dikirim "
                                   f"({len(hasil.tabel[nama])}); dibatalkan.")
        if dry_run:
            await db.rollback()
            return
        for nama in URUTAN:                                          # nama berasal dari URUTAN, bukan masukan
            await db.execute(text(
                f"SELECT setval(pg_get_serial_sequence('{nama}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {nama}), 0) + 1, false)"))
        await db.commit()
    except GalatMigrasi:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        asli = getattr(e, "orig", None)
        if asli is None:
            raise
        raise GalatMigrasi(f"Basis data tujuan menolak data: {asli}") from e


def ringkas_jumlah(hasil: Hasil) -> Counter[str]:
    """Jumlah baris per tabel baru (untuk pesan akhir)."""
    return Counter({nama: len(baris) for nama, baris in hasil.tabel.items()})
