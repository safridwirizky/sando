"""Middleware ASGI murni (tanpa BaseHTTPMiddleware): batas ukuran badan permintaan dan
header keamanan.

Mengapa ada batas ukuran: Starlette membaca dan menguraikan badan multipart SEBELUM
dependensi (termasuk pemeriksaan login) dijalankan, dan menampung berkas besar ke disk.
Tanpa batas di depan, siapa pun tanpa login bisa mengirim unggahan berukuran gigabyte ke
endpoint berkas. Middleware ini menolak lebih dulu dengan 413.
"""
import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from starlette.datastructures import MutableHeaders

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

PESAN_BERKAS = "Ukuran berkas melebihi 1 MB. Kecilkan dulu atau kirim tautan."
PESAN_BADAN = "Isi permintaan terlalu besar."
_TANPA_BADAN = frozenset({"GET", "HEAD", "OPTIONS", "DELETE"})


async def _kirim_413(send: Send, pesan: str) -> None:
    isi = json.dumps({"detail": pesan}).encode()
    await send({"type": "http.response.start", "status": 413, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(isi)).encode()),
        (b"connection", b"close")]})
    await send({"type": "http.response.body", "body": isi})


class BatasUkuranBadan:
    """Tolak permintaan yang badannya melebihi batas.

    Unggahan multipart dibatasi ``maks_berkas`` + ``margin`` (ruang untuk pembatas dan header
    bagian multipart); badan lain (JSON) dibatasi ``maks_lainnya`` (setara
    DATA_UPLOAD_MAX_MEMORY_SIZE Django, 10 MiB). Content-Length yang melebihi batas ditolak
    sebelum satu byte pun dibaca; untuk badan tanpa Content-Length (chunked), byte dihitung saat
    dibaca dan permintaan diputus begitu batas terlewati."""

    def __init__(self, app: Callable[..., Awaitable[None]], *, maks_berkas: int,
                 maks_lainnya: int = 10 * 1024 * 1024, margin: int = 64 * 1024) -> None:
        self.app = app
        self.maks_berkas = maks_berkas
        self.maks_lainnya = maks_lainnya
        self.margin = margin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _TANPA_BADAN:
            await self.app(scope, receive, send)
            return

        header = {k.lower(): v for k, v in scope["headers"]}
        multipart = header.get(b"content-type", b"").lower().startswith(b"multipart/form-data")
        batas = self.maks_berkas + self.margin if multipart else self.maks_lainnya
        pesan = PESAN_BERKAS if multipart else PESAN_BADAN

        panjang = header.get(b"content-length")
        if panjang is not None:
            try:
                terlalu_besar = int(panjang) > batas
            except ValueError:
                terlalu_besar = False          # biarkan server menolak header yang rusak
            if terlalu_besar:
                await _kirim_413(send, pesan)
                return

        diterima = 0
        lewat = False
        diganti = False

        async def receive_terbatas() -> Message:
            nonlocal diterima, lewat
            msg = await receive()
            if msg["type"] == "http.request":
                diterima += len(msg.get("body", b""))
                if diterima > batas:
                    lewat = True
                    return {"type": "http.disconnect"}   # hentikan pembacaan lebih lanjut
            return msg

        async def send_terbungkus(msg: Message) -> None:
            nonlocal diganti
            if not lewat:
                await send(msg)
                return
            if not diganti:                      # apa pun balasan aplikasi diganti 413
                diganti = True
                await _kirim_413(send, pesan)

        try:
            await self.app(scope, receive_terbatas, send_terbungkus)
        except Exception:
            if lewat and not diganti:
                await _kirim_413(send, pesan)
                return
            raise
        if lewat and not diganti:                # aplikasi pulang tanpa membalas apa pun
            await _kirim_413(send, pesan)


class HeaderKeamanan:
    """Header keamanan standar (setara SecurityMiddleware + XFrameOptionsMiddleware Django).
    Tidak menimpa header yang sudah diatur rute (mis. Referrer-Policy pada pengalihan SSO)."""

    def __init__(self, app: Callable[..., Awaitable[None]], *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        aman = scope.get("scheme") == "https"

        async def send_dengan_header(msg: Message) -> None:
            if msg["type"] == "http.response.start":
                h = MutableHeaders(scope=msg)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("X-Frame-Options", "DENY")
                h.setdefault("Referrer-Policy", "same-origin")
                h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
                if self.hsts and aman:
                    h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            await send(msg)

        await self.app(scope, receive, send_dengan_header)
