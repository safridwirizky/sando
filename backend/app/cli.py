"""Perintah pengelolaan SANDO -- pengganti ``python manage.py ...`` pada versi Django.

    uv run python -m app.cli --help
    uv run python -m app.cli seed --tahun 2027
    uv run python -m app.cli pengguna-buat budi --peran verifikator --nama "Budi Santoso"
    uv run python -m app.cli pengguna-sandi admin
    uv run python -m app.cli esa-office-cek
    uv run python -m app.cli import-data laporan/ --dry-run
    uv run python -m app.cli migrasi-django db.sqlite3 --dry-run

Skema basis data dibuat oleh Alembic (``uv run alembic upgrade head``), bukan oleh perintah ini.
Modul berat (SQLAlchemy, pwdlib, pdfplumber) diimpor di dalam perintah yang memakainya, supaya
``--help`` dan pengurai argumen tetap ringan dan bisa diuji tanpa basis data.

Kode keluar: 0 berhasil, 1 galat (pesannya ke stderr, tanpa traceback), 2 salah pemakaian.
"""
import argparse
import asyncio
import getpass
import os
import socket
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import iga
from . import konstanta as k
from .config import WITA, ConfigError, Settings

PERINTAH_ALEMBIC = "uv run alembic upgrade head"

# ``indikator-panduan --aspek``: ketiga aspek sama-sama bernomor mulai 1.
ASPEK_PANDUAN = {"spd": k.SPD, "spd-pd": k.SPD_PD, "sipd": k.SID}
LABEL_ASPEK_PANDUAN = {k.SPD: "SPD pemda", k.SPD_PD: "SPD perangkat daerah", k.SID: "SIPD"}


class GalatPerintah(Exception):
    """Galat yang ditampilkan apa adanya kepada operator (tanpa traceback)."""


def _cetak_galat(teks: str) -> None:
    print(teks, file=sys.stderr)


def tahun_ini() -> int:
    """Tahun berjalan menurut WITA (zona waktu Rote Ndao), sama dengan ``layanan.hari_ini``."""
    return datetime.now(WITA).year


@dataclass
class Konteks:
    cfg: Settings
    db: Any = None                       # AsyncSession; None untuk perintah tanpa basis data
    cetak: Callable[[str], None] = print
    cetak_galat: Callable[[str], None] = _cetak_galat
    kode_keluar: int = field(default=0)  # perintah boleh menaikkannya tanpa melempar galat
    transport: Any = None                # Transport HTTP ke Esa Office; None = httpx (uji menyuntikkan IdP palsu)


Fungsi = Callable[[Konteks, argparse.Namespace], Awaitable[None]]


# ------------------------------------------------------------------ pembantu

def _tanggal(teks: str) -> date:
    try:
        return date.fromisoformat(teks)
    except ValueError:
        raise argparse.ArgumentTypeError(f"bukan tanggal berformat TTTT-BB-HH: {teks!r}") from None


def _positif(teks: str) -> int:
    try:
        nilai = int(teks)
    except ValueError:
        raise argparse.ArgumentTypeError(f"bukan bilangan bulat: {teks!r}") from None
    if nilai <= 0:
        raise argparse.ArgumentTypeError("harus lebih dari 0")
    return nilai


def tabel(judul: Sequence[str], baris: Sequence[Sequence[Any]]) -> list[str]:
    """Baris teks bertabel rata kiri, kolom selebar isi terpanjangnya."""
    teks = [[str(sel) for sel in b] for b in baris]
    lebar = [max(len(j), *(len(b[i]) for b in teks)) if teks else len(j) for i, j in enumerate(judul)]
    garis = ["  ".join(j.ljust(lebar[i]) for i, j in enumerate(judul)).rstrip(),
             "  ".join("-" * w for w in lebar)]
    garis += ["  ".join(sel.ljust(lebar[i]) for i, sel in enumerate(b)).rstrip() for b in teks]
    return garis


def minta_sandi(args: argparse.Namespace, *, label: str = "Kata sandi") -> str:
    """Kata sandi dari ``--sandi``, ``--sandi-stdin``, atau diminta di terminal (dua kali, tak terlihat)."""
    if getattr(args, "sandi", None) is not None:
        return str(args.sandi)
    if getattr(args, "sandi_stdin", False):
        sandi = sys.stdin.readline().rstrip("\r\n")
        if not sandi:
            raise GalatPerintah("Tidak ada kata sandi yang dibaca dari stdin.")
        return sandi
    pertama = getpass.getpass(f"{label}: ")
    if getpass.getpass("Ulangi: ") != pertama:
        raise GalatPerintah("Kedua isian kata sandi tidak sama.")
    return pertama


def pastikan_sandi_layak(sandi: str, pengguna: Any = None) -> None:
    from .security import galat_kebijakan_sandi

    galat = galat_kebijakan_sandi(sandi, pengguna)
    if galat:
        raise GalatPerintah("Kata sandi ditolak: " + "; ".join(galat))


async def _pengguna(db: Any, username: str) -> Any:
    from sqlalchemy import select

    from .models import Pengguna

    pengguna = (await db.execute(select(Pengguna).where(Pengguna.username == username))).scalar_one_or_none()
    if pengguna is None:
        raise GalatPerintah(f"Pengguna '{username}' tidak ditemukan.")
    return pengguna


async def _opd(db: Any, kode: str) -> Any:
    from sqlalchemy import func, select

    from .models import OPD

    opd = (await db.execute(select(OPD).where(func.lower(OPD.kode) == kode.lower()))).scalar_one_or_none()
    if opd is None:
        raise GalatPerintah(f"OPD dengan kode '{kode}' tidak ditemukan (lihat: opd-daftar).")
    return opd


async def _periode(db: Any, tahun: int | None) -> Any:
    from sqlalchemy import select

    from .models import Periode

    if tahun:
        periode = (await db.execute(select(Periode).where(Periode.tahun == tahun))).scalar_one_or_none()
        if periode is None:
            raise GalatPerintah(f"Periode {tahun} belum ada. Buat dulu: "
                                f"uv run python -m app.cli periode-buat --tahun {tahun}")
        return periode
    periode = (await db.execute(select(Periode).where(Periode.aktif.is_(True)).limit(1))).scalar_one_or_none()
    if periode is None:
        raise GalatPerintah("Belum ada periode aktif. Berikan --tahun atau jalankan perintah seed dulu.")
    return periode


async def _admin_aktif_lain(db: Any, pengguna: Any) -> bool:
    """Apakah masih ada administrator aktif selain ``pengguna``?"""
    from sqlalchemy import func, select

    from .models import Pengguna

    jumlah = (await db.execute(
        select(func.count()).select_from(Pengguna).where(
            Pengguna.peran == k.ADMIN, Pengguna.is_active.is_(True), Pengguna.id != pengguna.id))).scalar_one()
    return bool(jumlah)


# ------------------------------------------------------------------ seed

async def perintah_seed(ctx: Konteks, args: argparse.Namespace) -> None:
    from . import seed

    sandi_operator = None if args.tanpa_sandi_operator else args.sandi_operator
    if sandi_operator is not None and sandi_operator != seed.SANDI_OPERATOR_BAWAAN:
        pastikan_sandi_layak(sandi_operator)         # sandi pilihan operator sistem harus lolos kebijakan
    hasil = await seed.jalankan_seed(
        ctx.db, tahun=args.tahun, admin=args.admin, sandi_operator=sandi_operator,
        buat_operator=not args.tanpa_operator)
    await ctx.db.commit()

    ctx.cetak(f"{len(seed.DAFTAR_OPD)} OPD siap ({hasil.opd_baru} baru).")
    if args.tanpa_operator:
        ctx.cetak("Akun operator OPD tidak dibuat (--tanpa-operator).")
    elif sandi_operator is None:
        ctx.cetak(f"{hasil.operator_baru} akun operator baru dibuat TANPA kata sandi lokal "
                  "(hanya bisa masuk lewat Esa Office). Beri kata sandi bila perlu: pengguna-sandi USERNAME.")
    else:
        ctx.cetak(f"{hasil.operator_baru} akun operator baru dibuat (dari {len(seed.DAFTAR_OPD)} OPD). "
                  f"Username = kode OPD huruf kecil, sandi awal '{sandi_operator}' untuk semua")
        if hasil.operator_baru:
            ctx.cetak("  -- WAJIB diganti (pengguna-sandi) atau dimatikan (--tanpa-sandi-operator) "
                      "sebelum dipakai sungguhan.")
    ctx.cetak(f"Periode {hasil.periode.tahun} aktif{' (baru)' if hasil.periode_baru else ''}. "
              f"{hasil.indikator} baris indikator dimuat.")
    if hasil.sandi_admin:
        ctx.cetak(f"\nAkun administrator dibuat.\n  Pengguna  : {args.admin}\n  Kata sandi: {hasil.sandi_admin}\n"
                  "Catat sekarang, lalu ganti setelah masuk pertama kali (pengguna-sandi).\n")
    else:
        ctx.cetak("Akun administrator sudah ada, dilewati.")
    ctx.cetak("Akun operator hasil seed ditandai Admin OPD (boleh mengisi Satuan Perangkat Daerah OPD-nya). "
              "Pegawai yang masuk lewat Esa Office bukan Admin OPD sampai ditetapkan: pengguna-ubah USERNAME "
              "--admin-opd (atau lewat menu Kelola Akun).")
    ctx.cetak("Ingat: IIPD dihitung per Perangkat Daerah/Unit Pelaksana. Unit yang dinilai sendiri (UPTD, "
              "Puskesmas, SD, SMP) didaftarkan dulu sebagai OPD: opd-tambah KODE \"NAMA\".")


# ------------------------------------------------------------------ OPD

async def perintah_opd_daftar(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import func, select

    from .models import OPD, Pengguna

    jumlah_akun = (select(Pengguna.opd_id, func.count().label("n")).group_by(Pengguna.opd_id)).subquery()
    baris = (await ctx.db.execute(
        select(OPD, func.coalesce(jumlah_akun.c.n, 0)).outerjoin(jumlah_akun, jumlah_akun.c.opd_id == OPD.id)
        .order_by(OPD.kode))).all()
    ctx.cetak("\n".join(tabel(
        ("KODE", "NAMA", "ID ESA OFFICE", "AKTIF", "AKUN"),
        [(o.kode, o.nama, o.esa_id or "-", "ya" if o.aktif else "tidak", n) for o, n in baris])))
    ctx.cetak(f"\n{len(baris)} OPD.")


async def perintah_opd_tambah(ctx: Konteks, args: argparse.Namespace) -> None:
    """Daftarkan Perangkat Daerah/Unit Pelaksana baru. IIPD dihitung per baris OPD, jadi unit yang dinilai
    sendiri (UPTD, Puskesmas, SD, SMP -- juknis Bab V) perlu menjadi satu OPD tersendiri."""
    from sqlalchemy import func, select

    from .models import OPD, catat

    kode, nama = args.kode.strip().upper(), " ".join(args.nama.split())
    if not kode or not nama or any(c.isspace() for c in kode):
        raise GalatPerintah("KODE (tanpa spasi) dan NAMA tidak boleh kosong.")
    if len(kode) > 20 or len(nama) > 150:
        raise GalatPerintah("KODE paling panjang 20 karakter dan NAMA paling panjang 150 karakter.")
    ada = (await ctx.db.execute(select(OPD).where(func.lower(OPD.kode) == kode.lower()))).scalar_one_or_none()
    if ada is not None:
        raise GalatPerintah(f"Kode '{ada.kode}' sudah dipakai OPD '{ada.nama}'.")
    singkatan = (args.singkatan or kode).strip()[:40]
    ctx.db.add(OPD(kode=kode, nama=nama, singkatan=singkatan))
    catat(ctx.db, None, "tambah OPD (CLI)", kode, nama)
    await ctx.db.commit()
    ctx.cetak(f"OPD {kode} ({nama}) ditambahkan. Buat akun operatornya, mis.: "
              f"pengguna-buat {kode.lower()} --opd {kode}")


async def perintah_opd_esa_id(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy.exc import IntegrityError

    from .models import catat

    if args.hapus == (args.esa_id is not None):
        raise GalatPerintah("Beri ESA_ID, atau pakai --hapus (salah satu).")
    opd = await _opd(ctx.db, args.kode)
    baru = "" if args.hapus else args.esa_id.strip()
    if not args.hapus and not baru:
        raise GalatPerintah("ESA_ID tidak boleh kosong (pakai --hapus untuk mengosongkan).")
    opd.esa_id = baru
    catat(ctx.db, None, "ubah ID Esa Office OPD (CLI)", opd.kode, f"esa_id={baru or '-'}")
    try:
        await ctx.db.commit()
    except IntegrityError:
        await ctx.db.rollback()
        raise GalatPerintah(f"ID Esa Office '{baru}' sudah dipakai OPD lain.") from None
    ctx.cetak(f"{opd.kode}: ID Esa Office {'dikosongkan' if not baru else 'diatur ke ' + baru}.")


# ------------------------------------------------------------------ periode dan indikator

async def perintah_periode_daftar(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import func, select

    from .models import Indikator, Inovasi, Periode

    n_ind = (select(Indikator.periode_id, func.count().label("n")).where(Indikator.aktif.is_(True))
             .group_by(Indikator.periode_id).subquery())          # indikator nonaktif tak dihitung
    n_inv = select(Inovasi.periode_id, func.count().label("n")).group_by(Inovasi.periode_id).subquery()
    baris = (await ctx.db.execute(
        select(Periode, func.coalesce(n_ind.c.n, 0), func.coalesce(n_inv.c.n, 0))
        .outerjoin(n_ind, n_ind.c.periode_id == Periode.id).outerjoin(n_inv, n_inv.c.periode_id == Periode.id)
        .order_by(Periode.tahun.desc()))).all()
    ctx.cetak("\n".join(tabel(
        ("TAHUN", "AKTIF", "BUKA", "TUTUP", "INDIKATOR", "INOVASI", "PEMBAGI IID", "URUSAN IID"),
        [(p.tahun, "ya" if p.aktif else "-", p.window_buka or "-", p.window_tutup or "-", a, b,
          p.pembagi_minimal, p.min_urusan_yandas)
         for p, a, b in baris])))


async def perintah_periode_buat(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from . import seed
    from .models import Periode

    if (await ctx.db.execute(select(Periode.id).where(Periode.tahun == args.tahun))).first():
        raise GalatPerintah(f"Periode {args.tahun} sudah ada (aktifkan dengan periode-aktifkan, "
                            "segarkan katalognya dengan indikator-muat).")
    periode, _ = await seed.siapkan_periode(
        ctx.db, args.tahun, aktifkan=args.aktif, window_buka=args.buka, window_tutup=args.tutup,
        catatan=args.catatan, pembagi_minimal=args.pembagi, min_urusan_yandas=args.min_urusan)
    jumlah = await seed.muat_indikator(ctx.db, periode)
    await ctx.db.commit()
    ctx.cetak(f"Periode {periode.tahun} dibuat{' dan diaktifkan' if periode.aktif else ''}. "
              f"{jumlah} baris indikator (SPD pemda {len(iga.SPD)}, SPD perangkat daerah {len(iga.SPD_PD)}, "
              f"SIPD {len(iga.SID)}) dimuat. IID: pembagi minimal {periode.pembagi_minimal}, "
              f"minimal {periode.min_urusan_yandas} urusan wajib pelayanan dasar.")


async def perintah_periode_iid(ctx: Konteks, args: argparse.Namespace) -> None:
    from .models import catat

    periode = await _periode(ctx.db, args.tahun)
    perubahan: list[str] = []
    if args.pembagi is not None:
        periode.pembagi_minimal = args.pembagi
        perubahan.append(f"pembagi minimal={args.pembagi}")
    if args.min_urusan is not None:
        periode.min_urusan_yandas = args.min_urusan
        perubahan.append(f"minimal urusan={args.min_urusan}")
    if not perubahan:                                  # tanpa opsi: hanya menampilkan nilai yang berlaku
        ctx.cetak(f"Periode {periode.tahun}: pembagi minimal {periode.pembagi_minimal}, minimal "
                  f"{periode.min_urusan_yandas} urusan wajib pelayanan dasar. Beri --pembagi dan/atau "
                  "--min-urusan untuk mengubahnya.")
        return
    catat(ctx.db, None, "ubah parameter IID periode (CLI)", periode.tahun, ", ".join(perubahan))
    await ctx.db.commit()
    ctx.cetak(f"Parameter IID periode {periode.tahun} diperbarui: {', '.join(perubahan)}.")


async def perintah_periode_aktifkan(ctx: Konteks, args: argparse.Namespace) -> None:
    from . import seed

    periode = await _periode(ctx.db, args.tahun)
    await seed.aktifkan_periode(ctx.db, periode)
    await ctx.db.commit()
    ctx.cetak(f"Periode {periode.tahun} sekarang aktif.")


async def perintah_indikator_muat(ctx: Konteks, args: argparse.Namespace) -> None:
    from . import seed

    periode = await _periode(ctx.db, args.tahun)
    jumlah = await seed.muat_indikator(ctx.db, periode)
    await ctx.db.commit()
    ctx.cetak(f"{jumlah} baris indikator periode {periode.tahun} dimuat ulang dari katalog "
              "(kolom 'panduan' hanya diisi bila masih kosong).")


async def perintah_indikator_panduan(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from .models import Indikator, catat

    if (args.teks is None) == (args.berkas is None):
        raise GalatPerintah("Beri --teks atau --berkas (salah satu).")
    if args.teks is not None:
        teks = args.teks
    else:
        try:
            teks = Path(args.berkas).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise GalatPerintah(f"Berkas panduan tidak dapat dibaca ({args.berkas}): {e}") from e
    periode = await _periode(ctx.db, args.tahun)
    kode = args.kode.strip().lower()
    daftar = (await ctx.db.execute(select(Indikator).where(Indikator.periode_id == periode.id))).scalars().all()
    aspek = ASPEK_PANDUAN.get(args.aspek or "")
    ditemukan = [i for i in daftar if i.kode.lower() == kode and (aspek is None or i.aspek == aspek)
                 and i.aktif]
    if not ditemukan:
        raise GalatPerintah(f"Indikator '{args.kode}' tidak ada pada periode {periode.tahun}.")
    if len(ditemukan) > 1:      # ketiga aspek sama-sama bernomor 1, 2, ...
        raise GalatPerintah(f"Kode '{args.kode}' dipakai lebih dari satu aspek ({', '.join(sorted(i.aspek for i in ditemukan))}"
                            "): tambahkan --aspek spd (Satuan Pemerintah Daerah), --aspek spd-pd (Satuan "
                            "Perangkat Daerah), atau --aspek sipd.")
    ind = ditemukan[0]
    ind.panduan = teks.strip()
    catat(ctx.db, None, "ubah panduan indikator (CLI)", f"{ind.aspek}/{ind.kode}", f"periode {periode.tahun}")
    await ctx.db.commit()
    ctx.cetak(f"Panduan indikator {LABEL_ASPEK_PANDUAN[ind.aspek]} {ind.kode} "
              f"(periode {periode.tahun}) diperbarui.")


# ------------------------------------------------------------------ pengguna

async def perintah_pengguna_daftar(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import contains_eager

    from .models import OPD, Pengguna

    kueri = select(Pengguna).outerjoin(Pengguna.opd).options(contains_eager(Pengguna.opd))
    if args.peran:
        kueri = kueri.where(Pengguna.peran == args.peran)
    if args.opd:
        kueri = kueri.where(OPD.id == (await _opd(ctx.db, args.opd)).id)
    daftar = (await ctx.db.execute(kueri.order_by(Pengguna.peran, Pengguna.username))).scalars().unique().all()
    ctx.cetak("\n".join(tabel(
        ("USERNAME", "PERAN", "AKTIF", "OPD", "ADMIN OPD", "ESA OFFICE", "SANDI LOKAL", "NAMA"),
        [(u.username, u.peran, "ya" if u.is_active else "tidak", u.opd.kode if u.opd else "-",
          "ya" if u.is_admin_opd else "-", u.identity_provider or "-", "ya" if u.punya_sandi_lokal else "tidak",
          u.nama_tampil) for u in daftar])))
    ctx.cetak(f"\n{len(daftar)} pengguna.")


async def perintah_pengguna_buat(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from .models import Pengguna, catat
    from .security import hash_sandi

    username = args.username.strip()
    if not username or len(username) > 150:
        raise GalatPerintah("Username wajib diisi (maksimal 150 karakter).")
    if (await ctx.db.execute(select(Pengguna.id).where(Pengguna.username == username))).first():
        raise GalatPerintah(f"Username '{username}' sudah dipakai.")
    opd = await _opd(ctx.db, args.opd) if args.opd else None
    if args.peran == k.OPERATOR and opd is None:
        raise GalatPerintah("Operator OPD wajib punya OPD: tambahkan --opd KODE.")
    if args.admin_opd and args.peran != k.OPERATOR:
        raise GalatPerintah("--admin-opd hanya untuk akun operator OPD.")

    password_hash = None
    if not args.tanpa_sandi:
        sandi = minta_sandi(args)
        pastikan_sandi_layak(sandi)
        password_hash = await hash_sandi(sandi)
    istimewa = args.peran == k.ADMIN
    ctx.db.add(Pengguna(
        username=username, peran=args.peran, opd_id=opd.id if opd else None, nama=args.nama[:200],
        email=args.email[:254], nip=args.nip[:25], telepon=args.telepon[:25], password_hash=password_hash,
        is_staff=istimewa, is_superuser=istimewa, is_admin_opd=args.admin_opd))
    catat(ctx.db, None, "buat pengguna (CLI)", username,
          f"peran={args.peran}" + (", admin_opd" if args.admin_opd else ""))
    try:
        await ctx.db.commit()
    except IntegrityError:                       # balapan dengan pembuat lain
        await ctx.db.rollback()
        raise GalatPerintah(f"Username '{username}' sudah dipakai.") from None
    ctx.cetak(f"Pengguna '{username}' ({args.peran}{', Admin OPD' if args.admin_opd else ''}) dibuat"
              + ("" if password_hash else " tanpa kata sandi lokal (hanya lewat Esa Office)") + ".")


async def perintah_pengguna_sandi(ctx: Konteks, args: argparse.Namespace) -> None:
    from .models import catat
    from .security import hash_sandi

    pengguna = await _pengguna(ctx.db, args.username)
    sandi = minta_sandi(args, label=f"Kata sandi baru untuk {pengguna.username}")
    pastikan_sandi_layak(sandi, pengguna)
    pengguna.password_hash = await hash_sandi(sandi)
    catat(ctx.db, None, "ganti kata sandi (CLI)", pengguna.username)
    await ctx.db.commit()
    ctx.cetak(f"Kata sandi '{pengguna.username}' diganti.")


async def perintah_pengguna_ubah(ctx: Konteks, args: argparse.Namespace) -> None:
    from .models import catat

    pengguna = await _pengguna(ctx.db, args.username)
    perubahan: list[str] = []

    if args.peran and args.peran != pengguna.peran:
        if pengguna.peran == k.ADMIN and pengguna.is_active and not await _admin_aktif_lain(ctx.db, pengguna):
            raise GalatPerintah("Tidak boleh menurunkan administrator aktif terakhir.")
        pengguna.peran = args.peran
        pengguna.is_staff = pengguna.is_superuser = args.peran == k.ADMIN
        perubahan.append(f"peran={args.peran}")
    if args.tanpa_opd:
        pengguna.opd_id = None
        perubahan.append("opd=-")
    elif args.opd:
        pengguna.opd_id = (await _opd(ctx.db, args.opd)).id
        perubahan.append(f"opd={args.opd}")
    for kolom in ("nama", "email", "nip", "telepon"):
        nilai = getattr(args, kolom)
        if nilai is not None:
            lebar = {"nama": 200, "email": 254, "nip": 25, "telepon": 25}[kolom]
            setattr(pengguna, kolom, nilai[:lebar])
            perubahan.append(kolom)
    if args.admin_opd or args.bukan_admin_opd:
        if pengguna.peran != k.OPERATOR:
            raise GalatPerintah("Admin OPD hanya untuk akun operator OPD (admin dan verifikator tidak dibatasi).")
        pengguna.is_admin_opd = bool(args.admin_opd)
        perubahan.append("admin_opd=ya" if args.admin_opd else "admin_opd=tidak")
    if args.nonaktif:
        if pengguna.peran == k.ADMIN and pengguna.is_active and not await _admin_aktif_lain(ctx.db, pengguna):
            raise GalatPerintah("Tidak boleh menonaktifkan administrator aktif terakhir.")
        pengguna.is_active = False
        perubahan.append("nonaktif")
    elif args.aktif:
        pengguna.is_active = True
        perubahan.append("aktif")

    if pengguna.peran == k.OPERATOR and pengguna.opd_id is None:
        raise GalatPerintah("Operator OPD wajib punya OPD (--opd KODE).")
    if not perubahan:
        raise GalatPerintah("Tidak ada yang diubah: beri salah satu opsi (lihat --help).")
    catat(ctx.db, None, "ubah pengguna (CLI)", pengguna.username, ", ".join(perubahan))
    await ctx.db.commit()
    ctx.cetak(f"Pengguna '{pengguna.username}' diperbarui: {', '.join(perubahan)}.")


async def perintah_pengguna_lepas_tautan(ctx: Konteks, args: argparse.Namespace) -> None:
    from .models import catat

    pengguna = await _pengguna(ctx.db, args.username)
    if not pengguna.external_subject:
        raise GalatPerintah(f"Pengguna '{pengguna.username}' tidak tertaut ke Esa Office.")
    if not pengguna.punya_sandi_lokal and pengguna.is_active:
        ctx.cetak_galat("Peringatan: akun ini tidak punya kata sandi lokal; setelah tautan dilepas ia baru bisa "
                        "masuk lagi bila Esa Office menautkannya kembali (lewat NIP yang diizinkan) atau "
                        "kata sandi diberikan (pengguna-sandi).")
    lama = f"{pengguna.identity_provider}/{pengguna.external_subject}"
    pengguna.identity_provider = ""
    pengguna.external_subject = ""
    catat(ctx.db, None, "lepas tautan Esa Office (CLI)", pengguna.username)
    await ctx.db.commit()
    ctx.cetak(f"Tautan {lama} dilepas dari '{pengguna.username}'.")


# ------------------------------------------------------------------ Esa Office dan impor

async def perintah_esa_office_cek(ctx: Konteks, args: argparse.Namespace) -> None:
    from .esa_office import KlienEsaOffice

    esa = KlienEsaOffice(ctx.cfg, ctx.transport)
    if not esa.aktif:
        raise GalatPerintah("ESA_OFFICE_ISSUER kosong, jadi SSO Esa Office tidak menyala. "
                            "Isi variabel ESA_OFFICE_* di backend/.env (lihat .env.example).")
    baris = await esa.diagnosa()
    for b in baris:
        ctx.cetak(b)
    if any((": GAGAL" in b or ": SALAH" in b) for b in baris):
        raise GalatPerintah("Ada masalah pada SSO Esa Office (lihat di atas).")
    ctx.cetak("\nKonfigurasi dan Esa Office terbaca dengan benar.")


async def perintah_import_data(ctx: Konteks, args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from . import impor_laporan as il
    from . import laporan_pdf as lp
    from .models import Indikator, Pengguna

    berkas_pdf = lp.kumpulkan_berkas(args.sumber, ctx.cetak_galat)
    if not berkas_pdf:
        raise GalatPerintah("Tidak ada berkas .pdf ditemukan dari argumen yang diberikan.")
    periode = await _periode(ctx.db, args.tahun)
    indikator_sid = list((await ctx.db.execute(
        select(Indikator).where(Indikator.periode_id == periode.id, Indikator.aspek == k.SID,
                                Indikator.aktif.is_(True)).order_by(Indikator.nomor, Indikator.sub))).scalars())
    if not indikator_sid:
        raise GalatPerintah(f"Periode {periode.tahun} belum punya katalog indikator SIPD. "
                            f"Jalankan dulu: uv run python -m app.cli indikator-muat {periode.tahun}")
    if args.pengguna:
        pengguna = await _pengguna(ctx.db, args.pengguna)
    else:
        pengguna = (await ctx.db.execute(
            select(Pengguna).where(Pengguna.is_superuser.is_(True)).order_by(Pengguna.id).limit(1))).scalar_one_or_none()
    opd_cadangan = await _opd(ctx.db, args.opd) if args.opd else None

    opsi = lp.OpsiImpor(status=args.status, perbarui=args.perbarui, dry_run=args.dry_run)
    try:
        hasil = await il.impor_berkas(
            ctx.db, berkas_pdf, periode=periode, indikator_sid=indikator_sid, pengguna=pengguna,
            opd_cadangan=opd_cadangan, opsi=opsi, cetak=ctx.cetak, cetak_galat=ctx.cetak_galat)
    except lp.GalatImpor as e:
        raise GalatPerintah(str(e)) from e
    lp.cetak_ringkasan(hasil, args.dry_run, ctx.cetak)
    if any(h.status == "gagal" for h in hasil):
        ctx.kode_keluar = 1


async def perintah_migrasi_django(ctx: Konteks, args: argparse.Namespace) -> None:
    from . import migrasi_django as md
    from .models import catat

    sumber = args.sumber or os.environ.get("DJANGO_DATABASE_URL", "")
    if not sumber:
        raise GalatPerintah("Sumber data belum disebut: beri jalur berkas SQLite atau DSN PostgreSQL basis data "
                            "Django, atau isi variabel lingkungan DJANGO_DATABASE_URL (supaya kata sandi basis "
                            "data tidak tertulis di riwayat shell).")
    try:
        mentah = await md.baca_sumber(sumber)
        hasil = md.ubah(mentah, potong=args.potong)
        md.cetak_laporan(hasil.laporan, ctx.cetak)
        if hasil.laporan.ada_galat:
            raise GalatPerintah("Ada data yang tidak dapat dipindahkan (lihat GALAT di atas); tidak ada yang dimuat.")
        ctx.cetak("")
        await md.muat(ctx.db, hasil, dry_run=args.dry_run, cetak=ctx.cetak)
    except md.GalatMigrasi as e:
        raise GalatPerintah(str(e)) from e

    if args.dry_run:
        ctx.cetak("\nSimulasi berhasil: seluruh data masuk tanpa melanggar batasan basis data, lalu dibatalkan. "
                  "Jalankan tanpa --dry-run untuk memindahkannya sungguhan.")
        return
    jumlah = ", ".join(f"{n} {nama}" for nama, n in md.ringkas_jumlah(hasil).items())
    catat(ctx.db, None, "migrasi dari Django (CLI)", "", jumlah)
    await ctx.db.commit()
    ctx.cetak("\nMigrasi selesai. Langkah berikutnya:\n"
              "  1. Arahkan penyimpanan berkas (MEDIA_ROOT atau R2_*) ke tempat yang sama dengan versi Django: "
              "kunci berkas disalin apa adanya.\n"
              "  2. Pengguna lama masuk dengan kata sandi lama; hash PBKDF2 mereka diganti Argon2 pada "
              "login pertama.\n"
              "  3. Muat indikator SPD baru dan teks indikator juknis IIPD: indikator-muat. Indikator SPD "
              "lama (tingkat daerah) sudah diarsipkan nonaktif.\n"
              "  4. Periksa hasilnya: pengguna-daftar, opd-daftar, periode-daftar.")


# ------------------------------------------------------------------ pengurai argumen

@dataclass(frozen=True)
class Perintah:
    nama: str
    fungsi: Fungsi
    ringkas: str
    butuh_db: bool = True


def _daftar_perintah() -> list[tuple[Perintah, Callable[[argparse.ArgumentParser], None]]]:
    """Semua perintah beserta fungsi yang mendaftarkan argumennya."""

    def seed_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument("--tahun", type=_positif, default=tahun_ini(), help="tahun periode aktif (bawaan: tahun ini)")
        p.add_argument("--admin", default="admin", help="username administrator (bawaan: admin)")
        grup = p.add_mutually_exclusive_group()
        grup.add_argument("--sandi-operator", default="admin123",
                          help="sandi awal semua akun operator OPD (bawaan: admin123 -- GANTI untuk produksi)")
        grup.add_argument("--tanpa-sandi-operator", action="store_true",
                          help="buat akun operator tanpa kata sandi lokal (hanya masuk lewat Esa Office)")
        grup.add_argument("--tanpa-operator", action="store_true", help="jangan buat akun operator per OPD")

    def tanpa_arg(p: argparse.ArgumentParser) -> None:
        return None

    def opd_tambah(p: argparse.ArgumentParser) -> None:
        p.add_argument("kode", help="kode unik tanpa spasi, mis. PKM-BATUTUA (disimpan huruf besar)")
        p.add_argument("nama", help="nama lengkap Perangkat Daerah/Unit Pelaksana")
        p.add_argument("--singkatan", help="nama pendek untuk tabel dan ekspor (bawaan: kode)")

    def opd_esa(p: argparse.ArgumentParser) -> None:
        p.add_argument("kode", help="kode OPD (huruf besar-kecil bebas)")
        p.add_argument("esa_id", nargs="?", help="ID perangkat daerah di Esa Office (klaim perangkat_daerah.id)")
        p.add_argument("--hapus", action="store_true", help="kosongkan ID Esa Office OPD ini")

    def periode_buat(p: argparse.ArgumentParser) -> None:
        p.add_argument("--tahun", type=_positif, required=True)
        p.add_argument("--buka", type=_tanggal, help="awal jendela pelaporan (TTTT-BB-HH)")
        p.add_argument("--tutup", type=_tanggal, help="akhir jendela pelaporan (TTTT-BB-HH)")
        p.add_argument("--catatan", default="")
        p.add_argument("--aktif", action="store_true", help="langsung jadikan periode aktif")
        p.add_argument("--pembagi", type=_positif,
                       help="pembagi minimal rata-rata skor SID pada IID (bawaan menurut tahun: 2026 -> 12, 2027 -> 14)")
        p.add_argument("--min-urusan", type=_positif,
                       help="minimal urusan wajib pelayanan dasar agar Jumlah Inovasi IID dinilai "
                            "(bawaan menurut tahun: 2026 -> 5, 2027 -> 6)")

    def periode_iid(p: argparse.ArgumentParser) -> None:
        p.add_argument("tahun", type=_positif, nargs="?", help="bawaan: periode aktif")
        p.add_argument("--pembagi", type=_positif, help="pembagi minimal rata-rata skor SID pada IID")
        p.add_argument("--min-urusan", type=_positif, help="minimal urusan wajib pelayanan dasar")

    def tahun_wajib(p: argparse.ArgumentParser) -> None:
        p.add_argument("tahun", type=_positif)

    def tahun_opsional(p: argparse.ArgumentParser) -> None:
        p.add_argument("tahun", type=_positif, nargs="?", help="bawaan: periode aktif")

    def panduan(p: argparse.ArgumentParser) -> None:
        p.add_argument("tahun", type=_positif)
        p.add_argument("kode", help="nomor indikator, mis. 1 atau 18")
        p.add_argument("--aspek", choices=list(ASPEK_PANDUAN),
                       help="spd = Satuan Pemerintah Daerah (IID, 15 indikator), spd-pd = Satuan Perangkat Daerah "
                            "(IIPD, 6 indikator), sipd = SIPD (20 indikator); wajib bila nomornya ada di lebih dari "
                            "satu aspek (nomor 1-6 ada pada ketiganya)")
        p.add_argument("--teks", help="isi panduan (dokumen dukung yang diminta juknis)")
        p.add_argument("--berkas", help="berkas teks UTF-8 berisi panduan")

    def pengguna_daftar(p: argparse.ArgumentParser) -> None:
        p.add_argument("--peran", choices=[k.ADMIN, k.VERIFIKATOR, k.OPERATOR])
        p.add_argument("--opd", help="saring menurut kode OPD")

    def kata_sandi(p: argparse.ArgumentParser, *, boleh_tanpa: bool = False) -> None:
        grup = p.add_mutually_exclusive_group()
        grup.add_argument("--sandi", help="kata sandi (TIDAK disarankan: tersimpan di riwayat shell dan terlihat di "
                                          "daftar proses); tanpa opsi ini sandi diminta di terminal")
        grup.add_argument("--sandi-stdin", action="store_true", help="baca kata sandi dari baris pertama stdin")
        if boleh_tanpa:
            grup.add_argument("--tanpa-sandi", action="store_true",
                              help="buat akun tanpa kata sandi lokal (hanya masuk lewat Esa Office)")

    def pengguna_buat(p: argparse.ArgumentParser) -> None:
        p.add_argument("username")
        p.add_argument("--peran", choices=[k.ADMIN, k.VERIFIKATOR, k.OPERATOR], default=k.OPERATOR)
        p.add_argument("--opd", help="kode OPD (wajib untuk operator)")
        p.add_argument("--nama", default="")
        p.add_argument("--email", default="")
        p.add_argument("--nip", default="")
        p.add_argument("--telepon", default="")
        p.add_argument("--admin-opd", action="store_true",
                       help="jadikan Admin OPD (hanya operator): boleh mengisi Satuan Perangkat Daerah OPD-nya")
        kata_sandi(p, boleh_tanpa=True)

    def pengguna_sandi(p: argparse.ArgumentParser) -> None:
        p.add_argument("username")
        kata_sandi(p)

    def pengguna_ubah(p: argparse.ArgumentParser) -> None:
        p.add_argument("username")
        p.add_argument("--peran", choices=[k.ADMIN, k.VERIFIKATOR, k.OPERATOR])
        grup_opd = p.add_mutually_exclusive_group()
        grup_opd.add_argument("--opd", help="kode OPD baru")
        grup_opd.add_argument("--tanpa-opd", action="store_true", help="lepas dari OPD (bukan untuk operator)")
        for kolom in ("nama", "email", "nip", "telepon"):
            p.add_argument(f"--{kolom}")
        grup = p.add_mutually_exclusive_group()
        grup.add_argument("--aktif", action="store_true", help="aktifkan akun")
        grup.add_argument("--nonaktif", action="store_true", help="nonaktifkan akun")
        grup_admin = p.add_mutually_exclusive_group()
        grup_admin.add_argument("--admin-opd", action="store_true",
                                help="jadikan Admin OPD: boleh mengisi Satuan Perangkat Daerah OPD-nya (operator)")
        grup_admin.add_argument("--bukan-admin-opd", action="store_true", help="cabut status Admin OPD")

    def username_saja(p: argparse.ArgumentParser) -> None:
        p.add_argument("username")

    def impor(p: argparse.ArgumentParser) -> None:
        p.add_argument("sumber", nargs="+", help="berkas .pdf, atau folder berisi banyak .pdf")
        p.add_argument("--tahun", type=_positif, help="tahun periode tujuan (bawaan: periode aktif)")
        p.add_argument("--opd", help="kode OPD cadangan bila nama inisiator di PDF tidak cocok dengan OPD manapun")
        p.add_argument("--status", choices=[k.DRAFT, k.DIAJUKAN, k.REVISI, k.TERVERIFIKASI], default=k.TERVERIFIKASI,
                       help="status awal inovasi yang diimpor (bawaan: terverifikasi, karena sudah pernah "
                            "teregistrasi ke BSKDN)")
        p.add_argument("--pengguna", help="username yang dicatat sebagai pembuat/pemverifikasi "
                                          "(bawaan: administrator pertama)")
        p.add_argument("--perbarui", action="store_true",
                       help="timpa inovasi yang namanya sudah ada di OPD+periode yang sama (bawaan: dilewati)")
        p.add_argument("--dry-run", action="store_true", help="pratinjau saja; tidak ada yang disimpan")

    def migrasi(p: argparse.ArgumentParser) -> None:
        p.add_argument("sumber", nargs="?",
                       help="berkas SQLite (mis. db.sqlite3) atau DSN PostgreSQL basis data Django; bawaan: variabel "
                            "lingkungan DJANGO_DATABASE_URL (supaya kata sandinya tidak tertulis di riwayat shell)")
        p.add_argument("--dry-run", action="store_true",
                       help="muat semuanya ke basis data tujuan lalu batalkan; tidak ada yang tersimpan")
        p.add_argument("--potong", action="store_true",
                       help="potong teks yang lebih panjang dari kolom barunya (bawaan: itu dianggap galat)")

    return [
        (Perintah("seed", perintah_seed, "isi data awal: OPD, operator, periode aktif, indikator, administrator"),
         seed_arg),
        (Perintah("opd-daftar", perintah_opd_daftar, "daftar OPD beserta ID Esa Office dan jumlah akun"), tanpa_arg),
        (Perintah("opd-tambah", perintah_opd_tambah,
                  "daftarkan Perangkat Daerah/Unit Pelaksana baru (UPTD, Puskesmas, SD, SMP, ...)"), opd_tambah),
        (Perintah("opd-esa-id", perintah_opd_esa_id, "atur/kosongkan ID Esa Office sebuah OPD"), opd_esa),
        (Perintah("periode-daftar", perintah_periode_daftar, "daftar periode penilaian"), tanpa_arg),
        (Perintah("periode-buat", perintah_periode_buat, "buat periode baru beserta katalog indikatornya"),
         periode_buat),
        (Perintah("periode-aktifkan", perintah_periode_aktifkan, "jadikan satu periode sebagai periode aktif"),
         tahun_wajib),
        (Perintah("periode-iid", perintah_periode_iid,
                  "lihat atau ubah parameter IID sebuah periode (pembagi, urusan wajib)"),
         periode_iid),
        (Perintah("indikator-muat", perintah_indikator_muat, "muat ulang katalog indikator dari app/iga.py"),
         tahun_opsional),
        (Perintah("indikator-panduan", perintah_indikator_panduan, "isi teks panduan bukti dukung sebuah indikator"),
         panduan),
        (Perintah("pengguna-daftar", perintah_pengguna_daftar, "daftar pengguna"), pengguna_daftar),
        (Perintah("pengguna-buat", perintah_pengguna_buat, "buat pengguna (admin, verifikator, atau operator)"),
         pengguna_buat),
        (Perintah("pengguna-sandi", perintah_pengguna_sandi, "ganti kata sandi lokal seorang pengguna"),
         pengguna_sandi),
        (Perintah("pengguna-ubah", perintah_pengguna_ubah,
                  "ubah peran, OPD, data diri, status aktif, atau status Admin OPD pengguna"),
         pengguna_ubah),
        (Perintah("pengguna-lepas-tautan", perintah_pengguna_lepas_tautan,
                  "lepas tautan akun dari identitas Esa Office-nya"), username_saja),
        (Perintah("esa-office-cek", perintah_esa_office_cek,
                  "periksa SSO Esa Office dari server ini (setelan, discovery, JWKS)", butuh_db=False), tanpa_arg),
        (Perintah("import-data", perintah_import_data,
                  "impor inovasi dari PDF 'Laporan Inovasi Daerah' (IGA/BSKDN)"), impor),
        (Perintah("migrasi-django", perintah_migrasi_django,
                  "pindahkan data dari Django (SQLite/PostgreSQL) ke basis data kosong ini"),
         migrasi),
    ]


def bangun_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="Pengelolaan SANDO (pengganti manage.py pada versi Django).")
    sub = parser.add_subparsers(dest="perintah", required=True, metavar="PERINTAH")
    for perintah, tambah in _daftar_perintah():
        p = sub.add_parser(perintah.nama, help=perintah.ringkas, description=perintah.ringkas)
        tambah(p)
        p.set_defaults(_perintah=perintah)
    return parser


# ------------------------------------------------------------------ menjalankan

def galat_basis_data(e: BaseException) -> GalatPerintah | None:
    """Terjemahkan galat sambungan/skema basis data yang umum menjadi pesan yang bisa ditindaklanjuti.

    None bila ``e`` bukan galat semacam itu (biarkan naik beserta traceback-nya). Pengenalannya lewat
    jenis/atribut, tanpa mengimpor SQLAlchemy atau asyncpg, supaya bisa diuji tanpa keduanya."""
    if isinstance(e, (ConnectionError, TimeoutError, socket.gaierror)):
        return GalatPerintah(f"Tidak dapat terhubung ke basis data: {e}")
    if type(e).__module__.split(".")[0] == "asyncpg":          # galat mentah saat membuka sambungan
        return GalatPerintah(f"Basis data menolak sambungan: {e}")
    asli = getattr(e, "orig", None)                            # galat DB-API yang dibungkus SQLAlchemy
    if asli is not None and "does not exist" in str(asli):
        return GalatPerintah(f"Skema basis data belum lengkap ({asli}). Jalankan dulu: {PERINTAH_ALEMBIC}")
    return None


async def jalankan(args: argparse.Namespace, cfg: Settings | None = None, *,
                   session_factory: Any = None, transport: Any = None) -> int:
    """Jalankan perintah hasil ``parse_args``. ``session_factory`` dan ``transport`` untuk uji;
    bawaannya dari setelan (basis data) dan httpx (Esa Office)."""
    perintah: Perintah = args._perintah
    cfg = cfg or Settings.dari_lingkungan()
    if not perintah.butuh_db:
        ctx = Konteks(cfg, transport=transport)
        await perintah.fungsi(ctx, args)
        return ctx.kode_keluar

    mesin = None
    if session_factory is None:
        if not cfg.db_dikonfigurasi and not cfg.debug:
            raise GalatPerintah("Basis data belum dikonfigurasi: isi DATABASE_URL (atau DB_NAME, DB_USER, ...) "
                                "di backend/.env.")
        if (salah_url := cfg.masalah_url_db()) is not None:
            raise GalatPerintah(salah_url)
        from .db import buat_engine, buat_session_factory

        mesin = buat_engine(cfg)
        session_factory = buat_session_factory(mesin)
    try:
        async with session_factory() as db:
            ctx = Konteks(cfg, db, transport=transport)
            try:
                await perintah.fungsi(ctx, args)
            except GalatPerintah:
                raise
            except Exception as e:
                ramah = galat_basis_data(e)
                if ramah is None:
                    raise                      # bug atau galat tak dikenal: biarkan tampil dengan traceback-nya
                raise ramah from e
            return ctx.kode_keluar
    finally:
        if mesin is not None:
            await mesin.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = bangun_parser().parse_args(argv)
    try:
        return asyncio.run(jalankan(args))
    except GalatPerintah as e:
        print(f"Galat: {e}", file=sys.stderr)
        return 1
    except ConfigError as e:
        print(f"Galat: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Dibatalkan.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
