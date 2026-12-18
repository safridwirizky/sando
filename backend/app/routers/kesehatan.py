"""Pemeriksaan hidup (liveness) untuk Docker, Render, dan pinger.

Sengaja tanpa login dan tanpa menyentuh basis data. Pinger tiap 10 menit (supaya layanan gratis tidak
tidur) tidak boleh ikut membangunkan PostgreSQL terkelola seperti Neon, yang tidur sendiri bila tidak
dipakai dan jatah jam komputasinya terbatas.
"""
from fastapi import APIRouter, Response

router = APIRouter(tags=["kesehatan"])


@router.get("/health", summary="Pemeriksaan hidup (tanpa login, tanpa basis data)")
@router.head("/health", include_in_schema=False)
async def health(response: Response) -> dict[str, str]:
    """Selama proses hidup dan menerima permintaan, jawabannya 200. HEAD ikut dilayani (tersembunyi dari
    OpenAPI, supaya ID operasinya tidak kembar) karena banyak layanan pemantau, mis. UptimeRobot, memakainya."""
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok"}
