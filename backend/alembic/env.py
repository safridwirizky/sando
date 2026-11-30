"""Lingkungan Alembic (async, asyncpg).

Jalankan dari folder backend/:

    uv run alembic upgrade head
    uv run alembic revision --autogenerate -m "keterangan"

URL basis data dibaca dari app.config; untuk menimpanya (mis. di uji), isi
``sqlalchemy.url`` pada konfigurasi Alembic -- ingat menggandakan "%" menjadi "%%".
"""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config import Settings, normalkan_url_db
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    """URL dari ``sqlalchemy.url`` (bila diisi) atau pengaturan aplikasi. Keduanya melewati aturan
    normalisasi yang sama: SQLAlchemy 2.1 membaca ``postgresql://`` polos sebagai psycopg, yang tidak dipasang."""
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return normalkan_url_db(url)
    cfg = Settings.dari_lingkungan()
    if (salah_url := cfg.masalah_url_db()) is not None:
        raise SystemExit(f"Galat: {salah_url}")           # pesan tunggal, bukan traceback
    return cfg.database_url


def run_migrations_offline() -> None:
    """Hasilkan SQL tanpa koneksi (``alembic upgrade head --sql``)."""
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _jalankan(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _migrasi_async() -> None:
    bagian = config.get_section(config.config_ini_section, {})
    bagian["sqlalchemy.url"] = _url()
    mesin = async_engine_from_config(bagian, prefix="sqlalchemy.", poolclass=pool.NullPool)
    try:
        async with mesin.connect() as koneksi:
            await koneksi.run_sync(_jalankan)
    finally:
        await mesin.dispose()


def run_migrations_online() -> None:
    asyncio.run(_migrasi_async())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
