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


def test_sql_offline_revisi_0003_memuat_perubahan_skema_dan_penomoran() -> None:
    pytest.importorskip("alembic.config")
    from alembic import command

    naik, turun = io.StringIO(), io.StringIO()
    command.upgrade(konfigurasi(URL_CONTOH, output_buffer=naik), "0002:0003", sql=True)
    command.downgrade(konfigurasi(URL_CONTOH, output_buffer=turun), "0003:0002", sql=True)
    sql_naik, sql_turun = naik.getvalue(), turun.getvalue()

    assert "ALTER TABLE periode DROP COLUMN pembagi_minimal;" in sql_naik
    assert "ALTER TABLE periode DROP COLUMN min_urusan_yandas;" in sql_naik
    assert "UPDATE indikator SET nomor = nomor + 100, aktif = false WHERE aspek = 'spd'" in sql_naik
    assert "UPDATE indikator SET nomor = nomor - 15 WHERE aspek = 'sid' AND nomor BETWEEN 16 AND 35" in sql_naik
    assert "ALTER TABLE nilai_spd ADD COLUMN opd_id BIGINT" in sql_naik
    assert "CHECK (pilihan BETWEEN 0 AND 4)" in sql_naik
    assert "CREATE TABLE" not in sql_naik and "DROP TABLE" not in sql_naik        # data lama tidak dihapus
    assert "DELETE FROM" not in sql_naik

    assert "DELETE FROM nilai_spd WHERE opd_id IS NOT NULL" in sql_turun        # satu-satunya yang hilang saat turun
    assert "UPDATE indikator SET nomor = nomor + 15 WHERE aspek = 'sid' AND nomor BETWEEN 1 AND 20" in sql_turun
    assert "CHECK (pilihan BETWEEN 0 AND 3)" in sql_turun
    assert "ALTER TABLE periode ADD COLUMN pembagi_minimal SMALLINT DEFAULT 14 NOT NULL" in sql_turun
    assert "DROP TABLE" not in sql_turun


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


# ------------------------------------------------------------------ revisi 0003 dan 0004: IIPD berdampingan dengan IID

# Indikator SPD pemda (15 nomor, 20 baris; lima nomor punya sub-butir a dan b): strukturnya sama dengan katalog
# ``app/iga.py`` supaya ``indikator-muat`` mencocokkan barisnya (diuji di ``test_katalog_dimuat_...`` di bawah).
SPD_LAMA = [(1, ""), (2, "a"), (2, "b"), (3, ""), (4, ""), (5, "a"), (5, "b"), (6, ""), (7, ""), (8, ""), (9, ""),
            (10, "a"), (10, "b"), (11, "a"), (11, "b"), (12, ""), (13, "a"), (13, "b"), (14, ""), (15, "")]
PARAMETER_IID_PER_TAHUN = [(2020, 10, 3), (2025, 10, 3), (2026, 12, 5), (2027, 14, 6), (2028, 16, 6), (2030, 18, 6)]


async def isi_data_pedoman_iga(engine: Any) -> None:
    """Isi basis data berskema revisi 0002 seperti yang dipakai sebelum juknis IIPD: satu periode berpembagi 16
    dan 5 urusan, 20 baris SPD tingkat daerah (nilai 0-3) dan SID bernomor 16-35, dua nilai SPD berikut satu berkas,
    serta satu inovasi dengan dua nilai SID."""
    from sqlalchemy import text

    insert_indikator = text(
        "INSERT INTO indikator (periode_id, aspek, nomor, sub, variabel, nama, bobot, parameter_1, parameter_2, "
        "parameter_3) VALUES (1, :aspek, :nomor, :sub, 'Variabel lama', :nama, :bobot, 'a', 'b', 'c')")
    async with engine.begin() as sambungan:
        await sambungan.execute(text(
            "INSERT INTO opd (kode, nama) VALUES ('DINKES', 'Dinas Kesehatan'), ('DISDIK', 'Dinas Pendidikan')"))
        await sambungan.execute(text(
            "INSERT INTO periode (tahun, aktif, pembagi_minimal, min_urusan_yandas) VALUES (2026, true, 16, 5)"))
        await sambungan.execute(insert_indikator, [
            {"aspek": "spd", "nomor": n, "sub": sub, "nama": f"SPD lama {n}{sub}", "bobot": 3} for n, sub in SPD_LAMA])
        await sambungan.execute(insert_indikator, [
            {"aspek": "sid", "nomor": n, "sub": "", "nama": f"SID lama {n}", "bobot": 2} for n in range(16, 36)])
        await sambungan.execute(text(
            "INSERT INTO nilai_spd (periode_id, indikator_id, pilihan, tautan) VALUES "
            "(1, (SELECT id FROM indikator WHERE aspek = 'spd' AND nomor = 1), 3, 'http://x'), "
            "(1, (SELECT id FROM indikator WHERE aspek = 'spd' AND nomor = 2 AND sub = 'a'), 2, '')"))
        await sambungan.execute(text(
            "INSERT INTO berkas_spd (nilai_id, berkas, nama_asli) VALUES (1, 'spd/2026/a.pdf', 'a.pdf')"))
        await sambungan.execute(text("INSERT INTO inovasi (periode_id, opd_id, nama) VALUES (1, 1, 'Inovasi A')"))
        await sambungan.execute(text(
            "INSERT INTO nilai_sid (inovasi_id, indikator_id, pilihan) VALUES "
            "(1, (SELECT id FROM indikator WHERE aspek = 'sid' AND nomor = 16), 3), "
            "(1, (SELECT id FROM indikator WHERE aspek = 'sid' AND nomor = 35), 2)"))


async def isi_pengguna_dan_periode_lain(engine: Any) -> None:
    """Akun dan periode yang sudah ada di skema 0002: operator bersandi lokal (akun resmi OPD), operator yang
    ditautkan ke Esa Office, admin, dan verifikator; serta periode lain untuk menguji parameter IID menurut tahun."""
    from sqlalchemy import text

    async with engine.begin() as sambungan:
        await sambungan.execute(text(
            "INSERT INTO pengguna (username, password_hash, peran, opd_id, identity_provider, external_subject) VALUES "
            "('op_lokal', 'hash', 'operator', 1, '', ''), "
            "('op_esa', NULL, 'operator', 2, 'esa-office', 'sub-esa'), "
            "('adm', 'hash', 'admin', NULL, '', ''), "
            "('vrf', 'hash', 'verifikator', NULL, '', '')"))
        await sambungan.execute(text(
            "INSERT INTO periode (tahun, aktif) VALUES (2020, false), (2025, false), (2027, false), "
            "(2028, false), (2030, false)"))


async def isi_spd_perangkat_daerah_sesudah_0003(engine: Any) -> None:
    """Keadaan sesudah 0003 dipakai: ``indikator-muat`` menambah enam indikator 'spd' baru (nomor 1-6, uraian skor
    0-4), dua Perangkat Daerah mengisi nilai (satu ber-berkas bukti) -- sebelum 0004 menamai ulang aspeknya."""
    from sqlalchemy import text

    async with engine.begin() as sambungan:
        await sambungan.execute(text(
            "INSERT INTO indikator (periode_id, aspek, nomor, sub, variabel, nama, bobot, parameter_0, parameter_1, "
            "parameter_2, parameter_3, parameter_4) VALUES (1, 'spd', :nomor, '', 'Ekosistem', :nama, 1, "
            "'n0', 'n1', 'n2', 'n3', 'n4')"), [{"nomor": n, "nama": f"SPD baru {n}"} for n in range(1, 7)])
        satu = "(SELECT id FROM indikator WHERE aspek = 'spd' AND nomor = 1 AND nama = 'SPD baru 1')"
        await sambungan.execute(text(
            "INSERT INTO nilai_spd (periode_id, opd_id, indikator_id, pilihan, tautan, verifikasi) VALUES "
            f"(1, 1, {satu}, 4, 'http://pd1', 'diterima'), (1, 2, {satu}, 2, '', 'menunggu')"))
        await sambungan.execute(text(
            "INSERT INTO berkas_spd (nilai_id, berkas, nama_asli) VALUES "
            "((SELECT id FROM nilai_spd WHERE opd_id = 1), 'spd-opd/2026/DINKES/b.pdf', 'b.pdf')"))


async def potret_data(engine: Any) -> dict[str, list[tuple[Any, ...]]]:
    """Isi tabel yang disentuh revisi 0003 dan 0004 (kecuali kolom parameter IID periode, yang memang kembali ke
    bawaan/menurut tahun, dan kolom ``is_admin_opd``)."""
    kueri = {
        "periode": "SELECT id, tahun, aktif FROM periode ORDER BY id",
        "indikator": "SELECT id, aspek, nomor, sub, nama, bobot, aktif FROM indikator ORDER BY id",
        "nilai_spd": "SELECT id, periode_id, indikator_id, pilihan, tautan FROM nilai_spd ORDER BY id",
        "berkas_spd": "SELECT id, nilai_id, berkas, nama_asli FROM berkas_spd ORDER BY id",
        "inovasi": "SELECT id, periode_id, opd_id, nama FROM inovasi ORDER BY id",
        "nilai_sid": "SELECT id, inovasi_id, indikator_id, pilihan FROM nilai_sid ORDER BY id",
        "pengguna": "SELECT id, username, peran, opd_id, external_subject FROM pengguna ORDER BY id",
    }
    return {nama: await baca(engine, sql) for nama, sql in kueri.items()}


@pytest.fixture
async def alembic_bertahap(skema_kosong: str, engine: Any) -> Callable[..., Any]:
    """``await alembic(command.upgrade, "0002")``: seperti ``jalankan_alembic`` tetapi sambungan kolam dibuang
    sesudahnya, karena asyncpg menyimpan rencana kueri yang tak sah lagi sesudah DDL."""
    cfg = konfigurasi(skema_kosong)

    async def alembic(perintah: Callable[..., Any], tujuan: str) -> None:
        try:
            await jalankan_alembic(perintah, cfg, tujuan)
        finally:
            await engine.dispose()

    return alembic


def test_sql_offline_revisi_0004_memuat_perubahan_skema_penomoran_dan_admin_opd() -> None:
    pytest.importorskip("alembic.config")
    from alembic import command

    naik, turun = io.StringIO(), io.StringIO()
    command.upgrade(konfigurasi(URL_CONTOH, output_buffer=naik), "0003:0004", sql=True)
    command.downgrade(konfigurasi(URL_CONTOH, output_buffer=turun), "0004:0003", sql=True)
    sql_naik, sql_turun = naik.getvalue(), turun.getvalue()

    assert "ALTER TABLE indikator ALTER COLUMN aspek TYPE VARCHAR(8);" in sql_naik
    assert "CHECK (aspek IN ('spd', 'spd_pd', 'sid'))" in sql_naik
    assert "UPDATE indikator SET aspek = 'spd_pd' WHERE aspek = 'spd' AND nomor <= 100;" in sql_naik
    assert "UPDATE indikator SET nomor = nomor - 100, aktif = true WHERE aspek = 'spd' AND nomor > 100;" in sql_naik
    assert sql_naik.index("SET aspek = 'spd_pd'") < sql_naik.index("SET nomor = nomor - 100")   # urutan: cegah bentrok
    assert re.search(r"CREATE UNIQUE INDEX uq_nilai_spd_kabupaten ON nilai_spd \(periode_id, indikator_id\) "
                     r"WHERE opd_id IS NULL;", sql_naik)
    assert "ALTER TABLE periode ADD COLUMN pembagi_minimal SMALLINT DEFAULT 14 NOT NULL;" in sql_naik
    assert "ALTER TABLE periode ADD COLUMN min_urusan_yandas SMALLINT DEFAULT 6 NOT NULL;" in sql_naik
    for tahun, pembagi, urusan in (("tahun <= 2025", 10, 3), ("tahun = 2026", 12, 5), ("tahun = 2027", 14, 6),
                                   ("tahun = 2028", 16, 6), ("tahun >= 2029", 18, 6)):
        assert f"UPDATE periode SET pembagi_minimal = {pembagi}, min_urusan_yandas = {urusan} WHERE {tahun};" in sql_naik
    assert "ALTER TABLE pengguna ADD COLUMN is_admin_opd BOOLEAN DEFAULT false NOT NULL;" in sql_naik
    assert "UPDATE pengguna SET is_admin_opd = true WHERE peran = 'operator' AND external_subject = '';" in sql_naik
    for sql in (sql_naik, sql_turun):                                       # tak satu pun data atau tabel dihapus
        assert "DELETE FROM" not in sql and "DROP TABLE" not in sql and "CREATE TABLE" not in sql

    assert "ALTER TABLE pengguna DROP COLUMN is_admin_opd;" in sql_turun
    assert "ALTER TABLE periode DROP COLUMN pembagi_minimal;" in sql_turun
    assert "DROP INDEX uq_nilai_spd_kabupaten;" in sql_turun
    assert "UPDATE indikator SET nomor = nomor + 100, aktif = false WHERE aspek = 'spd';" in sql_turun
    assert "UPDATE indikator SET aspek = 'spd' WHERE aspek = 'spd_pd';" in sql_turun
    assert sql_turun.index("nomor = nomor + 100") < sql_turun.index("SET aspek = 'spd'")      # urutan: cegah bentrok
    assert "ALTER TABLE indikator ALTER COLUMN aspek TYPE VARCHAR(3);" in sql_turun
    assert "CHECK (aspek IN ('spd', 'sid'))" in sql_turun


async def test_revisi_0003_beralih_ke_aturan_iipd_tanpa_kehilangan_data_lama_dan_bisa_pulang_pergi(
        alembic_bertahap: Callable[..., Any], engine: Any) -> None:
    """Basis data berisi data Pedoman IGA: naik ke 0003 memakai aturan IIPD tetapi SPD lama dan semua nilai SID
    tetap (SPD lama dinonaktifkan dan dinomori 101+, SID 16-35 menjadi 1-20 pada baris yang sama); turun kembali
    memulihkan isi lama persis -- yang hilang hanya nilai SPD per Perangkat Daerah, yang tak punya tempat di skema lama.
    (Skema 0003 sengaja berbeda dari model: 0004 menyusulnya, jadi di sini tak dibandingkan dengan model.)"""
    from alembic import command
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    await alembic_bertahap(command.upgrade, "0002")
    skema_0002 = await potret(engine)
    await isi_data_pedoman_iga(engine)
    data_0002 = await potret_data(engine)
    assert len(data_0002["indikator"]) == 40

    await alembic_bertahap(command.upgrade, "0003")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0003",)]
    skema_0003 = await potret(engine)
    assert skema_0003 != skema_0002

    # periode: aturan pembagi minimal dan urusan wajib tak ada lagi, barisnya tetap
    kolom_periode = {b[0] for b in await baca(engine, (
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'periode'"))}
    assert not {"pembagi_minimal", "min_urusan_yandas"} & kolom_periode
    assert await baca(engine, "SELECT tahun, aktif FROM periode") == [(2026, True)]

    # indikator: SPD lama diarsipkan (nonaktif, 101-115), SID 16-35 menjadi 1-20 pada baris yang sama (id tetap)
    assert await baca(engine, "SELECT min(nomor), max(nomor), count(*), bool_or(aktif) FROM indikator "
                              "WHERE aspek = 'spd'") == [(101, 115, 20, False)]
    assert await baca(engine, "SELECT min(nomor), max(nomor), count(*), bool_and(aktif) FROM indikator "
                              "WHERE aspek = 'sid'") == [(1, 20, 20, True)]
    assert [b[0] for b in await baca(engine, "SELECT id FROM indikator ORDER BY id")] == [
        d[0] for d in data_0002["indikator"]]                                         # tidak ada baris yang lahir/hilang
    assert await baca(engine, "SELECT n.pilihan, i.nomor, i.nama FROM nilai_sid n JOIN indikator i "
                              "ON i.id = n.indikator_id ORDER BY n.id") == [(3, 1, "SID lama 16"), (2, 20, "SID lama 35")]

    # nilai SPD lama tetap ada tanpa Perangkat Daerah (menunggu), berikut berkasnya
    assert await baca(engine, "SELECT pilihan, tautan, opd_id, verifikasi, catatan_verifikator FROM nilai_spd "
                              "ORDER BY id") == [(3, "http://x", None, "menunggu", ""), (2, "", None, "menunggu", "")]
    assert await baca(engine, "SELECT nama_asli FROM berkas_spd") == [("a.pdf",)]
    assert await baca(engine, "SELECT nama FROM inovasi") == [("Inovasi A",)]

    # kunci unik kini per aspek: SPD baru bernomor 1 hidup berdampingan dengan SID nomor 1 dan SPD lama (101)
    async with engine.begin() as sambungan:
        await sambungan.execute(text(
            "INSERT INTO indikator (periode_id, aspek, nomor, sub, variabel, nama, bobot, parameter_0, parameter_1, "
            "parameter_2, parameter_3, parameter_4) VALUES (1, 'spd', 1, '', 'Ekosistem', 'SPD baru', 1, "
            "'n0', 'n1', 'n2', 'n3', 'n4')"))
    baru = (await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd' AND nomor = 1"))[0][0]
    with pytest.raises(IntegrityError):                                           # nomor yang sama pada aspek yang sama
        async with engine.begin() as sambungan:
            await sambungan.execute(text(
                "INSERT INTO indikator (periode_id, aspek, nomor, sub, variabel, nama, bobot, parameter_1, "
                "parameter_2, parameter_3) VALUES (1, 'spd', 1, '', 'V', 'kembar', 1, 'a', 'b', 'c')"))

    # nilai SPD per Perangkat Daerah: skala 0-4, satu baris per (periode, OPD, indikator), keputusan terbatas
    isi = "INSERT INTO nilai_spd (periode_id, opd_id, indikator_id, pilihan{kolom}) VALUES (1, :opd, :ind, :pilihan{nilai})"
    async with engine.begin() as sambungan:
        await sambungan.execute(text(isi.format(kolom="", nilai="")), {"opd": 1, "ind": baru, "pilihan": 4})
    ditolak = [(1, 3, False), (2, 5, False), (2, -1, False), (2, 1, True)]    # kembar, di atas 4, di bawah 0, keputusan asing
    for opd, pilihan, keputusan_asing in ditolak:
        kolom, nilai = (", verifikasi", ", 'mungkin'") if keputusan_asing else ("", "")
        with pytest.raises(IntegrityError):
            async with engine.begin() as sambungan:
                await sambungan.execute(text(isi.format(kolom=kolom, nilai=nilai)),
                                        {"opd": opd, "ind": baru, "pilihan": pilihan})
    async with engine.begin() as sambungan:                       # OPD lain, indikator sama: boleh
        await sambungan.execute(text(isi.format(kolom="", nilai="")), {"opd": 2, "ind": baru, "pilihan": 0})
    assert await baca(engine, "SELECT count(*) FROM nilai_spd WHERE opd_id IS NOT NULL") == [(2,)]
    assert await baca(engine, "SELECT count(*) FROM nilai_spd WHERE opd_id IS NULL") == [(2,)]        # yang lama utuh

    # turun: isi Pedoman IGA kembali persis; hanya nilai per Perangkat Daerah dan indikator SPD baru yang hilang
    await alembic_bertahap(command.downgrade, "0002")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0002",)]
    assert await potret(engine) == skema_0002
    assert await potret_data(engine) == data_0002
    assert await baca(engine, "SELECT pembagi_minimal, min_urusan_yandas FROM periode") == [(14, 6)]   # kembali ke bawaan

    await alembic_bertahap(command.upgrade, "0003")                # dan naik lagi menghasilkan skema yang sama
    assert await potret(engine) == skema_0003


async def test_revisi_0004_dari_0003_yang_katalog_iipd_nya_sudah_dimuat_lalu_pulang_pergi(
        alembic_bertahap: Callable[..., Any], engine: Any) -> None:
    """Keadaan nyata sesudah paket juknis IIPD dipakai: 0003 sudah naik, ``indikator-muat`` sudah menambah enam
    indikator 'spd' baru dan dua Perangkat Daerah sudah mengisinya. Naik ke 0004: enam indikator itu menjadi
    'spd_pd' (id tetap, nilai dan berkasnya ikut), lima belas butir SPD pemda yang diarsipkan kembali aktif bernomor
    1-15 beserta nilai dan berkasnya, parameter IID periode menurut tahun, dan operator bersandi lokal menjadi
    Admin OPD. Turun kembali memulihkan keadaan 0003 persis (skema dan isi)."""
    from alembic import command
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError, IntegrityError

    await alembic_bertahap(command.upgrade, "0002")
    await isi_data_pedoman_iga(engine)
    await isi_pengguna_dan_periode_lain(engine)
    await alembic_bertahap(command.upgrade, "0003")
    await isi_spd_perangkat_daerah_sesudah_0003(engine)
    skema_0003, data_0003 = await potret(engine), await potret_data(engine)
    nilai_0003 = await baca(engine, "SELECT id, periode_id, opd_id, indikator_id, pilihan, tautan, verifikasi "
                                    "FROM nilai_spd ORDER BY id")
    id_spd_baru = await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd' AND nomor <= 6 ORDER BY nomor")
    assert len(id_spd_baru) == 6 and len(nilai_0003) == 4

    await alembic_bertahap(command.upgrade, "0004")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0004",)]
    assert await selisih_dengan_model(engine) == [], "skema hasil 0004 berbeda dari model"

    # indikator: enam butir perangkat daerah dinamai ulang (id tetap); lima belas butir pemda (20 baris) kembali
    assert await baca(engine, "SELECT aspek, count(*), min(nomor), max(nomor), bool_and(aktif) FROM indikator "
                              "GROUP BY aspek ORDER BY aspek") == [
        ("sid", 20, 1, 20, True), ("spd", 20, 1, 15, True), ("spd_pd", 6, 1, 6, True)]
    assert await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd_pd' ORDER BY nomor") == id_spd_baru
    assert [b[0] for b in await baca(engine, "SELECT id FROM indikator ORDER BY id")] == [
        d[0] for d in data_0003["indikator"]]                                          # tak ada baris yang lahir/hilang
    assert await baca(engine, "SELECT nama FROM indikator WHERE aspek = 'spd' AND nomor = 2 AND sub = 'b'") == [
        ("SPD lama 2b",)]                                                              # teks lama utuh (menunggu muat)

    # nilai: semua utuh dan menunjuk indikator yang benar menurut aspeknya
    assert await baca(engine, "SELECT id, periode_id, opd_id, indikator_id, pilihan, tautan, verifikasi "
                              "FROM nilai_spd ORDER BY id") == nilai_0003
    assert await baca(engine, "SELECT i.aspek, i.nomor, n.pilihan FROM nilai_spd n JOIN indikator i "
                              "ON i.id = n.indikator_id WHERE n.opd_id IS NULL ORDER BY n.id") == [
        ("spd", 1, 3), ("spd", 2, 2)]                                                  # isian kabupaten (IID)
    assert await baca(engine, "SELECT i.aspek, i.nomor, n.pilihan, n.opd_id FROM nilai_spd n JOIN indikator i "
                              "ON i.id = n.indikator_id WHERE n.opd_id IS NOT NULL ORDER BY n.id") == [
        ("spd_pd", 1, 4, 1), ("spd_pd", 1, 2, 2)]                                      # isian Perangkat Daerah (IIPD)
    assert await baca(engine, "SELECT nama_asli FROM berkas_spd ORDER BY id") == [("a.pdf",), ("b.pdf",)]

    # parameter IID periode menurut tahun; operator bersandi lokal menjadi Admin OPD, yang lain tidak
    assert await baca(engine, "SELECT tahun, pembagi_minimal, min_urusan_yandas FROM periode ORDER BY tahun") == \
        PARAMETER_IID_PER_TAHUN
    assert await baca(engine, "SELECT username, is_admin_opd FROM pengguna ORDER BY username") == [
        ("adm", False), ("op_esa", False), ("op_lokal", True), ("vrf", False)]

    # indeks unik parsial: satu isian kabupaten per (periode, indikator); batasan aspek mengenal 'spd_pd'
    pemda_1 = (await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd' AND nomor = 1"))[0][0]
    with pytest.raises(IntegrityError):
        async with engine.begin() as sambungan:
            await sambungan.execute(text("INSERT INTO nilai_spd (periode_id, indikator_id, pilihan) "
                                         "VALUES (1, :ind, 1)"), {"ind": pemda_1})
    async with engine.begin() as sambungan:                         # isian OPD pada indikator yang sama tidak bentrok
        await sambungan.execute(text("INSERT INTO nilai_spd (periode_id, opd_id, indikator_id, pilihan) "
                                     "VALUES (1, 1, :ind, 1)"), {"ind": pemda_1})
    isi_indikator = ("INSERT INTO indikator (periode_id, aspek, nomor, sub, variabel, nama, bobot, parameter_1, "
                     "parameter_2, parameter_3) VALUES (1, :aspek, 7, '', 'V', 'N', 1, 'a', 'b', 'c')")
    async with engine.begin() as sambungan:
        await sambungan.execute(text(isi_indikator), {"aspek": "spd_pd"})
    with pytest.raises(IntegrityError, match="ck_indikator_aspek"):                       # kode aspek tak dikenal
        async with engine.begin() as sambungan:
            await sambungan.execute(text(isi_indikator), {"aspek": "xyz"})
    with pytest.raises(DBAPIError, match=r"character varying\(8\)"):                       # lebih panjang dari kolom
        async with engine.begin() as sambungan:
            await sambungan.execute(text(isi_indikator), {"aspek": "spd_pd_xx"})
    async with engine.begin() as sambungan:                         # bersihkan yang ditambahkan uji ini
        await sambungan.execute(text("DELETE FROM nilai_spd WHERE opd_id = 1 AND indikator_id = :ind"), {"ind": pemda_1})
        await sambungan.execute(text("DELETE FROM indikator WHERE aspek = 'spd_pd' AND nomor = 7"))

    # turun ke 0003: keadaan semula persis
    await alembic_bertahap(command.downgrade, "0003")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0003",)]
    assert await potret(engine) == skema_0003
    assert await potret_data(engine) == data_0003
    assert await baca(engine, "SELECT id, periode_id, opd_id, indikator_id, pilihan, tautan, verifikasi "
                              "FROM nilai_spd ORDER BY id") == nilai_0003
    assert await baca(engine, "SELECT min(nomor), max(nomor), count(*), bool_or(aktif) FROM indikator "
                              "WHERE aspek = 'spd' AND nomor > 100") == [(101, 115, 20, False)]
    assert await baca(engine, "SELECT count(*) FROM indikator WHERE aspek = 'spd' AND nomor <= 6") == [(6,)]

    await alembic_bertahap(command.upgrade, "head")                # dan naik lagi menghasilkan skema = model
    assert await selisih_dengan_model(engine) == []


async def test_revisi_0003_dan_0004_sekaligus_dari_0002_membiarkan_spd_pemda_dan_menomori_ulang_sid(
        alembic_bertahap: Callable[..., Any], engine: Any) -> None:
    """``alembic upgrade head`` dari skema Pedoman IGA (jalur pengguna yang belum pernah menjalankan 0003): SPD pemda
    -- nomor, status aktif, nilai, dan berkasnya -- tidak berubah; SID dinomori ulang 1-20; belum ada 'spd_pd' (dimuat
    ``indikator-muat``); operator bersandi lokal menjadi Admin OPD. Turun penuh ke 0002 memulihkan isi lama persis."""
    from alembic import command

    await alembic_bertahap(command.upgrade, "0002")
    skema_0002 = await potret(engine)
    await isi_data_pedoman_iga(engine)
    await isi_pengguna_dan_periode_lain(engine)
    data_0002 = await potret_data(engine)

    await alembic_bertahap(command.upgrade, "head")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [(kepala_revisi(),)]
    assert await selisih_dengan_model(engine) == [], "skema hasil migrasi berbeda dari model"
    assert await baca(engine, "SELECT aspek, count(*), min(nomor), max(nomor), bool_and(aktif) FROM indikator "
                              "GROUP BY aspek ORDER BY aspek") == [("sid", 20, 1, 20, True), ("spd", 20, 1, 15, True)]
    assert await baca(engine, "SELECT i.nomor, i.sub, n.pilihan, n.opd_id, n.verifikasi FROM nilai_spd n "
                              "JOIN indikator i ON i.id = n.indikator_id ORDER BY n.id") == [
        (1, "", 3, None, "menunggu"), (2, "a", 2, None, "menunggu")]
    assert await baca(engine, "SELECT nama_asli FROM berkas_spd") == [("a.pdf",)]
    assert await baca(engine, "SELECT n.pilihan, i.nomor FROM nilai_sid n JOIN indikator i ON i.id = n.indikator_id "
                              "ORDER BY n.id") == [(3, 1), (2, 20)]
    assert await baca(engine, "SELECT tahun, pembagi_minimal, min_urusan_yandas FROM periode ORDER BY tahun") == \
        PARAMETER_IID_PER_TAHUN
    assert await baca(engine, "SELECT username FROM pengguna WHERE is_admin_opd") == [("op_lokal",)]

    await alembic_bertahap(command.downgrade, "0002")
    assert await baca(engine, "SELECT version_num FROM alembic_version") == [("0002",)]
    assert await potret(engine) == skema_0002
    assert await potret_data(engine) == data_0002


async def test_katalog_dimuat_di_atas_hasil_migrasi_dari_data_lama(
        alembic_bertahap: Callable[..., Any], engine: Any, db: Any) -> None:
    """``indikator-muat`` sesudah migrasi: baris SPD pemda dan SID dicocokkan lewat (aspek, nomor, sub) dan diperbarui
    di baris yang sama (nilai dan berkasnya tetap menempel), enam SPD perangkat daerah ditambahkan, dan hasilnya tepat
    satu katalog utuh (46 baris, tanpa sisa)."""
    from alembic import command

    from app import iga
    from app.models import Periode
    from app.seed import muat_indikator
    from tests.fabrik import ambil

    assert SPD_LAMA == [(n, sub) for n, sub, *_ in iga.SPD]        # struktur uji = struktur katalog

    await alembic_bertahap(command.upgrade, "0002")
    await isi_data_pedoman_iga(engine)
    await alembic_bertahap(command.upgrade, "head")
    id_sid = await baca(engine, "SELECT id FROM indikator WHERE aspek = 'sid' ORDER BY nomor")
    id_spd = await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd' ORDER BY nomor, sub")

    periode = await ambil(db, Periode, Periode.tahun == 2026)
    assert await muat_indikator(db, periode) == 46
    await db.commit()

    assert await baca(engine, "SELECT aspek, count(*) FROM indikator WHERE aktif GROUP BY aspek ORDER BY aspek") == [
        ("sid", 20), ("spd", 20), ("spd_pd", 6)]
    assert await baca(engine, "SELECT count(*) FROM indikator") == [(46,)]                   # tak ada baris sisa/ganda
    assert await baca(engine, "SELECT id FROM indikator WHERE aspek = 'sid' ORDER BY nomor") == id_sid
    assert await baca(engine, "SELECT id FROM indikator WHERE aspek = 'spd' ORDER BY nomor, sub") == id_spd
    assert await baca(engine, "SELECT n.pilihan, i.nomor, i.nama FROM nilai_sid n JOIN indikator i "
                              "ON i.id = n.indikator_id ORDER BY n.id") == [
        (3, 1, "Regulasi Inovasi Daerah"), (2, 20, "Video inovasi daerah")]
    nama_spd_1 = (await baca(engine, "SELECT nama FROM indikator WHERE aspek = 'spd' AND nomor = 1"))[0][0]
    assert nama_spd_1 == iga.SPD[0][3] != "SPD lama 1"                                     # teks katalog menggantikan
    assert await baca(engine, "SELECT n.pilihan, i.aspek, i.nomor FROM nilai_spd n JOIN indikator i "
                              "ON i.id = n.indikator_id ORDER BY n.id") == [(3, "spd", 1), (2, "spd", 2)]
    assert await baca(engine, "SELECT count(*) FROM indikator WHERE aspek = 'spd_pd' AND nomor <= 6 "
                              "AND parameter_0 <> '' AND parameter_4 <> ''") == [(6,)]


# ------------------------------------------------------------------ aplikasi di atas skema hasil migrasi

async def test_seed_dan_batasan_unik_bekerja_di_atas_skema_hasil_migrasi(skema_migrasi: str, db: Any) -> None:
    """``muat_indikator`` memakai ``ON CONFLICT`` pada (periode, aspek, nomor, sub) dan satu-satunya periode aktif
    dijaga indeks unik parsial: keduanya hanya ada bila migrasi membuat indeksnya persis seperti model."""
    from sqlalchemy.exc import IntegrityError

    from app.models import Indikator, Periode
    from app.seed import jalankan_seed
    from tests.fabrik import hitung

    pertama = await jalankan_seed(db, tahun=2026, sandi_operator=None)
    await db.commit()
    assert pertama.periode_baru and pertama.indikator == 46 and pertama.sandi_admin

    kedua = await jalankan_seed(db, tahun=2026, sandi_operator=None)             # idempoten lewat ON CONFLICT
    await db.commit()
    assert not kedua.periode_baru and kedua.opd_baru == 0 and kedua.sandi_admin is None
    assert await hitung(db, Indikator) == 46 and await hitung(db, Periode) == 1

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
    assert "46 baris indikator dimuat" in h.keluar
