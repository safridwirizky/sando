"""Fixture uji API (PostgreSQL sungguhan) -- lihat ``tests/conftest.py`` dan ``tests/fabrik.py``.

``dunia``: keadaan sesudah ``seed`` (OPD, periode aktif, katalog indikator). ``pihak``: operator
DINKES, operator DISTANPANGAN, dan verifikator BAPPERIDA yang sudah masuk. ``jalan``: menjalankan satu
perintah CLI (``app/cli.py``) terhadap basis data uji dan mengembalikan kode keluar serta keluarannya.
Tanpa ``TEST_DATABASE_URL`` uji yang memintanya dilewati (lewat fixture ``engine``).
"""
from typing import Any

import pytest

from tests.fabrik import Dunia, Pihak, siapkan_dunia, siapkan_pihak
from tests.fabrik_cli import Jalan, pabrik_jalan


@pytest.fixture
async def dunia(db: Any) -> Dunia:
    return await siapkan_dunia(db)


@pytest.fixture
async def pihak(db: Any, klien: Any, dunia: Dunia) -> Pihak:
    return await siapkan_pihak(db, klien, dunia)


@pytest.fixture
def jalan(session_factory: Any, cfg: Any, capsys: pytest.CaptureFixture[str]) -> Jalan:
    """``await jalan("pengguna-daftar", "--peran", "operator")``: satu perintah CLI terhadap basis data uji."""
    return pabrik_jalan(session_factory, cfg, capsys)
