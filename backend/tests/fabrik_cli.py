"""Pembantu uji perintah CLI: menjalankan satu perintah, membaca keluarannya, dan memeriksa basis data.

Dipakai ``test_cli_db``, ``test_impor_db``, ``test_migrasi_django_db`` dan ``test_migrasi``; fixture ``jalan``
ada di ``tests/conftest_api.py``. Impor berat (SQLAlchemy, model) ada di dalam fungsi, supaya modul ini aman
diimpor tanpa pustaka itu.
"""
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import pytest

from app import cli
from tests.fabrik import ambil, hitung


@dataclass
class Hasil:
    kode: int           # kode keluar proses: 0 berhasil, 1 galat perintah
    keluar: str         # stdout
    galat: str          # stderr, ditambah pesan ``GalatPerintah`` bila perintah gagal


Jalan = Callable[..., Awaitable[Hasil]]


def pabrik_jalan(session_factory: Any, cfg: Any, capsys: pytest.CaptureFixture[str]) -> Jalan:
    """``jalan = pabrik_jalan(...)``; ``await jalan("pengguna-daftar", "--peran", "operator")`` menjalankan satu
    perintah CLI lewat ``cli.jalankan`` -- jalur yang sama dengan ``python -m app.cli`` selain engine-nya."""

    async def jalan(*argv: str) -> Hasil:
        args = cli.bangun_parser().parse_args(list(argv))
        pesan = ""
        try:
            kode = await cli.jalankan(args, cfg, session_factory=session_factory)
        except cli.GalatPerintah as e:               # ``main`` mencetaknya sebagai "Galat: ..." dan keluar 1
            kode, pesan = 1, f"Galat: {e}\n"
        tangkap = capsys.readouterr()
        return Hasil(kode, tangkap.out, tangkap.err + pesan)

    return jalan


def cari(pola: str, teks: str) -> str:
    cocok = re.search(pola, teks)
    assert cocok, (pola, teks)
    return cocok.group(1)


def tabel_dari(teks: str) -> list[dict[str, str]]:
    """Baris tabel keluaran CLI (``cli.tabel``) sebagai kamus judul -> isi. Kolom dipotong menurut garis
    pemisah di bawah judul, jadi sel yang memuat spasi tidak terbelah."""
    baris = teks.splitlines()
    garis = next(i for i, b in enumerate(baris) if b and set(b) <= {"-", " "})
    lebar = [len(s) for s in baris[garis].split("  ")]
    awal = [sum(lebar[:i]) + 2 * i for i in range(len(lebar))]
    judul = [baris[garis - 1][a:a + w].strip() for a, w in zip(awal, lebar)]
    hasil: list[dict[str, str]] = []
    for b in baris[garis + 1:]:
        if not b.strip():
            break
        sel = [b[a:a + w].strip() for a, w in zip(awal[:-1], lebar[:-1])] + [b[awal[-1]:].strip()]
        hasil.append(dict(zip(judul, sel)))
    return hasil


def menurut(baris: list[dict[str, str]], kolom: str) -> dict[str, dict[str, str]]:
    return {b[kolom]: b for b in baris}


async def akun(db: Any, username: str) -> Any:
    from app.models import Pengguna

    return await ambil(db, Pengguna, Pengguna.username == username)


async def opd_dari(db: Any, kode: str) -> Any:
    from app.models import OPD

    return await ambil(db, OPD, OPD.kode == kode)


async def indikator(db: Any, tahun: int, nomor: int, sub: str = "", *, aspek: str = "sid") -> Any:
    """Indikator ``aspek`` ("sid" = SIPD, bawaan, atau "spd") bernomor ``nomor`` pada periode ``tahun``:
    nomor 1-6 ada pada kedua aspek, jadi nomor saja tidak cukup."""
    from app.models import Indikator, Periode

    return await ambil(
        db, Indikator, Indikator.aspek == aspek, Indikator.nomor == nomor, Indikator.sub == sub,
        Indikator.periode_id == Periode.id, Periode.tahun == tahun)


async def jumlah_pengguna(db: Any) -> int:
    from app.models import Pengguna

    return await hitung(db, Pengguna)


async def jejak(db: Any, aksi: str) -> list[tuple[str, str]]:
    """(objek, ringkasan) semua catatan audit ber-``aksi`` itu, dari yang terlama."""
    from sqlalchemy import select

    from app.models import LogAktivitas

    q = select(LogAktivitas.objek, LogAktivitas.ringkasan).where(LogAktivitas.aksi == aksi).order_by(LogAktivitas.id)
    return [(objek, ringkasan) for objek, ringkasan in (await db.execute(q)).all()]


async def sandi_cocok(db: Any, username: str, sandi: str) -> bool:
    from app.security import periksa_sandi

    pengguna = await akun(db, username)
    return bool(pengguna.password_hash) and (await periksa_sandi(sandi, pengguna.password_hash))[0]
