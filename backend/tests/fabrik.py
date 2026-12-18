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

# Isian minimal agar sebuah inovasi lolos syarat kelayakan (tahap Penerapan sejak 2025 -- masuk jendela umur
# IID tahun 2026 dan 2027 --, rancang bangun 300 kata); indikator wajib tetap harus diisi lewat
# ``isi_pilihan_sid``.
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
    """Keadaan sesudah ``seed``: semua OPD Rote Ndao, satu periode aktif, dan katalog 46 baris indikator."""
    opd: dict[str, "OPD"]
    periode: "Periode"
    sid: list["Indikator"]          # 20 indikator SIPD, urut nomor
    spd: list["Indikator"]          # 20 baris SPD pemda (15 indikator, IID kabupaten), urut nomor lalu sub
    spd_pd: list["Indikator"]       # 6 indikator Satuan Perangkat Daerah (IIPD), urut nomor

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
        sid=[i for i in katalog if i.aspek == k.SID], spd=[i for i in katalog if i.aspek == k.SPD],
        spd_pd=[i for i in katalog if i.aspek == k.SPD_PD])


@dataclass
class Pihak:
    """Tiga pengguna baku: operator DINKES (``op``), operator DISTANPANGAN (``op2``), dan
    verifikator di BAPPERIDA (``vr``). Ketiganya sudah masuk dan berbagi satu klien HTTP. Kedua operator
    adalah Admin OPD (``is_admin_opd``): boleh mengisi Satuan Perangkat Daerah OPD-nya."""
    op: Api
    op2: Api
    vr: Api


async def siapkan_pihak(db: Any, klien: Any, dunia: Dunia) -> Pihak:
    await buat_pengguna(db, "uji_dinkes", opd=dunia.opd["DINKES"], is_admin_opd=True)
    await buat_pengguna(db, "uji_distan", opd=dunia.opd["DISTANPANGAN"], is_admin_opd=True)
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
    """(nama, isi, tipe) berkas contoh dengan ekstensi yang diizinkan indikator itu: indikator 20
    (video inovasi daerah) hanya menerima video, yang lain PDF."""
    if ind.nomor == 20:
        return f"{awalan}-{ind.id}.mp4", b"isi video uji", "video/mp4"
    return f"{awalan}-{ind.id}.pdf", b"isi SID uji", "application/pdf"


async def isi_pilihan_sid(api: Api, inovasi_id: int, sid: list["Indikator"], *, pilihan: int = 3,
                          catatan: str = "SK terlampir") -> None:
    """Pilih ``pilihan`` pada semua indikator SIPD (indikator 18 dengan basis ukur "a")."""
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
                                     *, tahapan: str = k.PENERAPAN, mulai: date | None = date(2025, 6, 1),
                                     kembang: date | None = None) -> "Inovasi":
    """Sama hasilnya dengan ``inovasi_lengkap`` -- inovasi layak, seluruh 20 indikator SID berpilihan 3,
    berbukti tautan, diterima verifikator, status terverifikasi (skor 111) -- tetapi langsung ke
    basis data: untuk uji yang butuh belasan inovasi dan tidak sedang menguji jalur unggah."""
    from app.models import Inovasi, NilaiSID

    inovasi = Inovasi(
        periode_id=dunia.periode.id, opd_id=dunia.opd[kode_opd].id, nama=nama, urusan=urusan,
        tahapan=tahapan, tujuan="x", mulai_penerapan=mulai, pengembangan_terbaru=kembang,
        rancang_bangun="kata " * 300, status=k.TERVERIFIKASI)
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


# ---- Satuan Pemerintah Daerah (IID kabupaten): GET /api/spd, diisi verifikator/admin

async def baris_spd(api: Api, indikator_id: int) -> dict[str, Any]:
    r = await api.get("/api/spd")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return next(b for b in r.json() if b["indikator_id"] == indikator_id)


async def total_skor_spd(api: Api) -> float:
    r = await api.get("/api/spd")
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return sum(float(b["skor"]) for b in r.json())


async def isi_spd_pemda(api: Api, indikator: list["Indikator"], *, pilihan: int = 3, tautan: str = URL_BUKTI) -> None:
    """Isi semua baris SPD pemda dengan ``pilihan`` (0-3) dan tautan bukti, lewat PUT /api/spd/{id}."""
    for ind in indikator:
        r = await api.put(f"/api/spd/{ind.id}", {"pilihan": pilihan, "tautan": tautan})
        assert r.status_code == 200, (ind.kode, r.status_code, r.text[:200])


# ---- Satuan Perangkat Daerah (IIPD per OPD): /api/spd-opd, diisi Admin OPD

def _jalur_spd_pd(indikator_id: int | None = None, opd_id: int | None = None, akhiran: str = "") -> str:
    jalur = "/api/spd-opd" + (f"/{indikator_id}" if indikator_id is not None else "") + akhiran
    return f"{jalur}?opd_id={opd_id}" if opd_id is not None else jalur


async def spd_pd(api: Api, opd_id: int | None = None) -> dict[str, Any]:
    """Isian SPD satu OPD persis seperti balasan ``GET /api/spd-opd`` (verifikator wajib menyebut ``opd_id``)."""
    r = await api.get(_jalur_spd_pd(opd_id=opd_id))
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return dict(r.json())


async def baris_spd_pd(api: Api, indikator_id: int, opd_id: int | None = None) -> dict[str, Any]:
    return next(b for b in (await spd_pd(api, opd_id))["indikator"] if b["indikator_id"] == indikator_id)


async def isi_spd_pd(api: Api, indikator: list["Indikator"], *, pilihan: int = 4, opd_id: int | None = None,
                     tautan: str = URL_BUKTI) -> None:
    """Isi semua indikator SPD satu OPD dengan ``pilihan`` dan tautan bukti (tanpa unggah berkas)."""
    for ind in indikator:
        r = await api.put(_jalur_spd_pd(ind.id, opd_id), {"pilihan": pilihan, "tautan": tautan})
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])


async def verifikasi_semua_spd_pd(vr: Api, indikator: list["Indikator"], opd_id: int, keputusan: str = "diterima",
                                  catatan: str = "") -> None:
    for ind in indikator:
        r = await vr.post(_jalur_spd_pd(ind.id, opd_id, "/verifikasi"), {"keputusan": keputusan, "catatan": catatan})
        assert r.status_code == 200, (ind.nomor, r.status_code, r.text[:200])


async def buat_spd_pd_terverifikasi(db: Any, dunia: Dunia, kode_opd: str, *, pilihan: int = 4) -> None:
    """Enam indikator SPD satu OPD berpilihan ``pilihan``, berbukti tautan, dan diterima verifikator
    (jumlah nilai 6 x pilihan) -- langsung ke basis data, untuk uji yang tidak sedang menguji API SPD."""
    from app.models import NilaiSPD

    db.add_all([
        NilaiSPD(
            periode_id=dunia.periode.id, opd_id=dunia.opd[kode_opd].id, indikator_id=ind.id, pilihan=pilihan,
            tautan=URL_BUKTI, verifikasi=k.DITERIMA, verifikasi_bukti_berkas=[], verifikasi_bukti_tautan=URL_BUKTI,
            verifikasi_bukti_pilihan=pilihan)
        for ind in dunia.spd_pd])
    await db.commit()


async def buat_spd_pemda(db: Any, dunia: Dunia, *, pilihan: int = 3) -> None:
    """Seluruh baris SPD pemda (tingkat kabupaten, ``opd_id`` kosong) berpilihan ``pilihan`` dan berbukti tautan."""
    from app.models import NilaiSPD

    db.add_all([NilaiSPD(periode_id=dunia.periode.id, opd_id=None, indikator_id=ind.id, pilihan=pilihan,
                         tautan=URL_BUKTI) for ind in dunia.spd])
    await db.commit()


# ---- indeks dari ringkasan dashboard

async def _ringkasan(api: Api, opd_id: int | None = None) -> dict[str, Any]:
    r = await (api.get("/api/statistik/ringkasan", opd_id=opd_id) if opd_id is not None
               else api.get("/api/statistik/ringkasan"))
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return dict(r.json())


async def proyeksi_iid(api: Api, jenis: str = "iid_terverifikasi") -> dict[str, Any]:
    """IID Kabupaten dari ringkasan dashboard admin/verifikator (tanpa memilih PD)."""
    hasil = await _ringkasan(api)
    assert hasil["mode"] == "iid" and hasil[jenis] is not None, "hanya admin/verifikator tanpa opd_id yang melihat IID"
    return dict(hasil[jenis])


async def proyeksi(api: Api, jenis: str = "iipd_terverifikasi", opd_id: int | None = None) -> dict[str, Any]:
    """IIPD satu OPD dari ringkasan dashboard. Operator: OPD-nya; verifikator wajib memberi ``opd_id``."""
    hasil = await _ringkasan(api, opd_id)
    assert hasil["mode"] == "iipd" and hasil[jenis] is not None, "tidak ada OPD terpilih: verifikator harus memberi opd_id"
    return dict(hasil[jenis])
