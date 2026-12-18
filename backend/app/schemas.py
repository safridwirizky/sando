"""Skema permintaan/balasan API (Pydantic v2).

Nama dan bentuk bidang SAMA dengan skema Django Ninja sebelumnya: frontend React
bergantung padanya (frontend/src/types.ts). Beberapa aturan sengaja tidak diletakkan di
skema melainkan di router karena kode galatnya harus 400, bukan 422: rentang ``pilihan``
(SIPD dan SPD pemda 0-3, SPD perangkat daerah 0-4) dan kebijakan kata sandi.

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
    is_admin_opd: bool = False     # operator Admin OPD: boleh membuka/mengisi Satuan Perangkat Daerah OPD-nya
    opd: OPDRingkas | None = None


# ---------------------------- akun OPD ----------------------------

class AkunOPDIn(Skema):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(max_length=1024)
    nama_depan: str = Field("", max_length=200)
    opd_id: int
    nip: str = Field("", max_length=25)
    telepon: str = Field("", max_length=25)
    is_admin_opd: bool = False


class AkunOPDOut(Skema):
    id: int
    username: str
    nama: str
    opd: OPDRingkas
    nip: str = ""
    telepon: str = ""
    is_active: bool
    is_admin_opd: bool = False
    esa_office: bool = False       # akun ditautkan ke Esa Office (login SSO), bukan akun sandi lokal


class AdminOPDIn(Skema):
    is_admin_opd: bool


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
    parameter_0: str = ""        # uraian skor 0 dan 4 hanya terisi pada indikator SPD
    parameter_1: str
    parameter_2: str
    parameter_3: str
    parameter_4: str = ""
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
    panduan: str = ""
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
    """Satu indikator Satuan *Pemerintah* Daerah (IID kabupaten, nilai 0-3)."""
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


class NilaiSPDPDOut(Skema):
    """Satu indikator Satuan *Perangkat* Daerah (IIPD, nilai 0-4) satu PD, dengan uraian skor 0-4 dan
    verifikasinya."""
    indikator_id: int
    kode: str
    nomor: int
    variabel: str
    nama: str
    bobot: float
    wajib: bool
    parameter_0: str
    parameter_1: str
    parameter_2: str
    parameter_3: str
    parameter_4: str
    panduan: str = ""
    pilihan: int
    skor: float
    skor_maks: float
    keterangan: str = ""
    tautan: str = ""
    berkas: list[BerkasOut] = []
    verifikasi: str
    catatan_verifikator: str = ""
    diperbarui_pada: datetime | None = None


class SPDPDOut(Skema):
    """Isian Satuan Perangkat Daerah satu PD: jumlah nilai 6 indikator (maks 24) dan Skor SPD = jumlah / 24 x
    100, menurut klaim (bukti ada) dan menurut verifikasi (hanya baris yang diterima)."""
    tahun: int
    opd: OPDRingkas
    indikator: list[NilaiSPDPDOut]
    jumlah_nilai_klaim: float
    jumlah_nilai_terverifikasi: float
    jumlah_nilai_maks: float
    skor_spd_klaim: float
    skor_spd_terverifikasi: float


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
    layak: bool                  # syarat IIPD: rancang bangun 300 kata + indikator mandatori terisi
    layak_iid: bool = False      # ``layak`` dan memenuhi syarat umur IID kabupaten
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
    masalah_umur: list[str] = []     # syarat umur: hanya berlaku pada IID kabupaten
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
    """IIPD satu Perangkat Daerah/Unit Pelaksana (juknis IIPD Bab XI, diadaptasi dari IID):

        IIPD = (Skor SPD x 25,2%) + (Skor SIPD x 74,8%), skala 0-100

    Skor SPD = jumlah nilai 6 indikator Satuan Perangkat Daerah / 24 x 100. Skor SIPD = (jumlah skor 20
    indikator inovasi tahap Penerapan / MAKS(2, n) + skor Jumlah Inovasi) / 187 x 100; skor Jumlah Inovasi =
    7,6 per inovasi Penerapan, paling banyak 10 inovasi (76). Semua angka sudah dibulatkan dua desimal."""
    jumlah_inovasi: int                  # inovasi tahap Penerapan yang masuk hitungan (n)
    jumlah_inovasi_dihitung: int         # paling banyak 10
    sisa_batas_inovasi: int
    pembagi: int                         # MAKS(2, n)
    pembagi_minimal: int                 # 2
    kursi_kosong: int                    # 2 dikurangi n (paling sedikit 0)
    bukan_penerapan: int                 # inovasi Inisiatif/Uji Coba: belum dihitung
    nilai_spd: float
    nilai_spd_maks: float
    skor_spd: float
    rata_skor_sipd: float
    skor_jumlah_inovasi: float
    skor_jumlah_inovasi_maks: float
    skor_sipd_mentah: float
    skor_sipd_maks: float
    skor_sipd: float
    bobot_spd: float
    bobot_sipd: float
    kontribusi_spd: float
    kontribusi_sipd: float
    indeks: float
    kategori: str


class ProyeksiIIDOut(Skema):
    """IID Kabupaten Rote Ndao (juknis IID Kemendagri, Surat BSKDN Bab XI.B), skala 0-100:

        IID = (Skor SPD + rata-rata skor SID + skor Jumlah Inovasi) / 250 x 100

    Skor SPD = 15 indikator Satuan Pemerintah Daerah (maks 63). Rata-rata skor SID = jumlah skor 20 indikator
    tiap inovasi tahap Penerapan yang memenuhi syarat umur / MAKS(pembagi_minimal, n) (maks 111). Skor Jumlah
    Inovasi = MIN(n, 200) x 0,38 (maks 76) dan baru diberikan bila urusan wajib pelayanan dasar yang dicakup
    inovasi mencapai ``yandas_minimal``. ``pembagi_minimal`` dan ``yandas_minimal`` mengikuti tahun penilaian."""
    jumlah_inovasi: int
    pembagi: int
    pembagi_minimal: int
    kursi_kosong: int
    skor_spd: float
    skor_spd_maks: float
    rata_kematangan: float
    skor_jumlah_inovasi: float
    skor_jumlah_inovasi_maks: float
    skor_sid: float
    skor_sid_maks: float
    skor_total: float
    skor_total_maks: float
    indeks: float
    kategori: str
    yandas_terpenuhi: int
    yandas_minimal: int
    yandas_kurang: int
    yandas_terisi: list[str] = []
    yandas_kosong: list[str] = []
    bukan_penerapan: int                 # inovasi Inisiatif/Uji Coba: belum dihitung
    di_luar_jendela: int                 # inovasi Penerapan yang umurnya tidak memenuhi syarat IID
    jendela_umur: str | None = None      # mis. "1 Januari 2024 s.d. 31 Desember 2025"


class RingkasanOut(Skema):
    """Ringkasan dashboard.

    ``mode`` = "iid": admin/verifikator tanpa memilih Perangkat Daerah -- indeks yang dihitung IID Kabupaten
    (``iid_klaim``/``iid_terverifikasi``), ``opd`` kosong, hitungan inovasi mencakup seluruh daerah, dan
    ``sebaran_kategori`` berisi jumlah PD tiap kategori IIPD terverifikasi.

    ``mode`` = "iipd": operator (PD-nya sendiri) atau admin/verifikator yang memilih PD lewat ``opd_id`` --
    indeks yang dihitung IIPD PD itu (``iipd_klaim``/``iipd_terverifikasi``), ``opd`` terisi, dan seluruh
    hitungan dibatasi pada PD itu."""
    tahun: int
    mode: str
    opd: OPDRingkas | None = None
    total_inovasi: int
    layak: int
    menunggu_verifikasi: int
    terverifikasi: int
    opd_terlibat: int
    opd_belum_lapor: int
    iid_klaim: ProyeksiIIDOut | None = None
    iid_terverifikasi: ProyeksiIIDOut | None = None
    iipd_klaim: ProyeksiOut | None = None
    iipd_terverifikasi: ProyeksiOut | None = None
    sebaran_kategori: list[HitunganOut] = []
    per_tahapan: list[HitunganOut]
    per_bentuk: list[HitunganOut]


class RekapOPDOut(Skema):
    opd: OPDRingkas
    jumlah: int                       # semua inovasi PD itu
    penerapan: int                    # yang berada pada tahap Penerapan
    terverifikasi: int
    layak: int
    skor_spd_klaim: float
    skor_spd_terverifikasi: float
    skor_sipd_klaim: float
    skor_sipd_terverifikasi: float
    iipd_klaim: float
    iipd_terverifikasi: float
    kategori_klaim: str
    kategori_terverifikasi: str


class PesanOut(Skema):
    pesan: str
