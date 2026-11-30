"""Pembantu uji SSO Esa Office: peran browser (mulai -> Esa Office -> callback -> tukar tiket).

``Browser`` memerankan browser pegawai di depan SANDO dan Esa Office tiruan (``tests/idp_palsu.py``):
satu klien HTTP (satu cookie jar), tanpa jaringan. Setiap balasan SANDO yang diterimanya dicatat di
``Jejak`` supaya uji bisa memeriksa bahwa tidak ada rahasia yang bocor.
"""
from typing import Any
from urllib.parse import parse_qs, urlsplit

from tests.idp_palsu import IdP, s256, verifier_baru

FRONTEND = "http://localhost:5173/"

Fragmen = dict[str, list[str]]


class Jejak:
    """Semua balasan SANDO yang diterima browser."""

    def __init__(self) -> None:
        self.balasan: list[str] = []      # kepala + badan, apa adanya
        self.lokasi: list[str] = []       # semua alamat pengalihan (kepala Location)
        self.token: list[str] = []        # semua JWT SANDO yang pernah diterbitkan

    def catat(self, r: Any) -> Any:
        self.balasan.append(str(dict(r.headers.items())) + "\n" + r.text)
        lokasi = r.headers.get("location")
        if lokasi:
            self.lokasi.append(lokasi)
        if r.headers.get("content-type", "").startswith("application/json"):
            isi = r.json()
            if isinstance(isi, dict) and isi.get("akses"):
                self.token.append(isi["akses"])
        return r


def galat(frag: Fragmen) -> str | None:
    """Kode galat (``esa_galat``) pada fragmen alamat tujuan, atau None."""
    nilai = frag.get("esa_galat")
    return nilai[0] if nilai else None


class Browser:
    def __init__(self, klien: Any, idp: IdP, jejak: Jejak | None = None) -> None:
        self.klien = klien
        self.idp = idp
        self.jejak = jejak or Jejak()

    async def get(self, path: str, **param: Any) -> Any:
        return self.jejak.catat(await self.klien.get(path, params=param or None))

    async def kirim(self, path: str, isi: Any, token: str | None = None) -> Any:
        kepala = {"Authorization": f"Bearer {token}"} if token else {}
        return self.jejak.catat(await self.klien.post(path, json=isi, headers=kepala))

    async def alur(self, sub: str | None, *, verifier: str | None = None,
                   ulang: bool = False) -> tuple[Any, str, Fragmen]:
        """Satu login dari sisi browser: /mulai -> /authorize di Esa Office -> /callback.

        ``sub`` None = pengguna membatalkan di Esa Office. Mengembalikan (balasan callback,
        verifier, fragmen alamat tujuan)."""
        self.idp.masuk_sebagai = sub
        verifier = verifier or verifier_baru()
        param = {"tantangan": s256(verifier)}
        if ulang:
            param["ulang"] = "1"
        mulai = await self.get("/api/auth/esa/mulai", **param)
        assert mulai.status_code == 302, (mulai.status_code, mulai.text[:200])
        dari_esa = self.idp.browser_ke(mulai.headers["location"])
        assert dari_esa.status == 302, dari_esa.status
        balik = {k: v[-1] for k, v in
                 parse_qs(urlsplit(dari_esa.header["Location"]).query, keep_blank_values=True).items()}
        callback = await self.get("/api/auth/esa/callback", **balik)
        return callback, verifier, parse_qs(urlsplit(callback.headers["location"]).fragment)

    async def tukar(self, tiket: str, verifier: str) -> Any:
        return await self.kirim("/api/auth/esa/tukar", {"tiket": tiket, "verifier": verifier})

    async def masuk_penuh(self, sub: str) -> tuple[str | None, Fragmen]:
        """Login lengkap sampai JWT SANDO: (JWT atau None bila ditolak, fragmen dari callback)."""
        _, verifier, frag = await self.alur(sub)
        if "esa_tiket" not in frag:
            return None, frag
        r = await self.tukar(frag["esa_tiket"][0], verifier)
        return (r.json().get("akses") if r.status_code == 200 else None), frag

    async def profil(self, token: str) -> dict[str, Any]:
        r = self.jejak.catat(await self.klien.get("/api/auth/saya", headers={"Authorization": f"Bearer {token}"}))
        assert r.status_code == 200, (r.status_code, r.text[:200])
        return dict(r.json())
