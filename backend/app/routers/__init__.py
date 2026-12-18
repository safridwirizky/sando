"""Seluruh router API; dipasang di bawah awalan ``/api`` oleh app.main."""
from fastapi import APIRouter

from . import akun, auth, inovasi, kesehatan, referensi, spd, spd_opd, statistik

api_router = APIRouter()
for _router in (auth.router, referensi.router, akun.router, inovasi.router, spd.router,
                spd_opd.router, statistik.router, statistik.router_ekspor, kesehatan.router):
    api_router.include_router(_router)
