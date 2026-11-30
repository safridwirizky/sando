"""Seluruh router API; dipasang di bawah awalan ``/api`` oleh app.main."""
from fastapi import APIRouter

from . import akun, auth, inovasi, referensi, spd, statistik

api_router = APIRouter()
for _router in (auth.router, referensi.router, akun.router, inovasi.router, spd.router,
                statistik.router, statistik.router_ekspor):
    api_router.include_router(_router)
