"""Pembantu uji API: data awal, akun, dan pemanggilan HTTP bergaya frontend.

Dipakai uji yang menyentuh basis data PostgreSQL (``test_kontrak``, ``test_alur``, ...). Impor berat
(SQLAlchemy, model, aplikasi) ada di dalam fungsi, supaya modul ini aman diimpor tanpa pustaka itu.

Aturan yang dijaga di sini: setiap penulisan lewat sesi ``db`` langsung di-``commit``. Sesi uji yang
menggantung dalam transaksi dengan kunci baris tertahan akan membuat permintaan API berikutnya --
yang memakai sesinya sendiri -- menunggu tanpa akhir.
"""
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from app import konstanta as k
from tests.conftest_db import SANDI

if TYPE_CHECKING:
    from app.models import OPD, Indikator, Inovasi, Pengguna, Periode

URL_BUKTI = "https://contoh.go.id/bukti"

# Isian minimal agar sebuah inovasi lolos syarat kelayakan (tahap Penerapan sejak 2025,
# rancang bangun 300 kata); indikator wajib tetap harus diisi lewat ``isi_pilihan_sid``.
INOVASI_LAYAK: dict[str, Any] = {
    "tahapan": "penerapan", "tujuan": "x", "mulai_penerapan": "2025-06-01",
    "rancang_bangun": "kata " * 300,
}


# ------------------------------------------------------------------ pemanggil API

class Api:
    """Satu pengguna di depan API: menempelkan token Bearer dan menyediakan pintasan JSON/unggah.

    Semua metode mengembalikan ``httpx.Response`` apa adanya: uji memeriksa ``status_code`` dan
    ``json()`` sendiri. Tanpa ``token`` permintaan dikirim tanpa kepala Authorization."""

    def __init__(self, klien: Any, token: str | None = None) -> None:
        self.klien = klien
        self.token = token

    def kepala(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def get(self, path: str, **param: Any) -> Any:
        return await self.klien.get(path, params=param or None, headers=self.kepala())

    async def post(self, path: str, isi: Any = None) -> Any:
        return await self.klien.post(path, json=isi, headers=self.kepala())

    async def put(self, path: str, isi: Any) -> Any:
        return await self.klien.put(path, json=isi, headers=self.kepala())

    async def hapus(self, path: str) -> Any:
        return await self.klien.delete(path, headers=self.kepala())

    async def unggah(self, path: str, nama: str, isi: bytes = b"isi uji",
                     tipe: str = "application/pdf") -> Any:
        """Unggah satu berkas pada kolom formulir ``berkas`` (nama kolom yang dipakai frontend)."""
        return await self.klien.post(path, files={"berkas": (nama, isi, tipe)}, headers=self.kepala())


async def masuk(klien: Any, username: str, sandi: str = SANDI) -> Api:
    """Masuk lewat ``/api/auth/masuk`` dan kembalikan ``Api`` ber-token."""
    r = await klien.post("/api/auth/masuk", json={"username": username, "password": sandi})
    assert r.status_code == 200, (username, r.status_code, r.text[:200])
    return Api(klien, r.json()["akses"])


# ------------------------------------------------------------------ data dan akun

_HASH: dict[str, str] = {}


async def hash_uji(sandi: str = SANDI) -> str:
    """Hash Argon2 untuk ``sandi``, dihitung sekali per proses uji. Argon2 sengaja lambat; puluhan
    akun uji tidak perlu masing-masing menunggunya (aplikasi sungguhan tetap memberi garam sendiri
    pada setiap akun: lihat ``seed.isi_operator``)."""
    if sandi not in _HASH:
        from app.security import hash_sandi

        _HASH[sandi] = await hash_sandi(sandi)
    return _HASH[sandi]


async def buat_pengguna(db: Any, username: str, *, peran: str = k.OPERATOR, opd: "OPD | None" = None,
                        sandi: str | None = SANDI, **isian: Any) -> "Pengguna":
    """Akun uji yang langsung di-commit. ``sandi=None`` membuat akun tanpa kata sandi lokal
    (seperti akun yang hanya masuk lewat Esa Office)."""
    from app.models import Pengguna

    pengguna = Pengguna(
        username=username, peran=peran, opd_id=opd.id if opd is not None else None,
        password_hash=await hash_uji(sandi) if sandi else None, **isian)
    db.add(pengguna)
    await db.commit()
    return pengguna


async def ambil(db: Any, model: Any, *kondisi: Any, muat: tuple[Any, ...] = ()) -> Any:
    """Satu baris ``model`` yang memenuhi ``kondisi`` (atau None), dibaca ULANG dari basis data:
    objek yang sudah ada di sesi ``db`` diperbarui, bukan dipakai ulang dari cache sesi."""
    from sqlalchemy import select

    q = select(model).where(*kondisi).options(*muat).execution_options(populate_existing=True)
    return (await db.execute(q)).unique().scalars().first()


async def hitung(db: Any, model: Any, *kondisi: Any) -> int:
    from sqlalchemy import func, select

    q = select(func.count()).select_from(model).where(*kondisi)
    return int((await db.execute(q)).scalar_one())


async def tahun_aktif(db: Any) -> list[int]:
    """Tahun semua periode yang berstatus aktif (paling banyak satu), dibaca langsung dari basis data."""
    from sqlalchemy import select

    from app.models import Periode

    q = select(Periode.tahun).where(Periode.aktif.is_(True)).order_by(Periode.tahun)
    return list((await db.execute(q)).scalars())


def berkas_tersimpan(cfg: Any) -> list[str]:
    """Kunci (relatif terhadap ``media_root``) semua berkas yang ada di penyimpanan lokal uji."""
    akar = cfg.media_root
    if not akar.exists():
        return []
    return sorted(str(p.relative_to(akar)) for p in akar.rglob("*") if p.is_file())


@dataclass
class Dunia:
    """Keadaan sesudah ``seed``: semua OPD Rote Ndao, satu periode aktif, dan katalog 40 indikator."""
    opd: dict[str, "OPD"]
    periode: "Periode"
    sid: list["Indikator"]          # 20 indikator, urut nomor
    spd: list["Indikator"]          # 20 indikator, urut nomor lalu sub

    def indikator_sid(self, nomor: int) -> "Indikator":
        return next(i for i in self.sid if i.nomor == nomor)


async def siapkan_dunia(db: Any, *, tahun: int = 2027, **opsi_periode: Any) -> Dunia:
    from sqlalchemy import select

    from app.models import Indikator
    from app.seed import isi_opd, muat_indikator, siapkan_periode

    daftar_opd, _ = await isi_opd(db)
    periode, _ = await siapkan_periode(db, tahun, aktifkan=True, **opsi_periode)
    await muat_indikator(db, periode)
    await db.commit()
    katalog = list((await db.execute(
        select(Indikator).where(Indikator.periode_id == periode.id)
        .order_by(Indikator.nomor, Indikator.sub))).scalars())
    return Dunia(
        opd={o.kode: o for o in daftar_opd}, periode=periode,
        sid=[i for i in katalog if i.aspek == k.SID], spd=[i for i in katalog if i.aspek == k.SPD])


@dataclass
class Pihak:
    """Tiga pengguna baku: operator DINKES (``op``), operator DISTANPANGAN (``op2``), dan
    verifikator di BAPPERIDA (``vr``). Ketiganya sudah masuk dan berbagi satu klien HTTP."""
    op: Api
    op2: Api
    vr: Api


async def siapkan_pihak(db: Any, klien: Any, dunia: Dunia) -> Pihak:
    await buat_pengguna(db, "uji_dinkes", opd=dunia.opd["DINKES"])
    await buat_pengguna(db, "uji_distan", opd=dunia.opd["DISTANPANGAN"])
    await buat_pengguna(db, "uji_verif", peran=k.VERIFIKATOR, opd=dunia.opd["BAPPERIDA"])
    return Pihak(op=await masuk(klien, "uji_dinkes"), op2=await masuk(klien, "uji_distan"),
                 vr=await masuk(klien, "uji_verif"))


# ------------------------------------------------------------------ inovasi lewat API

async def buat_inovasi(api: Api, nama: str, urusan: str = "Kesehatan", **lain: Any) -> int:
    """Buat inovasi yang lolos syarat kelayakan data (``INOVASI_LAYAK``) dan kembalikan id-nya."""
    r = await api.post("/api/inovasi", {"nama": nama, "urusan": urusan, **INOVASI_LAYAK, **lain})
    assert r.status_code == 201, (r.status_code, r.text[:300])
    return int(r.json()["id"])


def berkas_sid(ind: "Indikator", awalan: str = "sid") -> tuple[str, bytes, str]:
    """(nama, isi, tipe) berkas contoh dengan ekstensi yang diizinkan indikator itu: indikator 35
    (video inovasi daerah) hanya menerima video, yang lain PDF."""
    if ind.nomor == 35:
        return f"{awalan}-{ind.id}.mp4", b"isi video uji", "video/mp4"
    return f"{awalan}-{ind.id}.pdf", b"isi SID uji", "application/pdf"


async def isi_pilihan_sid(api: Api, inovasi_id: int, sid: list["Indikator"], *, pilihan: int = 3,
                          catatan: str = "SK terlampir") -> None:
    """Pilih ``pilihan`` pada semua indikator SID (indikator 33 dengan basis ukur "a")."""
    for ind in sid:
        isi: dict[str, Any] = {"pilihan": pilihan, "catatan": catatan}
        if ind.nomor == k.NOMOR_KEMANFAATAN:
            isi["basis_ukur"] = "a"
        r = await api.put(f"/api/inovasi/{inovasi_id}/nilai/{ind.id}", isi)
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])


async def unggah_sid(api: Api, inovasi_id: int, ind: "Indikator", awalan: str = "sid") -> Any:
    nama, isi, tipe = berkas_sid(ind, awalan)
    return await api.unggah(f"/api/inovasi/{inovasi_id}/nilai/{ind.id}/berkas", nama, isi, tipe)


async def unggah_semua_sid(api: Api, inovasi_id: int, sid: list["Indikator"], awalan: str = "sid") -> None:
    for ind in sid:
        r = await unggah_sid(api, inovasi_id, ind, awalan)
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])


async def verifikasi_semua_sid(vr: Api, inovasi_id: int, sid: list["Indikator"], keputusan: str = "diterima",
                               catatan: str = "") -> None:
    for ind in sid:
        r = await vr.post(f"/api/inovasi/{inovasi_id}/nilai/{ind.id}/verifikasi",
                          {"keputusan": keputusan, "catatan": catatan})
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])


async def inovasi_lengkap(pihak: Pihak, dunia: Dunia, nama: str, urusan: str = "Kesehatan", *,
                          pemilik: Api | None = None, terima: bool = True) -> int:
    """Inovasi yang diisi, dibuktikan dengan berkas, diverifikasi per indikator, lalu diajukan dan
    (bila ``terima``) diterima: skor klaim dan terverifikasinya 111. Sekitar 60 permintaan HTTP."""
    pemilik = pemilik or pihak.op
    inovasi_id = await buat_inovasi(pemilik, nama, urusan)
    await isi_pilihan_sid(pemilik, inovasi_id, dunia.sid)
    await unggah_semua_sid(pemilik, inovasi_id, dunia.sid, awalan=f"sk-{inovasi_id}")
    await verifikasi_semua_sid(pihak.vr, inovasi_id, dunia.sid)
    r = await pemilik.post(f"/api/inovasi/{inovasi_id}/ajukan")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    if terima:
        r = await pihak.vr.post(f"/api/inovasi/{inovasi_id}/verifikasi", {"keputusan": "terima", "catatan": "ok"})
        assert r.status_code == 200, (r.status_code, r.text[:200])
    return inovasi_id


async def buat_inovasi_terverifikasi(db: Any, dunia: Dunia, kode_opd: str, nama: str, urusan: str,
                                     *, tahapan: str = k.PENERAPAN) -> "Inovasi":
    """Sama hasilnya dengan ``inovasi_lengkap`` -- inovasi layak, seluruh 20 indikator SID berpilihan 3,
    berbukti tautan, diterima verifikator, status terverifikasi (skor 111) -- tetapi langsung ke
    basis data: untuk uji yang butuh belasan inovasi dan tidak sedang menguji jalur unggah."""
    from app.models import Inovasi, NilaiSID

    inovasi = Inovasi(
        periode_id=dunia.periode.id, opd_id=dunia.opd[kode_opd].id, nama=nama, urusan=urusan,
        tahapan=tahapan, tujuan="x", mulai_penerapan=date(2025, 6, 1), rancang_bangun="kata " * 300,
        status=k.TERVERIFIKASI)
    db.add(inovasi)
    await db.flush()
    db.add_all([
        NilaiSID(
            inovasi_id=inovasi.id, indikator_id=ind.id, pilihan=3,
            basis_ukur="a" if ind.nomor == k.NOMOR_KEMANFAATAN else "", tautan=URL_BUKTI,
            verifikasi=k.DITERIMA, verifikasi_bukti_berkas=[], verifikasi_bukti_tautan=URL_BUKTI,
            verifikasi_bukti_pilihan=3)
        for ind in dunia.sid])
    await db.commit()
    return inovasi


# ------------------------------------------------------------------ pembacaan balasan

async def bukti_sid(api: Api, inovasi_id: int, indikator_id: int) -> dict[str, Any]:
    """Baris bukti satu indikator pada detail inovasi -- persis yang dilihat frontend."""
    r = await api.get(f"/api/inovasi/{inovasi_id}")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return next(b for b in r.json()["bukti"] if b["indikator_id"] == indikator_id)


async def baris_spd(api: Api, indikator_id: int) -> dict[str, Any]:
    r = await api.get("/api/spd")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return next(b for b in r.json() if b["indikator_id"] == indikator_id)


async def total_skor_spd(api: Api) -> float:
    r = await api.get("/api/spd")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return sum(float(b["skor"]) for b in r.json())


async def proyeksi(api: Api, jenis: str = "proyeksi_terverifikasi") -> dict[str, Any]:
    r = await api.get("/api/statistik/ringkasan")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return dict(r.json()[jenis])
