"""Penyimpanan berkas bukti dukung: folder lokal (dev) atau Cloudflare R2 (kompatibel S3).

Berkas yang diunggah tidak pernah ditimpa: tiap berkas mendapat kunci unik
(``bukti/<tahun>/<kode OPD>/<id inovasi>/<token>-<nama aman>``; bukti SPD pemda tingkat kabupaten
``spd/<tahun>/<token>-<nama aman>`` dan bukti SPD perangkat daerah
``spd/<tahun>/<kode OPD>/<token>-<nama aman>``). Di basis data hanya kunci itu
yang disimpan; alamat unduhan dibuat dari kunci (``url``): ``/media/<kunci>`` untuk folder
lokal, URL bertanda tangan berlaku 1 jam untuk R2 (bucket privat -- bukti dukung berisi
dokumen pemerintah, bukan untuk diakses publik).

Pekerjaan I/O yang memblokir (tulis berkas, boto3) dijalankan di thread pool.
"""
import asyncio
import logging
import mimetypes
import re
import secrets
from pathlib import Path
from typing import Protocol

from .config import Settings

log = logging.getLogger("app.storage")

MASA_URL_DETIK = 3600
_ASING = re.compile(r"[^A-Za-z0-9._-]+")
_KONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Penyimpanan(Protocol):
    async def simpan(self, kunci: str, isi: bytes, tipe: str | None = None) -> None: ...
    async def hapus(self, kunci: str) -> None: ...
    def url(self, kunci: str) -> str: ...


# ------------------------------------------------------------------ nama dan kunci

def nama_asli_bersih(nama: str | None) -> str:
    """Nama berkas dari klien yang aman ditampilkan: hanya komponen terakhir path, tanpa
    karakter kontrol, paling banyak 255 karakter (lebar kolom ``nama_asli``)."""
    nama = (nama or "").replace("\\", "/").rsplit("/", 1)[-1]
    return _KONTROL.sub("", nama).strip()[:255]


def nama_aman(nama: str | None) -> str:
    """Nama untuk kunci penyimpanan: huruf/angka/titik/garis saja, ekstensi dipertahankan."""
    dasar = nama_asli_bersih(nama)
    pokok, titik, ekstensi = dasar.rpartition(".")
    if not titik:
        pokok, ekstensi = dasar, ""
    pokok = _ASING.sub("_", pokok).strip("._-")[:80] or "berkas"
    ekstensi = _ASING.sub("", ekstensi).lower()[:10]
    return f"{pokok}.{ekstensi}" if ekstensi else pokok


def _segmen(teks: str) -> str:
    return _ASING.sub("_", teks).strip("._-") or "x"


def kunci_bukti(tahun: int, kode_opd: str, inovasi_id: int, nama: str | None) -> str:
    return f"bukti/{tahun}/{_segmen(kode_opd)}/{inovasi_id}/{secrets.token_hex(8)}-{nama_aman(nama)}"


def kunci_spd(tahun: int, nama: str | None) -> str:
    """Bukti Satuan *Pemerintah* Daerah (tingkat kabupaten, IID)."""
    return f"spd/{tahun}/{secrets.token_hex(8)}-{nama_aman(nama)}"


def kunci_spd_opd(tahun: int, kode_opd: str, nama: str | None) -> str:
    """Bukti Satuan *Perangkat* Daerah (satu Perangkat Daerah, IIPD)."""
    return f"spd/{tahun}/{_segmen(kode_opd)}/{secrets.token_hex(8)}-{nama_aman(nama)}"


def tipe_isi(nama: str | None) -> str | None:
    return mimetypes.guess_type(nama or "")[0]


# ------------------------------------------------------------------ folder lokal

class PenyimpananLokal:
    def __init__(self, akar: Path) -> None:
        self.akar = Path(akar).resolve()

    def _jalur(self, kunci: str) -> Path:
        jalur = (self.akar / kunci).resolve()
        if not jalur.is_relative_to(self.akar):
            raise ValueError("Kunci berkas di luar folder penyimpanan.")
        return jalur

    def _tulis(self, kunci: str, isi: bytes) -> None:
        jalur = self._jalur(kunci)
        jalur.parent.mkdir(parents=True, exist_ok=True)
        jalur.write_bytes(isi)

    def _buang(self, kunci: str) -> None:
        self._jalur(kunci).unlink(missing_ok=True)

    async def simpan(self, kunci: str, isi: bytes, tipe: str | None = None) -> None:
        await asyncio.to_thread(self._tulis, kunci, isi)

    async def hapus(self, kunci: str) -> None:
        await asyncio.to_thread(self._buang, kunci)

    def url(self, kunci: str) -> str:
        return f"/media/{kunci}"


# ------------------------------------------------------------------ Cloudflare R2

class PenyimpananR2:
    """boto3 diimpor malas: hanya dibutuhkan bila R2_* diisi."""

    def __init__(self, cfg: Settings) -> None:
        import boto3
        from botocore.config import Config

        self._bucket = cfg.r2_bucket_name
        self._klien = boto3.client(
            "s3",
            endpoint_url=cfg.r2_endpoint_url,
            aws_access_key_id=cfg.r2_access_key_id,
            aws_secret_access_key=cfg.r2_secret_access_key,
            region_name="auto",                                        # wajib untuk R2
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    async def simpan(self, kunci: str, isi: bytes, tipe: str | None = None) -> None:
        tambahan = {"ContentType": tipe} if tipe else {}
        await asyncio.to_thread(
            self._klien.put_object, Bucket=self._bucket, Key=kunci, Body=isi, **tambahan)

    async def hapus(self, kunci: str) -> None:
        await asyncio.to_thread(self._klien.delete_object, Bucket=self._bucket, Key=kunci)

    def url(self, kunci: str) -> str:
        # Hanya menghitung tanda tangan (tanpa jaringan), aman dipanggil dari fungsi async.
        return self._klien.generate_presigned_url(
            "get_object", Params={"Bucket": self._bucket, "Key": kunci}, ExpiresIn=MASA_URL_DETIK)


def buat_penyimpanan(cfg: Settings) -> Penyimpanan:
    return PenyimpananR2(cfg) if cfg.r2_aktif else PenyimpananLokal(cfg.media_root)


async def hapus_diam_diam(penyimpanan: Penyimpanan, kunci_daftar: list[str]) -> None:
    """Hapus berkas dari penyimpanan SESUDAH barisnya terhapus di basis data. Kegagalan hanya
    dicatat: berkas yatim lebih ringan akibatnya daripada baris yang menunjuk berkas hilang."""
    for kunci in kunci_daftar:
        try:
            await penyimpanan.hapus(kunci)
        except Exception:  # noqa: BLE001
            log.exception("Gagal menghapus berkas %s dari penyimpanan", kunci)
