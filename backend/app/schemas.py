"""Skema permintaan/balasan API (Pydantic v2).

Nama dan bentuk bidang SAMA dengan skema Django Ninja sebelumnya: frontend React
bergantung padanya (frontend/src/types.ts). Beberapa aturan sengaja tidak diletakkan di
skema melainkan di router karena kode galatnya harus 400, bukan 422: rentang ``pilihan``
(0-3) dan kebijakan kata sandi.

Batas panjang pada skema ``...In`` mengikuti lebar kolom basis data, supaya masukan yang
terlalu panjang ditolak (422) dan tidak berakhir sebagai galat 500 dari PostgreSQL.
Nilai desimal (anggaran, koordinat) masuk sebagai ``Decimal`` dan keluar sebagai ``float``.
"""
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class Skema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------- auth -------------------------------

class MasukIn(Skema):
    username: str = Field(max_length=150)
    password: str = Field(max_length=1024)


class TokenOut(Skema):
    akses: str
    kedaluwarsa: datetime


class OpsiMasukOut(Skema):
    esa_office: bool      # tombol "Masuk dengan Esa Office" ditampilkan
    login_lokal: bool     # False: sandi lokal hanya untuk administrator


class TiketIn(Skema):
    tiket: str = Field(max_length=512)
    verifier: str = Field(max_length=512)   # rahasia acak di sessionStorage browser yang memulai login


class OPDRingkas(Skema):
    id: int
    kode: str
    nama: str


class ProfilOut(Skema):
    id: int
    username: str
    nama: str
    peran: str
    bisa_verifikasi: bool
    opd: OPDRingkas | None = None


# ---------------------------- akun OPD ----------------------------

class AkunOPDIn(Skema):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(max_length=1024)
    nama_depan: str = Field("", max_length=200)
    opd_id: int
    nip: str = Field("", max_length=25)
    telepon: str = Field("", max_length=25)


class AkunOPDOut(Skema):
    id: int
    username: str
    nama: str
    opd: OPDRingkas
    nip: str = ""
    telepon: str = ""
    is_active: bool


class ResetSandiIn(Skema):
    password: str = Field(max_length=1024)


# ------------------------------ periode -----------------------------

class PeriodeOut(Skema):
    id: int
    tahun: int
    window_buka: date | None = None
    window_tutup: date | None = None
    aktif: bool


class IndikatorOut(Skema):
    id: int
    aspek: str
    kode: str
    nomor: int
    variabel: str
    nama: str
    bobot: float
    wajib: bool
    parameter_1: str
    parameter_2: str
    parameter_3: str
    panduan: str = ""


# ------------------------------- bukti ------------------------------

class BerkasOut(Skema):
    id: int
    url: str
    nama_asli: str
    diunggah_pada: datetime


class BuktiOut(Skema):
    indikator_id: int
    kode: str
    nomor: int
    variabel: str
    nama_indikator: str
    bobot: float
    wajib: bool
    parameter_1: str
    parameter_2: str
    parameter_3: str
    pilihan: int
    basis_ukur: str = ""
    skor: float
    skor_maks: float
    catatan: str = ""
    tautan: str = ""
    nomor_dokumen: str = ""
    tanggal_dokumen: date | None = None
    berkas: list[BerkasOut] = []
    verifikasi: str
    catatan_verifikator: str = ""
    diperbarui_pada: datetime | None = None


class BuktiIn(Skema):
    pilihan: int
    basis_ukur: str = Field("", max_length=2)
    catatan: str = ""
    tautan: str = Field("", max_length=500)
    nomor_dokumen: str = Field("", max_length=150)
    tanggal_dokumen: date | None = None


class NilaiSPDIn(Skema):
    pilihan: int
    keterangan: str = ""
    tautan: str = Field("", max_length=500)


class NilaiSPDOut(Skema):
    indikator_id: int
    kode: str
    variabel: str
    nama: str
    bobot: float
    wajib: bool
    parameter_1: str
    parameter_2: str
    parameter_3: str
    pilihan: int
    skor: float
    skor_maks: float
    keterangan: str = ""
    tautan: str = ""
    berkas: list[BerkasOut] = []


class VerifikasiBuktiIn(Skema):
    keputusan: str          # diterima | ditolak | menunggu
    catatan: str = ""


# ------------------------------ inovasi -----------------------------

class InovasiIn(Skema):
    nama: str = Field(max_length=250)
    opd_id: int | None = None      # diabaikan bila pengirim operator OPD
    tahapan: str = Field("inisiatif", max_length=25)
    inisiator: str = Field("perangkat_daerah", max_length=25)
    nama_inisiator: str = Field("", max_length=200)
    klasifikasi: str = Field("perangkat_daerah", max_length=25)
    jenis: str = Field("non_digital", max_length=25)
    bentuk: str = Field("pelayanan_publik", max_length=25)
    urusan: str = Field("", max_length=255)
    lintang: Decimal | None = Field(None, ge=-90, le=90)
    bujur: Decimal | None = Field(None, ge=-180, le=180)
    asta_cita: str = Field("", max_length=2)
    pkpn_klaster: str = Field("", max_length=20)
    pkpn_program: str = Field("", max_length=200)
    mulai_uji_coba: date | None = None
    mulai_penerapan: date | None = None
    pengembangan_terbaru: date | None = None
    rancang_bangun: str = ""
    tujuan: str = ""
    manfaat: str = ""
    hasil: str = ""
    anggaran: Decimal | None = Field(None, ge=0, lt=Decimal(10) ** 13)
    sumber_anggaran: str = Field("", max_length=100)
    pic_nama: str = Field("", max_length=120)
    pic_kontak: str = Field("", max_length=60)
    catatan_internal: str = ""


class InovasiRingkas(Skema):
    id: int
    nama: str
    opd: OPDRingkas
    tahapan: str
    jenis: str
    bentuk: str
    urusan: str
    status: str
    skor_klaim: float
    skor_terverifikasi: float
    persen_terverifikasi: int
    klasifikasi_kematangan: str
    layak: bool
    diperbarui_pada: datetime


class InovasiDetail(InovasiRingkas):
    inisiator: str
    mulai_uji_coba: date | None = None
    mulai_penerapan: date | None = None
    rancang_bangun: str
    tujuan: str
    manfaat: str
    hasil: str
    anggaran: float | None = None
    sumber_anggaran: str
    pic_nama: str
    pic_kontak: str
    catatan_internal: str
    catatan_verifikasi: str
    diajukan_pada: datetime | None = None
    diverifikasi_pada: datetime | None = None
    nama_inisiator: str
    klasifikasi: str
    lintang: float | None = None
    bujur: float | None = None
    asta_cita: str
    pkpn_klaster: str
    pkpn_program: str
    pengembangan_terbaru: date | None = None
    bisa_diubah: bool
    masalah_kelayakan: list[str]
    wajib_belum_terisi: list[str]
    bukti: list[BuktiOut]


class VerifikasiInovasiIn(Skema):
    keputusan: str          # terima | revisi
    catatan: str = ""


class EksporInovasiIn(Skema):
    ids: list[int] = Field(max_length=5000)


# ----------------------------- statistik ----------------------------

class HitunganOut(Skema):
    label: str
    jumlah: int


class ProyeksiOut(Skema):
    """Proyeksi indeks inovasi.

    mode "daerah": akun Admin/Verifikator, rumus Lampiran I butir XI.B penuh (termasuk SPD dan
    syarat sebaran urusan wajib pelayanan dasar) atas seluruh inovasi daerah.

    mode "perangkat_daerah": akun operator OPD, rumus khusus Perangkat Daerah -- tanpa SPD dan
    tanpa syarat urusan wajib pelayanan dasar. Field skor_spd, skor_spd_maks, yandas_terpenuhi
    dan yandas_kurang tidak berlaku dan bernilai None; yandas_terisi/yandas_kosong kosong.
    """
    mode: str
    jumlah_inovasi: int
    pembagi: int
    kursi_kosong: int
    skor_spd: float | None = None
    skor_spd_maks: float | None = None
    rata_kematangan: float
    skor_jumlah_inovasi: float
    skor_jumlah_inovasi_maks: float
    skor_sid: float
    skor_total: float
    skor_total_maks: float
    indeks: float
    kategori: str
    yandas_terpenuhi: int | None = None
    yandas_kurang: int | None = None
    yandas_terisi: list[str] = []
    yandas_kosong: list[str] = []


class RingkasanOut(Skema):
    tahun: int
    total_inovasi: int
    layak: int
    menunggu_verifikasi: int
    terverifikasi: int
    opd_terlibat: int
    opd_belum_lapor: int
    proyeksi_klaim: ProyeksiOut
    proyeksi_terverifikasi: ProyeksiOut
    per_tahapan: list[HitunganOut]
    per_bentuk: list[HitunganOut]


class RekapOPDOut(Skema):
    opd: OPDRingkas
    jumlah: int
    terverifikasi: int
    layak: int
    rata_skor_klaim: float
    rata_skor_terverifikasi: float


class PesanOut(Skema):
    pesan: str
