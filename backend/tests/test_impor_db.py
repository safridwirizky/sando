"""Impor "Laporan Inovasi Daerah" (PDF) ke PostgreSQL: ``import-data`` -> ``app/impor_laporan.py``.

Membaca isi PDF (pdfplumber) bukan urusan berkas ini -- itu ada di ``tests/test_laporan_pdf.py`` -- jadi
``baca_pdf`` diganti fungsi yang mengembalikan (teks laporan, baris tabel indikator) buatan uji, dalam bentuk
yang sama dengan hasil aslinya. Yang diuji adalah alur yang menyimpannya: satu transaksi per berkas; berkas
yang gagal (termasuk yang gagal sesudah sebagian tulisannya terkirim) dibatalkan tanpa menghentikan berkas
berikutnya, yang tetap memakai data rujukan yang sudah dilepas dari sesi; serta ``--perbarui``, ``--dry-run``,
``--status``, ``--pengguna``, ``--opd``, dan ``--tahun``.

Perlu PostgreSQL (``TEST_DATABASE_URL``, lihat ``tests/conftest.py``); tanpa itu semua uji di sini dilewati.
"""
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app import konstanta as k
from tests.fabrik import Dunia, ambil, buat_pengguna, hitung, tahun_aktif
from tests.fabrik_cli import Jalan, jejak

Laporan = tuple[str, list[dict[str, Any]]]

URL_PERDA = "https://contoh.go.id/perda.pdf"
URL_LAMPIRAN = "https://contoh.go.id/lampiran.pdf"
URL_KEUANGAN = "https://contoh.go.id/k.pdf"

NAMA = "Sistem Pelaporan Cerdas"

TEMPLAT_LAPORAN = """\
Laporan Inovasi Daerah  Nomor Registrasi: IND-2024.0017
{baris_nama}1.2 Dibuat Oleh {dibuat_oleh}
1.3 Tahapan Inovasi Implementasi
1.4 Inisiator Inovasi Daerah OPD
1.5 Nama Inisiator {inisiator}
1.6 Jenis Inovasi Digital
1.7 Klasifikasi Inovasi Inovasi Perangkat Daerah
1.7 Bentuk Inovasi Daerah Inovasi Pelayanan Publik
1.8 Asta Cita Membangun dari desa dan dari bawah untuk pemerataan ekonomi dan pemberantasan kemiskinan
1.9 Urusan Inovasi Daerah {urusan}
1.10 Rancang Bangun dan Pokok Perubahan Yang Dilakukan Aplikasi berbasis web
1.11 Tujuan Inovasi Daerah {tujuan}
1.12 Manfaat Yang Diperoleh Laporan lebih cepat
1.13 Hasil Inovasi Waktu pelaporan turun 50%
1.14 Waktu Uji Coba Inovasi Daerah 01-02-2024
1.15 Waktu Implementasi 15/03/2024
1.16 Anggaran Rp 12.500.000,00
1.17 Profil Bisnis -
1.18 Dokumen HAKI -
1.19 Penghargaan -
1.20 Koordinat -10.7712, 123.0345
1.21 Kematangan Tinggi
2. INDIKATOR INOVASI DAERAH
"""


def laporan(nama: str | None = NAMA, *, inisiator: str = "Inspektorat", urusan: str = "Pengawasan",
            tujuan: str = "Mempercepat pelaporan", dibuat_oleh: str = "Budi Santoso (INSPEKTORAT_Budi)") -> str:
    """Teks halaman narasi laporan (butir 1.1-1.21). ``nama=None`` menghilangkan butir 1.1 sama sekali."""
    return TEMPLAT_LAPORAN.format(
        baris_nama="" if nama is None else f"1.1 Nama Inovasi {nama}\n",
        inisiator=inisiator, urusan=urusan, tujuan=tujuan, dibuat_oleh=dibuat_oleh)


def baris_laporan(dunia: Dunia, *, pilihan1: int = 3) -> list[dict[str, Any]]:
    """Baris tabel indikator seperti hasil pembacaan PDF: tiga indikator dengan pilihan yang terbaca jelas
    (1 -> ``pilihan1``, 2 -> 2, 5 -> 1), indikator kemanfaatan (18) lewat basis ukur "d" (pilihannya tak
    terbaca: 0), dan satu baris yang tidak cocok ke indikator manapun. Nomor indikator SIPD menurut juknis
    IIPD (1-20); pada Pedoman IGA indikator-indikator ini bernomor 16, 17, 20 dan 33."""
    i1, i2, i5 = (dunia.indikator_sid(n) for n in (1, 2, 5))
    parameter1 = (i1.parameter_1, i1.parameter_2, i1.parameter_3)[pilihan1 - 1]
    return [
        {"nama": i1.nama, "informasi": parameter1, "bukti": "Perda 5/2024", "tautan": [URL_PERDA, URL_LAMPIRAN]},
        {"nama": i2.nama, "informasi": i2.parameter_2, "bukti": "Tidak Tersedia", "tautan": []},
        {"nama": i5.nama, "informasi": i5.parameter_1, "bukti": "Notulen rapat", "tautan": []},
        {"nama": "Laporan keuangan tahunan", "informasi": "Cakupan 30%", "bukti": "Laporan 2023",
         "tautan": [URL_KEUANGAN]},
        {"nama": "Sesuatu yang sama sekali lain", "informasi": "x", "bukti": "y", "tautan": []},
    ]


class Pdf:
    """Folder berisi berkas ``.pdf`` kosong, dengan isi tiruan yang "dibaca" oleh ``baca_pdf`` palsu."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.isi: dict[str, Laporan | BaseException] = {}

    def buat(self, nama: str, teks: str, baris: list[dict[str, Any]]) -> Path:
        path = self.folder / nama
        path.write_bytes(b"%PDF-1.4\n")
        self.isi[nama] = (teks, baris)
        return path

    def rusak(self, nama: str, galat: BaseException) -> Path:
        """Berkas yang melempar ``galat`` ketika dibaca (PDF rusak, terenkripsi, dan sebagainya)."""
        path = self.folder / nama
        path.write_bytes(b"%PDF-1.4\n")
        self.isi[nama] = galat
        return path

    def baca(self, path: Path) -> Laporan:
        isi = self.isi[path.name]
        if isinstance(isi, BaseException):
            raise isi
        return isi


@pytest.fixture
def pdf(jalan: Jalan, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Pdf:
    """Folder PDF uji; ``baca_pdf`` diganti supaya tidak butuh pdfplumber maupun PDF sungguhan. (``jalan``
    diminta lebih dulu agar tanpa PostgreSQL uji dilewati sebelum modul aplikasi diimpor.)"""
    folder = tmp_path / "laporan"
    folder.mkdir()
    palsu = Pdf(folder)
    monkeypatch.setattr("app.impor_laporan.baca_pdf", palsu.baca)
    return palsu


async def inovasi_bernama(db: Any, nama: str) -> Any:
    from app.models import Inovasi

    return await ambil(db, Inovasi, Inovasi.nama == nama)


async def nilai_inovasi(db: Any, inovasi_id: int) -> dict[int, Any]:
    """Baris ``NilaiSID`` sebuah inovasi menurut id indikatornya, dibaca ulang dari basis data."""
    from sqlalchemy import select

    from app.models import NilaiSID

    q = select(NilaiSID).where(NilaiSID.inovasi_id == inovasi_id).execution_options(populate_existing=True)
    return {n.indikator_id: n for n in (await db.execute(q)).scalars()}


async def jumlah_tersimpan(db: Any) -> tuple[int, int]:
    """(jumlah inovasi, jumlah nilai indikator) di seluruh basis data."""
    from app.models import Inovasi, NilaiSID

    return await hitung(db, Inovasi), await hitung(db, NilaiSID)


async def administrator(db: Any) -> Any:
    return await buat_pengguna(db, "admin", peran=k.ADMIN, is_staff=True, is_superuser=True)


# ------------------------------------------------------------------ berhasil

async def test_impor_membuat_inovasi_dan_nilai_indikatornya(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    admin = await administrator(db)
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))

    h = await jalan("import-data", str(berkas))
    assert h.kode == 0 and h.galat == ""
    assert "--- laporan-a.pdf ---" in h.keluar
    assert f"  OPD: {dunia.opd['INSPEKTORAT'].nama} (kode OPD persis 'Inspektorat')" in h.keluar
    assert f"  Dibuat: '{NAMA}' (INSPEKTORAT) -- 4/20 indikator terisi, 1 dengan tautan bukti dukung otomatis" in h.keluar
    assert "RINGKASAN" in h.keluar and "  dibuat: 1" in h.keluar and f"- laporan-a.pdf ({NAMA})" in h.keluar
    assert "1 baris tabel tidak berhasil dicocokkan ke indikator manapun" in h.keluar
    assert "[laporan-a.pdf] 'Sesuatu yang sama sekali lain'" in h.keluar
    assert "1 indikator tertaut otomatis ke bukti dukung aslinya" in h.keluar
    assert "1 indikator tersimpan dengan pilihan terisi tapi TIDAK ditemukan anotasi tautan" in h.keluar
    assert "[laporan-a.pdf] 5 Bimbingan teknis inovasi" in h.keluar            # pilihan terisi, bukti disebut, tanpa tautan

    inovasi = await inovasi_bernama(db, NAMA)
    assert (inovasi.periode_id, inovasi.opd_id) == (dunia.periode.id, dunia.opd["INSPEKTORAT"].id)
    assert inovasi.status == k.TERVERIFIKASI                         # sudah teregistrasi ke BSKDN
    assert inovasi.dibuat_oleh_id == admin.id and inovasi.diverifikasi_oleh_id == admin.id
    assert (inovasi.tahapan, inovasi.inisiator, inovasi.jenis, inovasi.klasifikasi, inovasi.bentuk) == (
        "penerapan", "perangkat_daerah", "digital", "perangkat_daerah", "pelayanan_publik")
    assert (inovasi.urusan, inovasi.nama_inisiator, inovasi.asta_cita) == ("Pengawasan", "Inspektorat", "5")
    assert (inovasi.mulai_uji_coba, inovasi.mulai_penerapan) == (date(2024, 2, 1), date(2024, 3, 15))
    assert inovasi.anggaran == Decimal(12500000)
    assert (inovasi.lintang, inovasi.bujur) == (Decimal("-10.7712"), Decimal("123.0345"))
    assert inovasi.pic_nama == "Budi Santoso (INSPEKTORAT_Budi)"
    assert (inovasi.rancang_bangun, inovasi.tujuan, inovasi.hasil) == (
        "Aplikasi berbasis web", "Mempercepat pelaporan", "Waktu pelaporan turun 50%")
    assert "laporan-a.pdf" in inovasi.catatan_internal and "IND-2024.0017" in inovasi.catatan_internal

    nilai = await nilai_inovasi(db, inovasi.id)
    i1, i2, i5, i18 = (dunia.indikator_sid(n) for n in (1, 2, 5, k.NOMOR_KEMANFAATAN))
    assert set(nilai) == {i1.id, i2.id, i5.id, i18.id}
    assert [(nilai[i.id].pilihan, nilai[i.id].basis_ukur) for i in (i1, i2, i5, i18)] == [
        (3, ""), (2, ""), (1, ""), (0, "d")]
    assert [nilai[i.id].tautan for i in (i1, i2, i5, i18)] == [URL_PERDA, "", "", URL_KEUANGAN]
    # tak ada yang otomatis dianggap terverifikasi: skornya baru dihitung sesudah verifikator memeriksanya
    assert {n.verifikasi for n in nilai.values()} == {k.MENUNGGU}
    assert {n.diperbarui_oleh_id for n in nilai.values()} == {admin.id}
    assert nilai[i1.id].catatan.startswith("[Impor otomatis, keyakinan pilihan 100%]")
    assert "tautan terlampir otomatis" in nilai[i1.id].catatan and URL_LAMPIRAN in nilai[i1.id].catatan
    assert "PERLU diunggah ulang" in nilai[i5.id].catatan

    assert await jejak(db, "impor PDF (dibuat)") == [(str(inovasi.id), f"laporan-a.pdf -> {NAMA}")]


async def test_impor_tanpa_administrator_mencatat_tanpa_pembuat(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas))
    assert h.kode == 0
    inovasi = await inovasi_bernama(db, NAMA)
    assert inovasi.dibuat_oleh_id is None and inovasi.diverifikasi_oleh_id is None
    assert all(n.diperbarui_oleh_id is None for n in (await nilai_inovasi(db, inovasi.id)).values())


async def test_impor_ulang_melewati_inovasi_yang_sudah_ada(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    await jalan("import-data", str(berkas))
    sebelum = await jumlah_tersimpan(db)

    h = await jalan("import-data", str(berkas))
    assert h.kode == 0                                               # dilewati bukan kegagalan
    assert "  dilewati: 1" in h.keluar and "sudah ada (pakai --perbarui untuk menimpa)" in h.keluar
    assert await jumlah_tersimpan(db) == sebelum == (1, 4)
    assert len(await jejak(db, "impor PDF (dibuat)")) == 1 and await jejak(db, "impor PDF (diperbarui)") == []


async def test_impor_perbarui_menimpa_isian_laporan_dan_membiarkan_sisanya(
        jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    await jalan("import-data", str(berkas))
    inovasi = await inovasi_bernama(db, NAMA)
    i1, i2, i5 = (dunia.indikator_sid(n) for n in (1, 2, 5))

    # suntingan operator sesudah impor: kolom yang tidak ada di laporan, dan satu pilihan indikator
    inovasi.pic_kontak = "0812-0000"
    n2 = (await nilai_inovasi(db, inovasi.id))[i2.id]
    n2.pilihan = 3
    await db.commit()

    # laporan terbaru hanya memuat dua baris: indikator 1 (kini pilihan 1, tautan baru) dan kemanfaatan
    baris = [{**baris_laporan(dunia, pilihan1=1)[0], "tautan": ["https://contoh.go.id/baru.pdf"]},
             baris_laporan(dunia)[3]]
    pdf.buat("laporan-a.pdf", laporan(tujuan="Tujuan yang diperbarui"), baris)
    h = await jalan("import-data", str(berkas), "--perbarui")
    assert h.kode == 0 and f"  Diperbarui: '{NAMA}' (INSPEKTORAT) -- 2/20 indikator terisi" in h.keluar

    assert await jumlah_tersimpan(db) == (1, 4)                      # tidak ada baris ganda, tidak ada yang dihapus
    sesudah = await inovasi_bernama(db, NAMA)
    assert sesudah.id == inovasi.id and sesudah.tujuan == "Tujuan yang diperbarui"
    assert sesudah.pic_kontak == "0812-0000"
    nilai = await nilai_inovasi(db, inovasi.id)
    assert (nilai[i1.id].pilihan, nilai[i1.id].tautan) == (1, "https://contoh.go.id/baru.pdf")
    assert nilai[i2.id].pilihan == 3 and nilai[i5.id].pilihan == 1  # baris yang tak ada di laporan baru tak disentuh
    assert await jejak(db, "impor PDF (diperbarui)") == [(str(inovasi.id), f"laporan-a.pdf -> {NAMA}")]


# ------------------------------------------------------------------ pratinjau, status, pencatat

async def test_impor_pratinjau_tidak_menyimpan_apa_pun(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas), "--dry-run")
    assert h.kode == 0
    assert (f"  [dry-run] akan membuat '{NAMA}' (INSPEKTORAT, status=terverifikasi), "
            "4/20 indikator cocok, 1 baris tak cocok") in h.keluar
    assert "  pratinjau: 1" in h.keluar and "1 indikator pratinjau dengan pilihan terisi" in h.keluar
    assert await jumlah_tersimpan(db) == (0, 0) and await jejak(db, "impor PDF (dibuat)") == []

    await jalan("import-data", str(berkas))                          # sungguhan
    pdf.buat("laporan-a.pdf", laporan(tujuan="Tidak boleh tersimpan"), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas), "--dry-run", "--perbarui")
    assert f"[dry-run] akan memperbarui '{NAMA}'" in h.keluar
    assert (await inovasi_bernama(db, NAMA)).tujuan == "Mempercepat pelaporan"
    assert await jejak(db, "impor PDF (diperbarui)") == []


async def test_impor_dengan_status_dan_pencatat_pilihan(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    await administrator(db)
    budi = await buat_pengguna(db, "budi", peran=k.VERIFIKATOR)
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))

    h = await jalan("import-data", str(berkas), "--status", "draft", "--pengguna", "budi")
    assert h.kode == 0
    inovasi = await inovasi_bernama(db, NAMA)
    assert inovasi.status == k.DRAFT
    assert inovasi.dibuat_oleh_id == budi.id and inovasi.diverifikasi_oleh_id is None   # bukan terverifikasi
    assert all(n.diperbarui_oleh_id == budi.id for n in (await nilai_inovasi(db, inovasi.id)).values())


async def test_impor_ke_periode_yang_dipilih_dengan_katalognya_sendiri(
        jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    from sqlalchemy import select

    from app.models import Indikator, Periode

    await jalan("periode-buat", "--tahun", "2028")                   # tidak aktif; katalog 40 indikator sendiri
    periode = await ambil(db, Periode, Periode.tahun == 2028)
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))

    h = await jalan("import-data", str(berkas), "--tahun", "2028")
    assert h.kode == 0
    inovasi = await inovasi_bernama(db, NAMA)
    assert inovasi.periode_id == periode.id and await tahun_aktif(db) == [2027]
    katalog_2028 = set((await db.execute(select(Indikator.id).where(Indikator.periode_id == periode.id))).scalars())
    nilai = await nilai_inovasi(db, inovasi.id)
    assert len(nilai) == 4 and set(nilai) <= katalog_2028


async def test_impor_hanya_mencocokkan_indikator_sid_yang_aktif(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    mati = dunia.indikator_sid(5)
    mati.aktif = False
    await db.commit()
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))

    h = await jalan("import-data", str(berkas))
    assert h.kode == 0 and "/19 indikator terisi" in h.keluar
    inovasi = await inovasi_bernama(db, NAMA)
    assert mati.id not in await nilai_inovasi(db, inovasi.id)        # SPD dan indikator nonaktif tak pernah dipakai


# ------------------------------------------------------------------ berkas yang gagal

@pytest.mark.parametrize("kasus,pesan", [
    ("pindai", "tidak ada teks terbaca (PDF hasil pindai/gambar?)"),
    ("tanpa_nama", "kolom 1.1 Nama Inovasi tidak terbaca"),
    ("opd_asing", "OPD tidak dapat ditentukan"),
    ("rusak", "PDF rusak"),
])
async def test_impor_berkas_yang_gagal_dilaporkan_dan_tidak_menyimpan_apa_pun(
        jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf, kasus: str, pesan: str) -> None:
    await administrator(db)
    if kasus == "pindai":
        berkas = pdf.buat("x.pdf", "  \n", [])
    elif kasus == "tanpa_nama":
        berkas = pdf.buat("x.pdf", laporan(nama=None), baris_laporan(dunia))
    elif kasus == "opd_asing":
        berkas = pdf.buat("x.pdf", laporan(inisiator="zzzz", urusan="qqqq", dibuat_oleh="Ani"), baris_laporan(dunia))
    else:
        berkas = pdf.rusak("x.pdf", RuntimeError("PDF rusak"))

    h = await jalan("import-data", str(berkas))
    assert h.kode == 1 and "  gagal: 1" in h.keluar and pesan in h.keluar
    assert await jumlah_tersimpan(db) == (0, 0) and await jejak(db, "impor PDF (dibuat)") == []


async def test_satu_berkas_gagal_tidak_menghentikan_yang_lain(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    await administrator(db)
    pdf.buat("1-baik.pdf", laporan("Inovasi Satu"), baris_laporan(dunia))
    pdf.rusak("2-rusak.pdf", RuntimeError("PDF rusak"))
    pdf.buat("3-baik.pdf", laporan("Inovasi Tiga", urusan="Kesehatan", inisiator="Dinas Kesehatan", dibuat_oleh="Ani"),
             baris_laporan(dunia))
    pdf.buat("4-pindai.pdf", "", [])

    h = await jalan("import-data", str(pdf.folder))                  # folder: semua *.pdf, urut nama
    assert h.kode == 1                                               # ada yang gagal -> kode keluar 1
    assert "  dibuat: 2" in h.keluar and "  gagal: 2" in h.keluar
    assert "  Gagal: PDF rusak" in h.galat
    assert (await inovasi_bernama(db, "Inovasi Satu")).opd_id == dunia.opd["INSPEKTORAT"].id
    assert (await inovasi_bernama(db, "Inovasi Tiga")).opd_id == dunia.opd["DINKES"].id
    assert await jumlah_tersimpan(db) == (2, 8)


async def test_gagal_di_tengah_berkas_membatalkan_seluruh_tulisannya_dan_berkas_berikutnya_tetap_jalan(
        jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf, monkeypatch: pytest.MonkeyPatch) -> None:
    """Inovasi sudah ``flush`` dan nilai indikator pertamanya sudah ditambahkan ketika galat terjadi. Sesudah
    ``rollback`` sesi tidak boleh membawa sisa apa pun, dan data rujukan (periode, indikator, OPD, pencatat)
    yang dipakai berkas berikutnya harus masih terbaca tanpa memuat ulang (di sesi async itu ``MissingGreenlet``)."""
    from app import impor_laporan as il
    from app.models import Inovasi

    asli = il.catatan_nilai

    def catatan_rusak(info: dict[str, Any]) -> str:
        if info["informasi"] == "PICU-GALAT":
            raise RuntimeError("catatan gagal")
        return str(asli(info))

    monkeypatch.setattr(il, "catatan_nilai", catatan_rusak)
    await administrator(db)
    rusak = baris_laporan(dunia)
    rusak[1] = {**rusak[1], "informasi": "PICU-GALAT"}               # indikator 2: sesudah indikator 1 diproses
    pdf.buat("1-gagal.pdf", laporan("Inovasi Gagal Tengah"), rusak)
    pdf.buat("2-baik.pdf", laporan("Inovasi Baik"), baris_laporan(dunia))
    pdf.buat("3-baik.pdf", laporan("Inovasi Baik Juga"), baris_laporan(dunia))

    h = await jalan("import-data", str(pdf.folder))
    assert h.kode == 1 and "  Gagal: catatan gagal" in h.galat
    assert "  dibuat: 2" in h.keluar and "  gagal: 1" in h.keluar
    assert await hitung(db, Inovasi, Inovasi.nama == "Inovasi Gagal Tengah") == 0
    assert await jumlah_tersimpan(db) == (2, 8)                      # nilai milik berkas yang gagal ikut batal
    assert len(await jejak(db, "impor PDF (dibuat)")) == 2


# ------------------------------------------------------------------ OPD cadangan, sumber, dan prasyarat

async def test_opd_cadangan_dipakai_bila_inisiator_tak_dikenal(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    berkas = pdf.buat("x.pdf", laporan(inisiator="zzzz", urusan="qqqq", dibuat_oleh="Ani"), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas), "--opd", "dinkes")
    assert h.kode == 0 and "tidak cocok OPD manapun" in h.keluar
    inovasi = await inovasi_bernama(db, NAMA)
    assert inovasi.opd_id == dunia.opd["DINKES"].id and "tidak cocok OPD manapun" in inovasi.catatan_internal


async def test_sumber_campuran_folder_dan_berkas_bukan_pdf(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    pdf.buat("a.pdf", laporan("Inovasi A"), baris_laporan(dunia))
    catatan = pdf.folder / "catatan.txt"
    catatan.write_text("bukan PDF", encoding="utf-8")
    h = await jalan("import-data", str(pdf.folder), str(catatan))
    assert h.kode == 0 and f"Dilewati, bukan PDF: {catatan}" in h.galat       # folder hanya memungut *.pdf
    assert (await jumlah_tersimpan(db))[0] == 1


@pytest.mark.parametrize("opsi,pesan", [
    (["--opd", "ZZZ"], "OPD dengan kode 'ZZZ' tidak ditemukan"),
    (["--pengguna", "hantu"], "Pengguna 'hantu' tidak ditemukan."),
    (["--tahun", "2030"], "Periode 2030 belum ada"),
])
async def test_impor_prasyarat_yang_tak_terpenuhi_dihentikan_sebelum_membaca_berkas(
        jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf, opsi: list[str], pesan: str) -> None:
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas), *opsi)
    assert h.kode == 1 and pesan in h.galat and "--- laporan-a.pdf ---" not in h.keluar
    assert await jumlah_tersimpan(db) == (0, 0)


async def test_impor_tanpa_berkas_pdf_sama_sekali(jalan: Jalan, tmp_path: Path) -> None:
    bukan_pdf = tmp_path / "bukan.txt"
    bukan_pdf.write_text("x", encoding="utf-8")
    hilang = tmp_path / "tidak-ada.pdf"
    h = await jalan("import-data", str(bukan_pdf), str(hilang))
    assert h.kode == 1 and "Tidak ada berkas .pdf ditemukan dari argumen yang diberikan." in h.galat
    assert f"Dilewati, bukan PDF: {bukan_pdf}" in h.galat and f"Dilewati, bukan PDF: {hilang}" in h.galat


async def test_impor_ke_periode_tanpa_katalog_indikator(jalan: Jalan, db: Any, dunia: Dunia, pdf: Pdf) -> None:
    from app.models import Periode

    db.add(Periode(tahun=2028))
    await db.commit()
    berkas = pdf.buat("laporan-a.pdf", laporan(), baris_laporan(dunia))
    h = await jalan("import-data", str(berkas), "--tahun", "2028")
    assert h.kode == 1
    assert "Periode 2028 belum punya katalog indikator SIPD. Jalankan dulu: uv run python -m app.cli indikator-muat 2028" in h.galat
    assert await jumlah_tersimpan(db) == (0, 0)
