"""Migrasi skema Alembic (``alembic/``): riwayat revisi, SQL offline, dan hasilnya di PostgreSQL sungguhan.

Skema semua uji lain dibuat dari model (``create_all``); di sini yang diuji adalah jalur produksinya,
``uv run alembic upgrade head``: hasilnya harus sama dengan ``app/models.py`` (kolom, tipe, batasan, indeks,
nilai bawaan), ``downgrade`` membersihkannya, dan aplikasi berjalan di atasnya. Alembic memanggil
``asyncio.run`` di ``alembic/env.py``, yang ditolak di dalam event loop yang sedang berjalan, jadi perintahnya
dijalankan di thread terpisah. ``sqlalchemy.url`` selalu diisi eksplisit: ``Settings.dari_lingkungan`` membaca
``backend/.env`` (yang bisa menunjuk ke basis data sungguhan) dan tidak boleh ikut campur di sini.

Uji riwayat revisi, impor migrasi, dan SQL offline tidak memerlukan basis data. Sisanya perlu PostgreSQL
(``TEST_DATABASE_URL``, lihat ``tests/conftest.py``): basis data uji dikosongkan lebih dulu, lalu tabel model
dibuat ulang sesudah tiap uji supaya uji lain tidak terganggu.
"""
import ast
import asyncio
import io
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

AKAR = Path(__file__).resolve().parent.parent                 # folder backend/
URL_CONTOH = "postgresql+asyncpg://pengguna:rahasia@localhost:5432/tidak_dipakai"      # mode offline tak menyambung

SQL_KOLOM = """
    SELECT table_name, column_name, data_type, udt_name, character_maximum_length, numeric_precision,
           numeric_scale, datetime_precision, is_nullable, column_default, is_identity, identity_generation
    FROM information_schema.columns
    WHERE table_schema = current_schema() AND table_name <> 'alembic_version'"""
SQL_BATASAN = """
    SELECT c.conrelid::regclass::text, c.conname, c.contype::text, pg_get_constraintdef(c.oid)
    FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
    WHERE n.nspname = current_schema() AND c.contype IN ('p', 'u', 'f', 'c')
      AND c.conrelid::regclass::text <> 'alembic_version'"""
SQL_INDEKS = """
    SELECT tablename, indexname, indexdef FROM pg_indexes
    WHERE schemaname = current_schema() AND tablename <> 'alembic_version'"""
SQL_SISA = """
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p', 'S', 'i', 'v', 'm', 'f')
      AND c.relname NOT IN ('alembic_version', 'alembic_version_pkc')"""


# ------------------------------------------------------------------ pembantu

def konfigurasi(url: str | None, **kwargs: Any) -> Any:
    """Konfigurasi Alembic tanpa ``alembic.ini``: ``fileConfig`` di env.py (yang menata ulang logging) jadi
    tidak jalan. ``url`` None membuat env.py memakai ``Settings`` aplikasi, seperti di pemakaian sehari-hari."""
    from alembic.config import Config

    cfg = Config(**kwargs)
    cfg.set_main_option("script_location", str(AKAR / "alembic").replace("%", "%%"))
    if url is not None:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))          # "%" harus digandakan di ConfigParser
    return cfg


async def jalankan_alembic(perintah: Callable[..., Any], cfg: Any, *argumen: Any, **opsi: Any) -> None:
    await asyncio.to_thread(perintah, cfg, *argumen, **opsi)


def kepala_revisi() -> str:
    from alembic.script import ScriptDirectory

    kepala = ScriptDirectory.from_config(konfigurasi(None)).get_current_head()
    assert kepala is not None
    return kepala


async def nama_tabel(engine: Any) -> set[str]:
    from sqlalchemy import inspect

    async with engine.connect() as sambungan:
        return set(await sambungan.run_sync(lambda s: inspect(s).get_table_names()))


async def baca(engine: Any, sql: str) -> list[tuple[Any, ...]]:
    from sqlalchemy import text

    async with engine.connect() as sambungan:
        return [tuple(baris) for baris in await sambungan.execute(text(sql))]


async def potret(engine: Any) -> dict[str, set[tuple[Any, ...]]]:
    """Isi katalog PostgreSQL tentang skema yang sekarang ada: kolom, batasan (beserta definisinya), indeks."""
    hasil: dict[str, set[tuple[Any, ...]]] = {}
    for jenis, sql in (("kolom", SQL_KOLOM), ("batasan", SQL_BATASAN), ("indeks", SQL_INDEKS)):
        hasil[jenis] = set(await baca(engine, sql))
    return hasil


async def selisih_dengan_model(engine: Any) -> list[Any]:
    """Perubahan yang akan ditulis ``alembic revision --autogenerate`` sekarang; kosong berarti skema = model."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.models import Base

    def bandingkan(sambungan: Any) -> list[Any]:
        konteks = MigrationContext.configure(
            sambungan, opts={"compare_type": True, "compare_server_default": True})
        return list(compare_metadata(konteks, Base.metadata))

    async with engine.connect() as sambungan:
        return await sambungan.run_sync(bandingkan)


@pytest.fixture
async def skema_kosong(engine: Any) -> AsyncIterator[str]:
    """Basis data uji tanpa tabel apa pun; nilainya URL basis data itu (untuk Alembic). Sesudah uji, tabel model
    dibuat ulang supaya uji lain yang memakai ``engine`` sesi tidak kehilangan skemanya."""
    from sqlalchemy import text

    from app.models import Base

    async def kosongkan() -> None:
        async with engine.begin() as sambungan:
            await sambungan.run_sync(Base.metadata.drop_all)
            await sambungan.execute(text("DROP TABLE IF EXISTS alembic_version"))

    await kosongkan()
    yield engine.url.render_as_string(hide_password=False)
    await kosongkan()
    async with engine.begin() as sambungan:
        await sambungan.run_sync(Base.metadata.create_all)


@pytest.fixture
async def skema_migrasi(skema_kosong: str) -> str:
    """Basis data uji yang skemanya dibangun ``alembic upgrade head`` (bukan ``create_all``)."""
    from alembic import command

    await jalankan_alembic(command.upgrade, konfigurasi(skema_kosong), "head")
    return skema_kosong


# ------------------------------------------------------------------ riwayat revisi dan berkas migrasi (tanpa DB)

def berkas_revisi() -> list[Path]:
    hasil = sorted(p for p in (AKAR / "alembic" / "versions").glob("*.py") if not p.name.startswith("__"))
    assert hasil, "alembic/versions tidak berisi revisi"
    return hasil


def test_riwayat_revisi_lurus_dengan_satu_pangkal_dan_satu_kepala() -> None:
    pytest.importorskip("alembic.config")
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    skrip = ScriptDirectory.from_config(Config(str(AKAR / "alembic.ini")))      # termasuk alembic.ini yang sebenarnya
    revisi = list(skrip.walk_revisions())
    assert len(revisi) == len(berkas_revisi())                                  # semua berkas terbaca sebagai revisi
    assert len(skrip.get_heads()) == 1 and len(skrip.get_bases()) == 1
    assert all(not isinstance(r.down_revision, tuple) for r in revisi)          # tanpa revisi gabungan/cabang


def test_migrasi_tidak_mengimpor_kode_aplikasi() -> None:
    """Riwayat skema tidak boleh ikut berubah ketika konstanta atau model aplikasi berubah."""
    for berkas in berkas_revisi():
        for simpul in ast.walk(ast.parse(berkas.read_text(encoding="utf-8"))):
            if isinstance(simpul, ast.Import):
                modul = [a.name for a in simpul.names]
            elif isinstance(simpul, ast.ImportFrom):
                modul = [("." * simpul.level) + (simpul.module or "")]
            else:
                continue
            assert not [m for m in modul if m == "app" or m.startswith(("app.", "."))], (berkas.name, modul)


def test_setiap_revisi_punya_upgrade_dan_downgrade() -> None:
    for berkas in berkas_revisi():
        fungsi = {s.name for s in ast.parse(berkas.read_text(encoding="utf-8")).body
                  if isinstance(s, ast.FunctionDef)}
        assert {"upgrade", "downgrade"} <= fungsi, berkas.name


# ------------------------------------------------------------------ SQL offline (tanpa DB)

def test_sql_offline_naik_memuat_seluruh_skema_tanpa_koneksi() -> None:
    """``alembic upgrade head --sql``: env.py mode offline, untuk DBA yang menjalankan SQL-nya sendiri."""
    pytest.importorskip("alembic.config")
    from alembic import command

    from app.models import Base

    keluaran = io.StringIO()
    command.upgrade(konfigurasi(URL_CONTOH, output_buffer=keluaran), "head", sql=True)
    sql = keluaran.getvalue()

    for tabel in Base.metadata.sorted_tables:
        assert re.search(rf"CREATE TABLE {tabel.name} \(", sql), tabel.name
    assert "GENERATED BY DEFAULT AS IDENTITY" in sql and "GENERATED ALWAYS" not in sql     # id boleh diisi eksplisit
    assert "'[]'::jsonb" in sql                                                           # bawaan JSONB
    assert re.search(r"CREATE UNIQUE INDEX uq_periode_aktif\s+ON periode \(aktif\)\s+WHERE aktif\b", sql)
    kepala = kepala_revisi()                                      # satu revisi: INSERT; lebih dari satu: UPDATE terakhir
    assert re.search(rf"INSERT INTO alembic_version \(version_num\) VALUES \('{kepala}'\)"
                     rf"|UPDATE alembic_version SET version_num='{kepala}' WHERE", sql)


def test_sql_offline_revisi_0002_hanya_mengubah_lebar_urusan() -> None:
    pytest.importorskip("alembic.config")
    from alembic import command

    naik, turun = io.StringIO(), io.StringIO()
    command.upgrade(konfigurasi(URL_CONTOH, output_buffer=naik), "0001:0002", sql=True)
    command.downgrade(konfigurasi(URL_CONTOH, output_buffer=turun), "0002:0001", sql=True)
    assert "ALTER TABLE inovasi ALTER COLUMN urusan TYPE VARCHAR(255);" in naik.getvalue()
    assert "ALTER TABLE inovasi ALTER COLUMN urusan TYPE VARCHAR(100);" in turun.getvalue()
    for sql in (naik.getvalue(), turun.getvalue()):
        assert sql.count("ALTER TABLE") == 1 and "CREATE TABLE" not in sql and "DROP" not in sql


def test_sql_offline_turun_menghapus_semua_tabel_dalam_urutan_yang_aman() -> None:
    pytest.importorskip("alembic.config")
    from alembic import command

    from app.models import Base

    keluaran = io.StringIO()
    command.downgrade(konfigurasi(URL_CONTOH, output_buffer=keluaran), f"{kepala_revisi()}:base", sql=True)
    sql = keluaran.getvalue()

    urutan = {nama: m.start() for nama in Base.metadata.tables
              if (m := re.search(rf"DROP TABLE {nama}\b", sql)) is not None}
    assert set(urutan) == set(Base.metadata.tables)
    for tabel in Base.metadata.sorted_tables:                    # tabel yang dirujuk dihapus sesudah perujuknya
        for fk in tabel.foreign_key_constraints:
            if fk.referred_table is not tabel:
                assert urutan[tabel.name] < urutan[fk.referred_table.name], (tabel.name, fk.referred_table.name)


# ------------------------------------------------------------------ hasil migrasi di PostgreSQL

async def test_skema_alembic_identik_dengan_create_all_menurut_katalog_postgresql(
        skema_kosong: str, engine: Any) -> None:
    """Dua jalur membangun skema (model dan migrasi) dibandingkan langsung lewat katalog PostgreSQL: kolom, tipe,
    NULL, nilai bawaan, identity, nama dan definisi batasan (FK beserta ON DELETE, CHECK, UNIQUE), nama dan
    definisi indeks (termasuk yang parsial). Urutan kolom sengaja tidak dibandingkan."""
    from alembic import command

    from app.models import Base

    async with engine.begin() as sambungan:
        await sambungan.run_sync(Base.metadata.create_all)
    dari_model = await potret(engine)
    async with engine.begin() as sambungan:
        await sambungan.run_sync(Base.metadata.drop_all)
    assert await nama_tabel(engine) == set()

    await jalankan_alembic(command.upgrade, konfigurasi(skema_kosong), "head")
    dari_migrasi = await potret(engine)

    assert len(dari_model["kolom"]) == sum(len(t.columns) for t in Base.metadata.tables.values())     # potret utuh
    assert len(dari_model["batasan"]) >= len(Base.metadata.tables) and dari_model["indeks"]
    for jenis in ("kolom", "batasan", "indeks"):
        hanya_migrasi = dari_migrasi[jenis] - dari_model[jenis]
        hanya_model = dari_model[jenis] - dari_migrasi[jenis]
        assert not hanya_migrasi and not hanya_model, (
            f"{jenis} berbeda.\nHanya di migrasi: {sorted(hanya_migrasi, key=str)}\n"
            f"Hanya di model: {sorted(hanya_model, key=str)}")


async def test_autogenerate_tidak_menemukan_perubahan_sesudah_upgrade(skema_migrasi: str, engine: Any) -> None:
    """Syarat harian: sehabis ``alembic upgrade head``, ``alembic revision --autogenerate`` harus menghasilkan
    revisi kosong. Bila gagal, model diubah tanpa revisi baru (atau sebaliknya)."""
    selisih = await selisih_dengan_model(engine)
    assert selisih == [], "Model dan migrasi berbeda:\n" + "\n".join(map(str, selisih))


async def test_upgrade_mencatat_revisi_dan_diulang_tanpa_mengubah_apa_pun(skema_migrasi: str, engine: Any) -> None:
    from alembic import command

    from app.models import Base

    kepala = kepala_revisi()
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [(kepala,)]
    assert await nama_tabel(engine) == set(Base.metadata.tables) | {"alembic_version"}
    sebelum = await potret(engine)

    await jalankan_alembic(command.upgrade, konfigurasi(skema_migrasi), "head")        # sudah di kepala: tak ada kerja
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [(kepala,)]
    assert await potret(engine) == sebelum


async def test_downgrade_ke_awal_membersihkan_semuanya_dan_bisa_naik_lagi(skema_migrasi: str, engine: Any) -> None:
    from alembic import command

    from app.models import Base

    cfg = konfigurasi(skema_migrasi)
    sebelum = await potret(engine)

    await jalankan_alembic(command.downgrade, cfg, "base")
    assert await nama_tabel(engine) <= {"alembic_version"}
    assert await baca(engine, "SELECT version_num FROM alembic_version") == []
    assert await baca(engine, SQL_SISA) == []                    # tak ada tabel, urutan, atau indeks yang tertinggal

    await jalankan_alembic(command.upgrade, cfg, "head")         # pulang-pergi menghasilkan skema yang sama
    assert await nama_tabel(engine) == set(Base.metadata.tables) | {"alembic_version"}
    assert await potret(engine) == sebelum


async def test_revisi_0002_melebarkan_urusan_pada_basis_data_yang_sudah_dibangun_dari_0001(
        skema_kosong: str, engine: Any) -> None:
    """Pemakai yang sudah menjalankan ``alembic upgrade head`` pada revisi 0001 (``inovasi.urusan`` 100 karakter)
    mendapat kolom 255 dari ``upgrade head`` berikutnya. Baris yang ada tak berubah; turun kembali ke 100 ditolak
    selama ada urusan yang lebih panjang (data tidak dipotong diam-diam, versi tetap di 0002) dan berhasil
    sesudah itu."""
    from alembic import command
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    lebar = "SELECT character_maximum_length FROM information_schema.columns " \
            "WHERE table_schema = current_schema() AND table_name = 'inovasi' AND column_name = 'urusan'"
    cfg = konfigurasi(skema_kosong)

    async def alembic(perintah: Callable[..., Any], tujuan: str) -> None:
        """asyncpg menyimpan rencana kueri tiap sambungan; ``ALTER ... TYPE`` membuat rencana yang sudah ada
        (mis. ``SELECT urusan ...``) tak sah. Sambungan kolam dibuang supaya bacaan sesudahnya memakai yang baru."""
        try:
            await jalankan_alembic(perintah, cfg, tujuan)
        finally:
            await engine.dispose()

    await alembic(command.upgrade, "0001")
    assert await baca(engine, lebar) == [(100,)]

    pendek, panjang = "kesehatan, pendidikan", "u" * 255
    async with engine.begin() as sambungan:
        await sambungan.execute(text("INSERT INTO opd (kode, nama) VALUES ('X', 'Dinas X')"))
        await sambungan.execute(text("INSERT INTO periode (tahun) VALUES (2026)"))
        await sambungan.execute(
            text("INSERT INTO inovasi (periode_id, opd_id, nama, urusan) "
                 "SELECT p.id, o.id, 'Lama', :urusan FROM periode p, opd o"), {"urusan": pendek})
    with pytest.raises(DBAPIError):                              # 0001 sungguh menolak 101 karakter
        async with engine.begin() as sambungan:
            await sambungan.execute(text("UPDATE inovasi SET urusan = :u"), {"u": "u" * 101})

    await alembic(command.upgrade, "0002")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0002",)]
    assert await baca(engine, lebar) == [(255,)]
    assert await baca(engine, "SELECT urusan FROM inovasi") == [(pendek,)]
    async with engine.begin() as sambungan:
        await sambungan.execute(text("UPDATE inovasi SET urusan = :u"), {"u": panjang})
    assert await baca(engine, "SELECT urusan FROM inovasi") == [(panjang,)]

    with pytest.raises(DBAPIError):                              # mengecilkan akan memotong data -> ditolak
        await alembic(command.downgrade, "0001")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0002",)]
    assert await baca(engine, lebar) == [(255,)]
    assert await baca(engine, "SELECT urusan FROM inovasi") == [(panjang,)]

    async with engine.begin() as sambungan:
        await sambungan.execute(text("UPDATE inovasi SET urusan = :u"), {"u": pendek})
    await alembic(command.downgrade, "0001")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0001",)]
    assert await baca(engine, lebar) == [(100,)]
    assert await baca(engine, "SELECT urusan FROM inovasi") == [(pendek,)]


async def test_url_dibaca_dari_setelan_aplikasi_bila_konfigurasi_tidak_memberikannya(
        skema_kosong: str, engine: Any, cfg: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Jalur ``uv run alembic upgrade head`` sehari-hari: ``sqlalchemy.url`` kosong, URL dari ``Settings`` (di
    produksi: DATABASE_URL di backend/.env). ``dari_lingkungan`` diganti agar uji tak menyentuh .env yang sungguhan."""
    from alembic import command

    from app.config import Settings
    from app.models import Base

    dipanggil: list[bool] = []

    def pengganti(kelas: type[Settings], env_file: Any = None) -> Settings:
        dipanggil.append(True)
        return replace(cfg, database_url=skema_kosong)

    monkeypatch.setattr(Settings, "dari_lingkungan", classmethod(pengganti))
    await jalankan_alembic(command.upgrade, konfigurasi(None), "head")
    assert dipanggil
    assert await nama_tabel(engine) == set(Base.metadata.tables) | {"alembic_version"}


async def test_alembic_memakai_asyncpg_untuk_url_postgresql_polos_dan_driver_lain(
        skema_kosong: str, engine: Any) -> None:
    """SQLAlchemy 2.1 membaca ``postgresql://`` polos sebagai psycopg 3, yang tidak dipasang: tanpa normalisasi di
    env.py, ``alembic upgrade head`` mati dengan ``ModuleNotFoundError: No module named 'psycopg'``."""
    from alembic import command

    for skema in ("postgresql://", "postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        cfg = konfigurasi(skema + skema_kosong.split("://", 1)[1])
        await jalankan_alembic(command.upgrade, cfg, "head")
        assert await baca(engine, "SELECT version_num FROM alembic_version") == [(kepala_revisi(),)], skema
        await jalankan_alembic(command.downgrade, cfg, "base")
        assert await baca(engine, "SELECT version_num FROM alembic_version") == [], skema


def test_alembic_menolak_url_non_postgres_dari_setelan_dengan_satu_pesan(
        cfg: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("alembic.config")
    from alembic import command

    from app.config import Settings

    def pengganti(kelas: type[Settings], env_file: Any = None) -> Settings:
        return replace(cfg, database_url="sqlite:///rahasia.db", db_dikonfigurasi=True)

    monkeypatch.setattr(Settings, "dari_lingkungan", classmethod(pengganti))
    with pytest.raises(SystemExit) as e:
        command.upgrade(konfigurasi(None), "head")
    assert "PostgreSQL" in str(e.value) and "rahasia" not in str(e.value)


# ------------------------------------------------------------------ aplikasi di atas skema hasil migrasi

async def test_seed_dan_batasan_unik_bekerja_di_atas_skema_hasil_migrasi(skema_migrasi: str, db: Any) -> None:
    """``muat_indikator`` memakai ``ON CONFLICT`` pada (periode, nomor, sub) dan satu-satunya periode aktif dijaga
    indeks unik parsial: keduanya hanya ada bila migrasi membuat indeksnya persis seperti model."""
    from sqlalchemy.exc import IntegrityError

    from app import iga
    from app.models import Indikator, Periode
    from app.seed import jalankan_seed
    from tests.fabrik import hitung

    pertama = await jalankan_seed(db, tahun=2026, sandi_operator=None)
    await db.commit()
    assert pertama.periode_baru and pertama.indikator == 40 and pertama.sandi_admin
    assert pertama.periode.pembagi_minimal == iga.PEMBAGI_MINIMAL

    kedua = await jalankan_seed(db, tahun=2026, sandi_operator=None)             # idempoten lewat ON CONFLICT
    await db.commit()
    assert not kedua.periode_baru and kedua.opd_baru == 0 and kedua.sandi_admin is None
    assert await hitung(db, Indikator) == 40 and await hitung(db, Periode) == 1

    for tahun, aktif in ((2027, True), (2026, False)):           # periode aktif kedua; tahun kembar
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(Periode(tahun=tahun, aktif=aktif))
                await db.flush()
    db.add(Periode(tahun=2028, aktif=False))                     # sesi tetap bisa dipakai sesudah penolakan
    await db.commit()
    assert await hitung(db, Periode) == 2


async def test_cli_menunjuk_ke_alembic_bila_skema_belum_ada_lalu_berjalan_sesudah_upgrade(
        skema_kosong: str, engine: Any, cfg: Any, capsys: pytest.CaptureFixture[str]) -> None:
    from alembic import command

    from app.db import buat_session_factory
    from tests.fabrik_cli import pabrik_jalan

    jalan = pabrik_jalan(buat_session_factory(engine), cfg, capsys)
    h = await jalan("seed", "--tanpa-operator")
    assert h.kode == 1 and "Skema basis data belum lengkap" in h.galat and "does not exist" in h.galat
    assert "uv run alembic upgrade head" in h.galat

    await jalankan_alembic(command.upgrade, konfigurasi(skema_kosong), "head")
    h = await jalan("seed", "--tanpa-operator")
    assert h.kode == 0, h.galat
    assert "40 baris indikator dimuat" in h.keluar
