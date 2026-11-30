"""Mesin dan pabrik sesi basis data (SQLAlchemy async + asyncpg)."""
from uuid import uuid4

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import Settings


def buat_engine(cfg: Settings) -> AsyncEngine:
    """Satu engine per proses. ``pool_pre_ping`` membuang koneksi yang sudah diputus
    server (Postgres terkelola tier gratis suka tidur saat idle).

    ``cfg.db_pgbouncer``: untuk pooler mode transaksi (mis. endpoint ``-pooler`` Neon,
    PgBouncer). asyncpg memakai prepared statement bernama yang bentrok di pooler seperti
    itu, jadi cache-nya dimatikan dan namanya dibuat unik."""
    argumen: dict = {"pool_pre_ping": True, "pool_recycle": 1800,
                     "pool_size": cfg.db_pool_size, "max_overflow": cfg.db_max_overflow}
    url = make_url(cfg.database_url)
    if cfg.db_pgbouncer:
        url = url.update_query_dict({"prepared_statement_cache_size": "0"})
        argumen["connect_args"] = {
            "statement_cache_size": 0,
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
        }
    return create_async_engine(url, **argumen)


def buat_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """``expire_on_commit=False``: objek tetap bisa dibaca sesudah commit tanpa query
    ulang (yang di async akan gagal sebagai ``MissingGreenlet``)."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
