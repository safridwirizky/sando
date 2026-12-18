"""Model SQLAlchemy 2.0 untuk SANDO (PostgreSQL).

Aturan yang berlaku di seluruh berkas ini, karena aplikasinya async:

* Semua relasi ``lazy="raise"``: tidak ada pemuatan malas. Router wajib memuat
  yang dibutuhkan lewat ``selectinload``/``joinedload`` (kalau lupa, galatnya
  jelas -- bukan ``MissingGreenlet`` yang membingungkan).
* Kolom ber-``server_default`` selalu punya ``default`` sisi-Python juga, supaya
  nilainya langsung ada di objek setelah ``flush`` tanpa query tambahan.
* Penghapusan baris induk dikerjakan oleh basis data (``ON DELETE CASCADE``);
  relasi anak memakai ``passive_deletes=True``. Hapus lewat ``delete()`` Core.

Aturan skor dan kelayakan ada di ``app/penilaian.py`` (fungsi murni), bukan di
model, karena menghitungnya butuh indikator periode yang dimuat sekali saja.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer,
    MetaData, Numeric, SmallInteger, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from . import iga
from . import konstanta as k

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(column_0_label)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------ pembantu kolom

def _pk():
    # Identity "BY DEFAULT": id boleh diisi eksplisit (dipakai skrip migrasi data).
    return mapped_column(BigInteger, Identity(), primary_key=True)


def _teks(panjang: int):
    """Kolom teks NOT NULL yang kosongnya berupa string kosong (bukan NULL)."""
    return mapped_column(String(panjang), default="", server_default="")


def _teks_panjang():
    return mapped_column(Text, default="", server_default="")


def _fk(target: str, ondelete: str, *, nullable: bool = False, index: bool = True):
    return mapped_column(BigInteger, ForeignKey(target, ondelete=ondelete),
                         nullable=nullable, index=index)


def _benar():
    return mapped_column(Boolean, default=True, server_default=text("true"))


def _salah():
    return mapped_column(Boolean, default=False, server_default=text("false"))


def _waktu_buat():
    return mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())


def _waktu_ubah():
    return mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                         server_default=func.now())


def _pilihan_bawaan(nilai: str):
    return mapped_column(String(25), default=nilai, server_default=nilai)


# ------------------------------------------------------------------- pengguna

class OPD(Base):
    __tablename__ = "opd"

    id: Mapped[int] = _pk()
    kode: Mapped[str] = mapped_column(String(20), unique=True)
    nama: Mapped[str] = mapped_column(String(150))
    singkatan: Mapped[str] = _teks(40)
    # ID perangkat daerah ini di Esa Office (klaim perangkat_daerah.id). Kosong bila belum
    # dipetakan; SANDO mengisinya sendiri saat login pertama bila namanya cocok persis.
    esa_id: Mapped[str] = _teks(100)
    aktif: Mapped[bool] = _benar()

    __table_args__ = (
        Index("uq_opd_esa_id", "esa_id", unique=True, postgresql_where=text("esa_id <> ''")),
    )


class Pengguna(Base):
    """Operator OPD hanya menyentuh inovasi miliknya. Verifikator melihat semua.

    ``password_hash`` NULL berarti akun tak punya kata sandi lokal (hanya masuk
    lewat Esa Office), setara kata sandi "tidak dapat dipakai" pada Django.

    ``is_admin_opd``: semua ASN boleh masuk lewat Esa Office dan menjadi operator OPD-nya, tetapi hanya
    operator ber-``is_admin_opd`` yang boleh membuka dan mengisi Satuan Perangkat Daerah (SPD, IIPD) OPD-nya.
    Bendera ini tidak pernah datang dari Esa Office; admin yang mengaturnya (Kelola Akun atau CLI). Bagi
    admin dan verifikator bendera ini tidak berpengaruh -- mereka sudah boleh mengakses SPD semua OPD.
    """

    __tablename__ = "pengguna"

    id: Mapped[int] = _pk()
    username: Mapped[str] = mapped_column(String(150), unique=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255))
    nama: Mapped[str] = _teks(200)
    email: Mapped[str] = _teks(254)
    peran: Mapped[str] = mapped_column(String(20), default=k.OPERATOR, server_default=k.OPERATOR)
    opd_id: Mapped[Optional[int]] = _fk("opd.id", "RESTRICT", nullable=True)
    nip: Mapped[str] = _teks(25)
    telepon: Mapped[str] = _teks(25)
    # Pemilik akun menurut penyedia login eksternal (Esa Office, OIDC) ditentukan oleh
    # pasangan (penyedia, subject) -- bukan nama, NIP, atau nomor telepon. Kosong untuk
    # akun yang hanya masuk dengan kata sandi lokal.
    identity_provider: Mapped[str] = _teks(40)
    external_subject: Mapped[str] = _teks(255)
    is_active: Mapped[bool] = _benar()
    is_admin_opd: Mapped[bool] = _salah()
    # Dipertahankan dari Django: dipakai pengaman penautan akun (esa_akun.py) untuk
    # mengenali akun berhak istimewa yang dibuat lewat `createsuperuser`.
    is_staff: Mapped[bool] = _salah()
    is_superuser: Mapped[bool] = _salah()
    terakhir_masuk: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    dibuat_pada: Mapped[datetime] = _waktu_buat()

    opd: Mapped[Optional["OPD"]] = relationship(lazy="raise")

    __table_args__ = (
        Index("uq_pengguna_identitas_eksternal", "identity_provider", "external_subject",
              unique=True, postgresql_where=text("external_subject <> ''")),
        CheckConstraint("peran IN ('admin', 'verifikator', 'operator')", name="peran"),
    )

    @property
    def bisa_verifikasi(self) -> bool:
        return k.peran_istimewa(self.peran)

    @property
    def punya_sandi_lokal(self) -> bool:
        return bool(self.password_hash)

    @property
    def nama_tampil(self) -> str:
        return self.nama.strip() or self.username


# -------------------------------------------------------------------- periode

class Periode(Base):
    """Satu tahun penilaian, beserta jendela pelaporan Kemendagri."""

    __tablename__ = "periode"

    id: Mapped[int] = _pk()
    tahun: Mapped[int] = mapped_column(Integer, unique=True)
    window_buka: Mapped[Optional[date]] = mapped_column(Date)
    window_tutup: Mapped[Optional[date]] = mapped_column(Date)
    aktif: Mapped[bool] = _salah()
    catatan: Mapped[str] = _teks_panjang()
    # Parameter IID tahun penilaian (``iga.parameter_iid``; IID Surat BSKDN Bab XIV): pembagi minimal rata-rata
    # kematangan dan minimal urusan wajib pelayanan dasar. Dibaca ``penilaian.proyeksi_iid``. IIPD memakai
    # pembagi tetap MAKS(2, n) dan tidak mengenal syarat urusan, jadi tidak terpengaruh.
    pembagi_minimal: Mapped[int] = mapped_column(
        SmallInteger, default=iga.PEMBAGI_MINIMAL, server_default=text(str(iga.PEMBAGI_MINIMAL)))
    min_urusan_yandas: Mapped[int] = mapped_column(
        SmallInteger, default=iga.MIN_URUSAN_YANDAS, server_default=text(str(iga.MIN_URUSAN_YANDAS)))

    __table_args__ = (
        # Paling banyak satu periode aktif; mengaktifkan satu periode berarti
        # menonaktifkan yang lain lebih dulu dalam transaksi yang sama.
        Index("uq_periode_aktif", "aktif", unique=True, postgresql_where=text("aktif")),
    )


class Indikator(Base):
    """Satu baris skor: IID (kabupaten) dan IIPD (per Perangkat Daerah) berbagi tabel ini.

    Tiga aspek (``konstanta.ASPEK``):

    * ``spd``    Satuan *Pemerintah* Daerah -- 15 indikator IID (20 baris dengan sub a/b), nilai 0-3, diisi
                 SEKALI per tahun untuk seluruh kabupaten (``nilai_spd.opd_id`` kosong).
    * ``spd_pd`` Satuan *Perangkat* Daerah -- 6 indikator IIPD, nilai 0-4 (``parameter_0..4``), diisi untuk
                 SETIAP Perangkat Daerah/Unit (``nilai_spd.opd_id`` terisi).
    * ``sid``    SIPD = SID -- 20 indikator, parameter 1-3, diisi ulang untuk setiap inovasi.

    Penomoran dimulai dari 1 di tiap aspek, jadi pasangan (aspek, nomor, sub) -- bukan nomor saja -- yang
    unik. ``parameter_0`` dan ``parameter_4`` hanya terisi pada ``spd_pd``.
    """

    __tablename__ = "indikator"

    id: Mapped[int] = _pk()
    periode_id: Mapped[int] = _fk("periode.id", "CASCADE", index=False)
    aspek: Mapped[str] = mapped_column(String(8))
    nomor: Mapped[int] = mapped_column(SmallInteger)
    sub: Mapped[str] = _teks(2)
    variabel: Mapped[str] = mapped_column(String(60))
    nama: Mapped[str] = mapped_column(String(200))
    bobot: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    wajib: Mapped[bool] = _salah()                     # indikator mandatori
    parameter_0: Mapped[str] = _teks(250)              # SPD: uraian skor 0
    parameter_1: Mapped[str] = mapped_column(String(250))
    parameter_2: Mapped[str] = mapped_column(String(250))
    parameter_3: Mapped[str] = mapped_column(String(250))
    parameter_4: Mapped[str] = _teks(250)              # SPD: uraian skor 4
    panduan: Mapped[str] = _teks_panjang()             # data/bukti dukung yang diminta juknis
    aktif: Mapped[bool] = _benar()

    __table_args__ = (
        UniqueConstraint("periode_id", "aspek", "nomor", "sub"),
        CheckConstraint("aspek IN ('spd', 'spd_pd', 'sid')", name="aspek"),
    )

    @property
    def kode(self) -> str:
        return f"{self.nomor}{self.sub}"

    @property
    def pilihan_maks(self) -> int:
        """Nilai tertinggi yang boleh dipilih: 4 pada SPD perangkat daerah, 3 pada lainnya."""
        return iga.maks_pilihan(self.aspek)

    @property
    def skor_maks(self) -> Decimal:
        return self.bobot * self.pilihan_maks

    def teks_parameter(self, pilihan: int) -> str:
        return {0: self.parameter_0, 1: self.parameter_1, 2: self.parameter_2,
                3: self.parameter_3, 4: self.parameter_4}.get(pilihan, "")

    def __str__(self) -> str:
        return f"{self.kode}. {self.nama}"


# ------------------------------------------------------------------ SPD (kabupaten dan per Perangkat Daerah)

class NilaiSPD(Base):
    """Nilai satu indikator SPD pada satu periode, beserta bukti dukungnya. Dua jenis baris:

    * ``opd_id`` KOSONG -- Satuan Pemerintah Daerah (IID): indikator aspek ``spd``, nilai 0-3, satu baris per
      (periode, indikator) untuk seluruh kabupaten, diisi verifikator/admin (tanpa keputusan verifikasi).
    * ``opd_id`` TERISI -- Satuan Perangkat Daerah (IIPD): indikator aspek ``spd_pd``, nilai 0-4, satu baris
      per (periode, OPD, indikator), diisi operator ber-``is_admin_opd`` lalu diperiksa verifikator.

    Aturan bukti dan verifikasinya sama dengan ``NilaiSID`` (lihat ``penilaian.skor_nilai`` dan
    ``penilaian.verifikasi_efektif``): nilai tanpa berkas/tautan bernilai nol, dan keputusan
    verifikator gugur sendiri bila bukti atau pilihannya berubah. Batas atas nilai per aspek ditegakkan
    router (``Indikator.pilihan_maks``); basis data hanya menjaga 0-4."""

    __tablename__ = "nilai_spd"

    id: Mapped[int] = _pk()
    periode_id: Mapped[int] = _fk("periode.id", "CASCADE", index=False)
    opd_id: Mapped[Optional[int]] = _fk("opd.id", "RESTRICT", nullable=True)
    indikator_id: Mapped[int] = _fk("indikator.id", "CASCADE")
    pilihan: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    keterangan: Mapped[str] = _teks_panjang()
    tautan: Mapped[str] = _teks(500)

    verifikasi: Mapped[str] = mapped_column(
        String(15), default=k.MENUNGGU, server_default=k.MENUNGGU)
    catatan_verifikator: Mapped[str] = _teks_panjang()
    diverifikasi_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    verifikasi_bukti_berkas: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"))
    verifikasi_bukti_tautan: Mapped[str] = _teks(500)
    verifikasi_bukti_pilihan: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default=text("0"))

    diperbarui_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    diperbarui_pada: Mapped[datetime] = _waktu_ubah()

    indikator: Mapped["Indikator"] = relationship(lazy="raise")
    daftar_berkas: Mapped[list["BerkasSPD"]] = relationship(
        passive_deletes=True, lazy="raise",
        order_by=lambda: (BerkasSPD.diunggah_pada, BerkasSPD.id))

    __table_args__ = (
        UniqueConstraint("periode_id", "opd_id", "indikator_id"),
        # NULL dianggap berbeda oleh UNIQUE di atas, jadi baris tingkat kabupaten dijaga indeks parsial ini.
        Index("uq_nilai_spd_kabupaten", "periode_id", "indikator_id", unique=True,
              postgresql_where=text("opd_id IS NULL")),
        CheckConstraint("pilihan BETWEEN 0 AND 4", name="pilihan"),
        CheckConstraint("verifikasi IN ('menunggu', 'diterima', 'ditolak')", name="verifikasi"),
    )


class BerkasSPD(Base):
    """Satu berkas bukti dukung (PDF) untuk satu indikator SPD. Banyak berkas boleh
    menumpuk pada indikator yang sama -- unggahan baru tidak menimpa yang lama.
    ``berkas`` menyimpan kunci objek pada penyimpanan (lihat app/storage.py)."""

    __tablename__ = "berkas_spd"

    id: Mapped[int] = _pk()
    nilai_id: Mapped[int] = _fk("nilai_spd.id", "CASCADE")
    berkas: Mapped[str] = mapped_column(String(500))
    nama_asli: Mapped[str] = _teks(255)
    diunggah_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    diunggah_pada: Mapped[datetime] = _waktu_buat()


# ------------------------------------------------------------------- inovasi

class Inovasi(Base):
    __tablename__ = "inovasi"

    id: Mapped[int] = _pk()
    periode_id: Mapped[int] = _fk("periode.id", "RESTRICT", index=False)
    opd_id: Mapped[int] = _fk("opd.id", "RESTRICT")

    nama: Mapped[str] = mapped_column(String(250))
    tahapan: Mapped[str] = _pilihan_bawaan(k.INISIATIF)
    inisiator: Mapped[str] = _pilihan_bawaan("perangkat_daerah")
    nama_inisiator: Mapped[str] = _teks(200)
    klasifikasi: Mapped[str] = _pilihan_bawaan("perangkat_daerah")
    jenis: Mapped[str] = _pilihan_bawaan("non_digital")
    bentuk: Mapped[str] = _pilihan_bawaan("pelayanan_publik")
    # Urusan pemerintahan utama. Data impor laporan IGA berupa daftar dipisah koma (yang asli sampai
    # 117 karakter), jadi 255 -- batas 100 versi Django hanya "lolos" karena SQLite tidak menegakkannya.
    urusan: Mapped[str] = _teks(255)
    lintang: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6))
    bujur: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6))
    asta_cita: Mapped[str] = _teks(2)
    pkpn_klaster: Mapped[str] = _teks(20)
    pkpn_program: Mapped[str] = _teks(200)

    mulai_uji_coba: Mapped[Optional[date]] = mapped_column(Date)
    mulai_penerapan: Mapped[Optional[date]] = mapped_column(Date)
    # Wajib bila penerapan awal sebelum 2025 dan inovasi masih dikembangkan.
    pengembangan_terbaru: Mapped[Optional[date]] = mapped_column(Date)

    rancang_bangun: Mapped[str] = _teks_panjang()       # minimal 300 kata
    tujuan: Mapped[str] = _teks_panjang()
    manfaat: Mapped[str] = _teks_panjang()
    hasil: Mapped[str] = _teks_panjang()

    anggaran: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    sumber_anggaran: Mapped[str] = _teks(100)
    pic_nama: Mapped[str] = _teks(120)
    pic_kontak: Mapped[str] = _teks(60)
    catatan_internal: Mapped[str] = _teks_panjang()     # tidak ikut diekspor ke IGA

    status: Mapped[str] = mapped_column(String(20), default=k.DRAFT, server_default=k.DRAFT)
    catatan_verifikasi: Mapped[str] = _teks_panjang()
    diverifikasi_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    diverifikasi_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    diajukan_pada: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    dibuat_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    dibuat_pada: Mapped[datetime] = _waktu_buat()
    diperbarui_pada: Mapped[datetime] = _waktu_ubah()

    periode: Mapped["Periode"] = relationship(lazy="raise")
    opd: Mapped["OPD"] = relationship(lazy="raise")
    nilai: Mapped[list["NilaiSID"]] = relationship(passive_deletes=True, lazy="raise")

    __table_args__ = (
        Index("ix_inovasi_periode_opd_status", "periode_id", "opd_id", "status"),
        CheckConstraint("status IN ('draft', 'diajukan', 'revisi', 'terverifikasi')", name="status"),
    )

    @property
    def bisa_diubah_opd(self) -> bool:
        return self.status in (k.DRAFT, k.REVISI)


class NilaiSID(Base):
    """Parameter terpilih untuk satu indikator pada satu inovasi, beserta bukti
    dukungnya. Pilihan 0 berarti belum diisi dan bernilai nol."""

    __tablename__ = "nilai_sid"

    id: Mapped[int] = _pk()
    inovasi_id: Mapped[int] = _fk("inovasi.id", "CASCADE", index=False)
    indikator_id: Mapped[int] = _fk("indikator.id", "CASCADE")

    pilihan: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    basis_ukur: Mapped[str] = _teks(2)                  # untuk indikator 18 (kemanfaatan): basis a sampai f
    catatan: Mapped[str] = _teks_panjang()
    tautan: Mapped[str] = _teks(500)
    # Nomor/tanggal surat bukti dukung; dipakai indikator iga.INDIKATOR_PERLU_DOKUMEN.
    nomor_dokumen: Mapped[str] = _teks(150)
    tanggal_dokumen: Mapped[Optional[date]] = mapped_column(Date)

    verifikasi: Mapped[str] = mapped_column(
        String(15), default=k.MENUNGGU, server_default=k.MENUNGGU)
    catatan_verifikator: Mapped[str] = _teks_panjang()
    diverifikasi_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    # Cuplikan bukti pada saat verifikasi diputuskan -- dipakai penilaian.verifikasi_efektif
    # untuk mengetahui persis berkas/tautan/pilihan mana yang sudah diperiksa. Begitu salah
    # satunya berubah, keputusan lama otomatis tidak berlaku lagi tanpa perlu reset manual.
    verifikasi_bukti_berkas: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"))
    verifikasi_bukti_tautan: Mapped[str] = _teks(500)
    verifikasi_bukti_pilihan: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default=text("0"))
    diperbarui_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    diperbarui_pada: Mapped[datetime] = _waktu_ubah()

    indikator: Mapped["Indikator"] = relationship(lazy="raise")
    daftar_berkas: Mapped[list["BerkasSID"]] = relationship(
        passive_deletes=True, lazy="raise",
        order_by=lambda: (BerkasSID.diunggah_pada, BerkasSID.id))

    __table_args__ = (
        UniqueConstraint("inovasi_id", "indikator_id"),
        CheckConstraint("pilihan BETWEEN 0 AND 3", name="pilihan"),
        CheckConstraint("verifikasi IN ('menunggu', 'diterima', 'ditolak')", name="verifikasi"),
    )


class BerkasSID(Base):
    """Satu berkas bukti dukung untuk satu indikator SID pada satu inovasi. Penyaringan
    ekstensi per indikator (PDF, PDF+gambar, atau video) dilakukan di router unggah lewat
    iga.ekstensi_sid_diizinkan()."""

    __tablename__ = "berkas_sid"

    id: Mapped[int] = _pk()
    nilai_id: Mapped[int] = _fk("nilai_sid.id", "CASCADE")
    berkas: Mapped[str] = mapped_column(String(500))
    nama_asli: Mapped[str] = _teks(255)
    diunggah_oleh_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    diunggah_pada: Mapped[datetime] = _waktu_buat()


# ----------------------------------------------------------- audit dan login

class LogAktivitas(Base):
    """Jejak audit. Wajib ada untuk data yang dipakai pengambilan keputusan."""

    __tablename__ = "log_aktivitas"

    id: Mapped[int] = _pk()
    pengguna_id: Mapped[Optional[int]] = _fk("pengguna.id", "SET NULL", nullable=True)
    aksi: Mapped[str] = mapped_column(String(60))
    objek: Mapped[str] = _teks(120)
    ringkasan: Mapped[str] = _teks_panjang()
    waktu: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True)


def catat(db: AsyncSession, pengguna: Optional["Pengguna"], aksi: str,
          objek: object = "", ringkasan: str = "") -> None:
    """Tambahkan satu baris jejak audit ke transaksi yang sedang berjalan.

    Tidak menunggu apa pun: barisnya ikut tersimpan saat ``commit`` -- atau batal
    bersama perubahan yang diauditnya bila transaksi dibatalkan. ``aksi`` dan
    ``objek`` dipotong sesuai lebar kolom."""
    db.add(LogAktivitas(
        pengguna_id=pengguna.id if pengguna is not None else None,
        aksi=aksi[:60], objek=str(objek)[:120], ringkasan=ringkasan))


class TiketMasuk(Base):
    """Tiket sekali pakai yang menukar hasil login Esa Office menjadi JWT SANDO.

    Setelah Esa Office membuktikan siapa penggunanya, backend mengalihkan browser ke
    frontend dengan tiket di fragmen URL (tidak pernah dikirim ke server atau tercatat di
    log); frontend menukarnya sekali lewat /api/auth/esa/tukar. Yang disimpan hanya
    SHA-256 tiket, dan masa berlakunya semenit.

    ``tantangan`` mengikat tiket ke browser yang memulai login: SHA-256 dari ``verifier``
    acak yang hanya ada di sessionStorage browser itu. Tanpanya, penyerang yang punya akun
    Esa Office bisa menyodorkan tiket miliknya lewat tautan ke korban, dan korban masuk
    sebagai penyerang.
    """

    __tablename__ = "tiket_masuk"

    id: Mapped[int] = _pk()
    sidik: Mapped[str] = mapped_column(String(64), unique=True)
    pengguna_id: Mapped[int] = _fk("pengguna.id", "CASCADE")
    tantangan: Mapped[str] = mapped_column(String(43))
    kedaluwarsa: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
