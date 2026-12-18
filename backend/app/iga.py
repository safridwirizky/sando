"""Katalog indikator dan mesin skor SANDO: Indeks Inovasi Daerah (IID) Kabupaten Rote Ndao dan Indeks
Inovasi Perangkat Daerah (IIPD) tiap Perangkat Daerah.

Dua indeks, satu katalog SIPD
-----------------------------
**IID** (kabupaten) mengikuti Surat Kepala BSKDN Kemendagri Nomor 400.10.11/1887/BSKDN tanggal
29 April 2026 (Bab XI.B, Lampiran II) dan dihitung untuk SELURUH daerah:

    IID = (Skor SPD + Skor SID) / 250 x 100
    Skor SPD = jumlah skor 15 indikator Satuan Pemerintah Daerah (bobot x parameter 0-3, maksimum 63)
    Skor SID = (jumlah skor 20 indikator tiap inovasi) / MAKS(pembagi minimal, n) + Skor Jumlah Inovasi
    Skor Jumlah Inovasi = MIN(n, 200) x 0,38 (maksimum 76) bila urusan wajib pelayanan dasar >= minimal,
                          selain itu 0

**IIPD** (perangkat daerah) adaptasi IID menurut juknis IIPD Rote Ndao 2026 beserta penyesuaiannya, dan
dihitung untuk SATU Perangkat Daerah atau Unit Pelaksana (UPTD, Puskesmas, SD, SMP):

    IIPD = (Skor SPD x 25,2%) + (Skor SIPD x 74,8%)                         skala 0-100
    Skor SPD  = jumlah nilai 6 indikator Satuan Perangkat Daerah (0-4 tiap indikator) / 24 x 100
    Skor SIPD = (jumlah skor 20 indikator tiap inovasi Penerapan / MAKS(2, n) + Skor Jumlah Inovasi) / 187 x 100
    Skor Jumlah Inovasi = 7,6 x MIN(n, 10)  (maksimum 76); tanpa syarat urusan wajib pelayanan dasar

Perbedaan IIPD terhadap IID: pembagi minimal 2 (bukan 12/14), n dihitung per PD, jumlah inovasi
maksimal 10 dengan bobot 7,6, tidak ada syarat sebaran urusan wajib pelayanan dasar, SPD berupa 6
indikator per PD (bukan 15 indikator daerah), kategori IIPD sendiri, dan tidak ada syarat umur inovasi.
Yang sama: 20 indikator SIPD = 20 indikator SID, hanya inovasi tahap Penerapan yang dinilai, bukti dukung,
syarat rancang bangun 300 kata, dan indikator mandatori SIPD.

Penamaan "SPD"
---------------
"SPD" dipakai untuk dua hal berbeda, jadi kodenya dibedakan (``konstanta.SPD`` dan ``konstanta.SPD_PD``):

* ``SPD``    -- Satuan *Pemerintah* Daerah (IID, 15 indikator, nilai 0-3, satu isian untuk kabupaten).
* ``SPD_PD`` -- Satuan *Perangkat* Daerah (IIPD, 6 indikator, nilai 0-4, satu isian per PD).

SIPD tetap bernama "sid" di kode dan basis data (``k.SID``, tabel ``nilai_sid`` dan ``berkas_sid``): 20
indikator yang sama dengan SID pada IID, dinomori 1-20 di aplikasi (16-35 pada Surat BSKDN).

Angka maksimum diperiksa terhadap juknis oleh ``tests/test_skor.py``; jalankan setiap kali katalog atau
konstanta di sini diubah.
"""
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import konstanta as k

# ------------------------------------------------- katalog SPD pemerintah daerah (IID, Lampiran II)
# (nomor, sub, variabel, nama, bobot, wajib, (parameter 1, parameter 2, parameter 3))
# 15 indikator (20 baris karena beberapa dipecah a/b), nilai 0-3, satu isian untuk seluruh kabupaten.
# Isi dan urutannya tidak berubah dari versi sebelum juknis IIPD.

SPD = [
    (1, "", "Institusi", "Visi dan Misi", "1", True,
     ("Kepala Daerah memiliki Misi Inovasi",
      "Kepala Daerah memiliki Visi Inovasi",
      "Kepala Daerah memiliki Misi dan Visi Inovasi")),
    (2, "a", "Institusi", "Penetapan APBD tepat waktu dalam 3 tahun terakhir", "1", False,
     ("Tepat waktu 1 tahun terakhir", "Tepat waktu 2 tahun terakhir",
      "Tepat waktu 3 tahun terakhir")),
    (2, "b", "Institusi", "Pengalokasian mandatory spending", "1", False,
     ("Memenuhi 2 komponen", "Memenuhi 3 komponen", "Memenuhi lebih dari 3 komponen")),
    (3, "", "Institusi", "Kualitas peningkatan perizinan", "1", True,
     ("\u2264 -50,32%", "-50,33% s.d. 8,16%", "\u2265 8,17%")),
    (4, "", "Institusi", "Jumlah pendapatan perkapita", "1", True,
     ("\u2264 2,04%", "2,05% s.d. 5,23%", "\u2265 5,23%")),
    (5, "a", "Institusi", "Progres penurunan Tingkat Pengangguran Terbuka", "0.75", True,
     ("\u2264 0,00", "0,01 s.d. 0,36", "\u2265 0,36")),
    (5, "b", "Institusi", "Persentase Tingkat Pengangguran Terbuka (T-1)", "0.75", True,
     ("\u2265 5,91", "2,34 s.d. 5,92", "\u2264 2,35")),
    (6, "", "Institusi", "Jumlah peningkatan investasi", "1.5", True,
     ("\u2264 -47,42%", "-47,43% s.d. 94,75%", "\u2265 94,76%")),
    (7, "", "Institusi", "Jumlah peningkatan PAD", "1.5", True,
     ("\u2264 -5,14%", "-5,15% s.d. 33,84%", "\u2265 33,85%")),
    (8, "", "Institusi", "Opini BPK", "1.5", True,
     ("TMP/Disclaimer atau TW/Adverse", "WDP/Qualified", "WTP/Unqualified")),
    (9, "", "Institusi", "Nilai capaian Lakip", "1", True,
     ("Nilai LAKIP D atau C", "Nilai LAKIP B", "Nilai LAKIP A")),
    (10, "a", "Institusi", "Progres penurunan angka kemiskinan", "0.75", True,
     ("\u2264 0,07", "0,08 s.d. 1,15", "\u2265 1,16")),
    (10, "b", "Institusi", "Persentase penduduk miskin (T-1)", "0.75", True,
     ("\u2265 13,10", "4,81 s.d. 13,11", "\u2264 4,82")),
    (11, "a", "Sumber Daya Manusia", "Peningkatan IPM dua tahun terakhir", "0.75", True,
     ("\u2264 0,55", "0,56 s.d. 0,90", "\u2265 0,90")),
    (11, "b", "Sumber Daya Manusia", "Capaian IPM tahun terakhir", "0.75", True,
     ("\u2264 69,99", "70,00 s.d. 79,99", "\u2265 80,00")),
    (12, "", "Sumber Daya Manusia", "Penghargaan bagi inovator", "2", False,
     ("Piagam penghargaan bagi inovator",
      "Piagam dan reward/insentif bagi inovator",
      "Piagam, insentif, dan mekanisme kontrol pembudayaan inovasi")),
    (13, "a", "Ekosistem Inovasi dan Kajian",
     "Jumlah rekomendasi kebijakan yang mendukung inovasi", "1", False,
     ("1-3 rekomendasi kebijakan", "4-7 rekomendasi kebijakan",
      "Lebih dari 7 rekomendasi kebijakan")),
    (13, "b", "Ekosistem Inovasi dan Kajian", "Capaian Nilai Indeks Kualitas Kebijakan", "1", False,
     ("Cukup atau Kurang", "Baik", "Unggul atau Sangat Baik")),
    (14, "", "Ekosistem Inovasi dan Kajian",
     "Rencana Induk dan Peta Jalan Pemajuan Iptek Daerah (RIPJ PID)", "1", False,
     ("Masih berbentuk rancangan", "Dokumen selesai dan disepakati",
      "Ditetapkan dalam Perkada")),
    (15, "", "Ekosistem Inovasi dan Kajian",
     "Fasilitasi Pengakuan Hak Kekayaan Intelektual atas Inovasi Daerah", "1", False,
     ("Sosialisasi HAKI", "Sosialisasi dan fasilitasi administrasi",
      "Sosialisasi, fasilitasi, dan insentif pembiayaan")),
]


# ------------------------------------------ katalog SPD perangkat daerah (IIPD, juknis Bab VIII)
# (nomor, sub, variabel, nama, bobot, wajib, (uraian skor 0, 1, 2, 3, 4), data dukung)
# 6 indikator ekosistem, nilai 0-4, satu isian untuk SETIAP Perangkat Daerah/Unit Pelaksana. Tanpa
# indikator mandatori (juknis IIPD tidak mengenalnya).

VARIABEL_SPD_PD = "Ekosistem dan Tata Kelola Inovasi"

SPD_PD = [
    (1, "", VARIABEL_SPD_PD, "Komitmen dan tata kelola inovasi", "1", False,
     ("Tidak ada bukti",
      "Rencana/pernyataan",
      "Penanggung jawab ditetapkan tetapi mekanisme belum jelas/konsisten",
      "Peran dan mekanisme jelas serta dijalankan",
      "Berjalan rutin, dievaluasi pimpinan, dan ditindaklanjuti"),
     "SK tim/penanggung jawab; surat tugas; pembagian peran; pedoman/SOP; notulen; bukti arahan dan "
     "tindak lanjut pimpinan."),
    (2, "", VARIABEL_SPD_PD, "Integrasi inovasi dalam perencanaan dan kinerja", "1", False,
     ("Tidak terkait",
      "Gagasan belum terhubung",
      "Sebagian masuk rencana tetapi target belum terukur",
      "Inovasi prioritas terkait target",
      "Capaian digunakan dalam evaluasi dan perencanaan berikutnya"),
     "Renstra/Renja atau dokumen perencanaan unit; perjanjian kinerja/rencana aksi; indikator dan "
     "laporan kinerja; matriks masalah-inovasi-output-target."),
    (3, "", VARIABEL_SPD_PD, "Dukungan pendanaan inovasi", "1", False,
     ("Tidak ada dukungan terlacak",
      "Dukungan pada satu tahun anggaran",
      "Ada pada dua tahun tetapi keterkaitan/kesinambungan belum jelas",
      "Ada pada dua tahun berturut-turut dan terkait jelas",
      "Ada dua tahun berturut-turut, pelaksanaan terbukti, dievaluasi dan/atau direncanakan berlanjut"),
     "DPA tahun berjalan dan satu tahun sebelumnya; bagian program/kegiatan/subkegiatan/keluaran dan "
     "mata belanja yang mendukung inovasi; bukti realisasi jika tersedia. Untuk sekolah/Puskesmas dapat "
     "menggunakan dokumen anggaran relevan dan sah. Untuk penilaian tahun 2026, dua tahun anggaran yang "
     "diperiksa adalah DPA 2025 dan DPA 2026; DPA Perangkat Daerah pengampu dapat dipakai untuk Unit "
     "Pelaksana bila dukungan kepada unit/inovasinya dapat ditelusuri. Nilai berdasarkan keterlacakan "
     "dan kesinambungan, bukan nominal."),
    (4, "", VARIABEL_SPD_PD, "Dukungan sumber daya dan kapasitas aparatur", "1", False,
     ("Tidak ada",
      "Rencana atau bergantung pada individu",
      "Dukungan sebagian",
      "Personel/sarana utama dan pembinaan tersedia",
      "Kebutuhan dan kapasitas dikembangkan berkala serta dievaluasi"),
     "Surat tugas/daftar pelaksana; pelatihan/pendampingan; sarana, teknologi, data dan bukti "
     "pemanfaatannya. Di sekolah mencakup pendidik/tenaga kependidikan; di Puskesmas mencakup tenaga "
     "kesehatan/pendukung."),
    (5, "", VARIABEL_SPD_PD, "Kolaborasi dan budaya inovasi", "1", False,
     ("Tidak ada",
      "Kegiatan insidental",
      "Mekanisme/kolaborasi terbatas",
      "Ruang gagasan dan kolaborasi berkala",
      "Kolaborasi dan pembelajaran rutin serta hasilnya digunakan"),
     "Penjaringan ide; forum/klinik inovasi; notulen/daftar hadir; kerja sama lintas bidang atau mitra; "
     "berbagi pembelajaran; penghargaan/pengakuan inovator."),
    (6, "", VARIABEL_SPD_PD, "Evaluasi dan keberlanjutan ekosistem inovasi", "1", False,
     ("Tidak ada",
      "Pemantauan informal tanpa catatan",
      "Evaluasi belum teratur/tindak lanjut belum jelas",
      "Portofolio dipantau berkala dan pengampu ditetapkan",
      "Evaluasi memperbaiki ekosistem dan menjaga kesinambungan/alih pengetahuan"),
     "Instrumen/laporan pemantauan; daftar inovasi dan status; kendala/tindak lanjut; dokumentasi "
     "pembelajaran; pengampu dan rencana keberlanjutan."),
]

# ------------------------------------------------------------------ katalog SIPD (Bab IX)
# (nomor, sub, variabel, nama, bobot, wajib, (parameter 1, 2, 3), bukti dukung)
# Nomor 1-20 = nomor 16-35 pada Pedoman IGA 2026. ``wajib`` (indikator mandatori) diwarisi dari SID.

SID = [
    (1, "", "Infrastruktur", "Regulasi Inovasi Daerah", "3", True,
     ("SK Kepala Daerah atau keputusan Kepala Perangkat Daerah atas nama Kepala Daerah",
      "Peraturan Kepala Daerah", "Peraturan Daerah"),
     "Halaman depan dan halaman yang memuat nama inovasi pada regulasi yang berlaku dan sesuai tahun "
     "penerapan."),
    (2, "", "Infrastruktur", "Ketersediaan dan peran SDM terhadap inovasi", "2", True,
     ("1-10 orang", "11-30 orang", "Lebih dari 30 orang"),
     "SK/surat tugas/surat perintah yang mencantumkan personel dan peran masing-masing."),
    (3, "", "Infrastruktur", "Dukungan anggaran", "2", False,
     ("Anggaran penerapan tersedia pada satu tahun dari periode T-2/T-1/T-0",
      "Tersedia pada dua tahun berturut-turut", "Tersedia pada T-2, T-1, dan T-0"),
     "DPA atau dokumen anggaran dengan program/kegiatan dan mata belanja penerapan inovasi diberi "
     "tanda. Sekolah dapat memakai BOSP; sektor kesehatan dapat memakai BOK/JKN sesuai aturan."),
    (4, "", "Kecanggihan Produk", "Alat kerja", "2", False,
     ("Manual/non-elektronik", "Didukung perangkat elektronik",
      "Didukung sistem daring/online atau kecerdasan buatan"),
     "Foto kegiatan/alat, tangkapan layar sistem atau aplikasi, dan tautan bila tersedia."),
    (5, "", "Infrastruktur", "Bimbingan teknis inovasi", "1", False,
     ("1 kali dalam 3 tahun terakhir", "2 kali dalam 3 tahun terakhir",
      "3 kali atau lebih dalam 3 tahun terakhir"),
     "Surat tugas/undangan, daftar hadir, sertifikat atau bukti transfer pengetahuan. Sertifikat "
     "minimal satu."),
    (6, "", "Infrastruktur", "Integrasi program dan kegiatan inovasi dalam RKPD", "2", False,
     ("Tercantum pada RKPD T-1 atau T-2", "Tercantum pada RKPD T-1 dan T-2",
      "Tercantum pada RKPD T-0, T-1, dan T-2"),
     "Bagian RKPD yang memuat program/kegiatan. Dokumen setara dapat berupa RKAS (sekolah), RUK/RPK "
     "(Puskesmas), atau RBA (BLUD)."),
    (7, "", "Output Pengetahuan dan Teknologi", "Keterlibatan aktor inovasi", "1", False,
     ("Melibatkan 3 aktor termasuk pelaksana", "Melibatkan 4 aktor", "Melibatkan 5 aktor atau lebih"),
     "SK, kerja sama, hibah/CSR, publikasi media, atau bukti forum masyarakat. Aktor dapat berasal dari "
     "akademisi, bisnis, komunitas, pemerintah, dan media."),
    (8, "", "Output Pengetahuan dan Teknologi", "Pelaksana inovasi daerah", "1", False,
     ("Ada pelaksana tetapi tidak ditetapkan dengan surat penugasan/SK",
      "Ditetapkan dengan surat penugasan/perintah Kepala Perangkat Daerah atau setara",
      "Ditetapkan dengan SK/surat Kepala Daerah atau SK Kepala Perangkat Daerah atas nama Kepala "
      "Daerah"),
     "SK, surat tugas, atau surat perintah. Untuk unit dapat berupa penugasan kepala Puskesmas atau "
     "kepala sekolah sesuai ketentuan."),
    (9, "", "Output Pengetahuan dan Teknologi", "Jejaring inovasi", "1", False,
     ("Melibatkan 2 perangkat daerah", "3-4 perangkat daerah", "5 perangkat daerah atau lebih"),
     "SK, surat penugasan/perintah, atau dokumen lain yang membuktikan keterlibatan perangkat daerah."),
    (10, "", "Output Pengetahuan dan Teknologi", "Sosialisasi Inovasi Daerah", "1", False,
     ("Foto kegiatan yang berlatar belakang spanduk kegiatan inovasi",
      "Konten melalui media sosial atau pemberitaan yang dikeluarkan oleh pemda",
      "Media berita (bukan milik pemerintah daerah)"),
     "Pilih bukti kegiatan penyebarluasan informasi kebijakan inovasi daerah. Dibuktikan dengan "
     "dokumentasi dan publikasi (foto kegiatan/seminar/display pameran inovasi atau screenshot konten pada "
     "media sosial/website atau pemberitaan media massa cetak/elektronik) (jpeg/jpg/png). Dokumen "
     "diperkenankan dikeluarkan pada T-0."),
    (11, "", "Kecepatan Bisnis Proses", "Pedoman teknis", "1", False,
     ("Buku manual", "Pedoman elektronik", "Pedoman yang dapat diakses secara daring"),
     "Manual book/buku petunjuk, tangkapan layar, serta tautan publikasi pedoman."),
    (12, "", "Kecepatan Bisnis Proses", "Kemudahan informasi layanan", "1", False,
     ("Informasi melalui 1 dari 4 metode", "Melalui 2 metode", "Melalui 3 metode atau lebih"),
     "Bukti metode manual/langsung, hotline, media sosial, dan layanan online melalui "
     "situs/aplikasi/AI."),
    (13, "", "Kecepatan Bisnis Proses", "Kemudahan proses inovasi yang dihasilkan", "2", False,
     ("Hasil diperoleh dalam 6 hari atau lebih", "2-5 hari", "1 hari"),
     "SOP yang mencantumkan tahapan dan durasi layanan, disahkan pejabat berwenang."),
    (14, "", "Kecepatan Bisnis Proses", "Penyelesaian layanan pengaduan", "1", False,
     ("Rasio penyelesaian 50% atau kurang, atau tidak ada pengaduan", "51%-90%", "91% atau lebih"),
     "Rekap pengaduan, rasio penyelesaian, tangkapan layar kanal, dan dokumentasi tindak lanjut."),
    (15, "", "Kecanggihan Produk", "Layanan Terintegrasi", "2", False,
     ("Digital: informasi lewat website/sosial media/web aplikasi/aplikasi mobile yang berjalan terpisah. "
      "Nondigital: layanan inovasi berjalan tersendiri (independen)",
      "Digital: terintegrasi dalam satu portal pada unit organisasi bersangkutan. Nondigital: terintegrasi "
      "dengan layanan lain pada program atau kegiatan lain dalam satu unit organisasi atau satu urusan "
      "pemerintahan",
      "Digital: web aplikasi/aplikasi mobile yang layanannya sudah terintegrasi dengan unit organisasi "
      "lain. Nondigital: terintegrasi dengan layanan pada unit organisasi lain atau dalam lebih dari satu "
      "urusan pemerintahan"),
     "Pilih sub indikator yang sesuai dengan jenis inovasi (digital dan nondigital). a. Sub indikator "
     "digital: dibuktikan dengan screenshot dan/atau tautan web aplikasi/aplikasi mobile/superApps "
     "layanan inovasi pada bagian beranda/halaman depan dan bagian proses layanan atau layanan lainnya "
     "yang terintegrasi (jpg/jpeg/png); contoh: tergabung dalam superApps layanan publik. b. Sub indikator "
     "nondigital: dibuktikan dengan dokumen/foto kegiatan yang menggambarkan integrasi layanan; contoh: "
     "tergabung dalam mal pelayanan publik. Contoh skor 1: peningkatan layanan lewat jemput bola. Contoh "
     "skor 2: Jagaboy Boyolali (layanan dalam satu portal inspektorat); dinas kesehatan memakai aplikasi "
     "milik Kemenkes pada salah satu tahapannya; lebih dari satu inovasi dari satu dinas dilaksanakan "
     "terintegrasi. Contoh skor 3: Jaki, Tangerang Live, Depok Single Window, Jogja Smart Service, Tahu "
     "Sumedang, Sapa Warga, Ragem; penanganan stunting oleh dinas kesehatan, dinas PMD, dan dinas sosial "
     "dalam satu koordinasi."),
    (16, "", "Kecanggihan Produk", "Replikasi", "3", False,
     ("Direplikasi 1 kali di daerah lain", "Direplikasi 2 kali di daerah berbeda",
      "Direplikasi 3 kali di daerah berbeda"),
     "PKS/MoU, dokumen replikasi, surat korespondensi, atau pernyataan dari daerah yang "
     "mereplikasi. Adopsi internal dicatat sebagai praktik baik lokal tetapi tidak menggantikan bukti "
     "replikasi ke daerah lain."),
    (17, "", "Kecepatan Bisnis Proses", "Kecepatan penciptaan inovasi", "2", True,
     ("9 bulan atau lebih", "5-8 bulan", "1-4 bulan"),
     "Proposal/laporan yang menunjukkan tahapan dan waktu penciptaan atau pengembangan inovasi."),
    (18, "", "Jumlah Inovasi dan Hasil Kreatif", "Kemanfaatan inovasi", "3", True,
     ("Penerima manfaat 1-200 orang", "Penerima manfaat 201-500 orang",
      "Penerima manfaat 501 orang atau lebih"),
     "Daftar/tangkapan layar penerima manfaat; data unit sasaran; laporan belanja/keuangan; rekap "
     "produk; atau analisis tren. Gunakan data pada unit penerima manfaat tempat inovasi "
     "dilaksanakan."),
    (19, "", "Jumlah Inovasi dan Hasil Kreatif", "Monitoring dan evaluasi inovasi daerah", "2", False,
     ("Laporan monev internal", "Pengukuran kepuasan pengguna/Survei Kepuasan Masyarakat",
      "Monev eksternal berdasarkan penelitian/kajian/analisis"),
     "Laporan monev internal, hasil survei/testimoni, atau laporan penelitian/kajian eksternal."),
    (20, "", "Jumlah Inovasi dan Hasil Kreatif", "Video inovasi daerah", "4", True,
     ("Video memuat 1-2 unsur", "Video memuat 3-4 unsur", "Video memuat kelima unsur"),
     "Video maksimal 5 menit, memuat latar belakang, penjaringan ide, pemilihan ide, manfaat, dan "
     "dampak inovasi."),
]

# Nomor SIPD (1-20) = nomor SID Pedoman IGA 2026 (16-35) dikurangi ini. Dipakai migrasi data lama.
SELISIH_NOMOR_SID = 15

# Indikator SIPD yang bukti dukungnya lazim berupa surat/dokumen resmi (SK, surat penugasan,
# undangan bimtek, DPA, ...): formulir menampilkan kolom nomor dan tanggal surat/dokumen tambahan.
INDIKATOR_PERLU_DOKUMEN = [1, 2, 3, 5, 6, 7, 8, 9, 13, 16]

# ------------------------- ekstensi berkas bukti dukung -------------------------
# Bukti dukung menurut juknis bisa berupa dokumen (PDF) atau foto/tangkapan layar. Indikator SIPD yang
# bukti dukungnya foto/tangkapan layar (kolom "Panduan Pengisian" Lampiran II: 4, 10, 11, 12, 14, 15, 18)
# juga menerima JPG/PNG; Video inovasi daerah (20) hanya menerima berkas video.
# SPD pemerintah daerah: dokumen kebijakan/legal tingkat daerah, selalu PDF. SPD perangkat daerah:
# dokumen atau foto kegiatan/sarana.
EKSTENSI_SPD = ["pdf"]
EKSTENSI_SPD_PD = ["pdf", "jpg", "jpeg", "png"]
EKSTENSI_SID_DEFAULT = ["pdf"]
EKSTENSI_SID_GAMBAR = ["pdf", "jpg", "jpeg", "png"]
EKSTENSI_SID_VIDEO = ["mp4", "mov", "avi", "mkv", "webm", "wmv", "m4v", "3gp", "mpeg", "mpg"]

INDIKATOR_SID_VIDEO = [20]
INDIKATOR_SID_GAMBAR = [4, 10, 11, 12, 14, 15, 18]


def ekstensi_sid_diizinkan(nomor_indikator: int) -> list[str]:
    """Ekstensi berkas yang diterima untuk satu indikator SIPD (nomor lokal 1-20)."""
    if nomor_indikator in INDIKATOR_SID_VIDEO:
        return EKSTENSI_SID_VIDEO
    if nomor_indikator in INDIKATOR_SID_GAMBAR:
        return EKSTENSI_SID_GAMBAR
    return EKSTENSI_SID_DEFAULT


# Basis ukur alternatif indikator 18 (Kemanfaatan inovasi), Lampiran II butir 33 IID a-f. Operator memilih
# tepat satu basis -- tiap basis punya ambang parameter 1-3 sendiri, tidak bisa dicampur.
BASIS_KEMANFAATAN = [
    ("a", "Jumlah penerima manfaat (orang)"),
    ("b", "Cakupan unit penerima manfaat (persentase dari unit sasaran)"),
    ("c", "Efisiensi belanja sebelum dan sesudah inovasi"),
    ("d", "Penambahan pendapatan sebelum dan sesudah inovasi"),
    ("e", "Jumlah produk yang dihasilkan atau diperjualbelikan"),
    ("f", "Tren kinerja positif dalam periode pengukuran"),
]

PARAMETER_KEMANFAATAN = {
    "a": ("Cakupan penerima manfaat 1-200 orang",
          "Cakupan penerima manfaat 201-500 orang",
          "Cakupan penerima manfaat 501 orang atau lebih"),
    "b": ("Cakupan unit penerima manfaat 5,00% s.d. 20,00% dari unit sasaran",
          "Cakupan unit penerima manfaat 20,01% s.d. 50,00% dari unit sasaran",
          "Cakupan unit penerima manfaat di atas 50,00% dari unit sasaran"),
    "c": ("Efisiensi belanja sebesar 0,01% - 10,00%",
          "Efisiensi belanja sebesar 10,01% - 20,00%",
          "Efisiensi belanja sebesar 20,01% - 30,00%"),
    "d": ("Penambahan pendapatan sebesar 0,01% - 9,99%",
          "Penambahan pendapatan sebesar 10,00% - 19,99%",
          "Penambahan pendapatan sebesar ≥20%"),
    "e": ("Jumlah produk dihasilkan/diperjualbelikan 1-100 barang",
          "Jumlah produk dihasilkan/diperjualbelikan 101-200 barang",
          "Jumlah produk dihasilkan/diperjualbelikan lebih dari 200 barang"),
    "f": ("Tren kinerja positif dalam 1 periode waktu pengukuran",
          "Tren kinerja positif dalam 2 periode waktu pengukuran",
          "Tren kinerja positif dalam 3 periode waktu pengukuran"),
}

# --------------------------- konstanta IID (kabupaten) ---------------------------

MAKS_PILIHAN = 3                      # parameter SPD pemda dan SIPD/SID bernilai 1-3 (SPD pemda 0-3)
MAKS_SPD = Decimal("63")              # jumlah bobot 15 indikator SPD pemda x 3
MAKS_SID_INDIKATOR = Decimal("111")   # jumlah bobot 20 indikator SIPD/SID x 3
MAKS_JUMLAH_INOVASI = Decimal("76")
MAKS_TOTAL = Decimal("250")           # 63 + 111 + 76

BOBOT_JUMLAH_INOVASI = Decimal("0.38")
BATAS_INOVASI = 200

# Parameter IID tiap tahun penilaian (Surat BSKDN 400.10.11/1887/BSKDN, Bab XIV Prognosis 2025-2029):
# tahun -> (pembagi minimal rata-rata kematangan, minimal urusan wajib pelayanan dasar).
PARAMETER_IID_TAHUNAN = {
    2025: (10, 3),
    2026: (12, 5),
    2027: (14, 6),
    2028: (16, 6),
    2029: (18, 6),
}
# Bawaan kolom ``periode.pembagi_minimal`` / ``min_urusan_yandas`` bila tahun periode tidak diketahui:
# nilai siklus 2027, siklus yang dikonfigurasi aplikasi ini sejak awal (seluruh 6 urusan wajib terpenuhi).
PEMBAGI_MINIMAL = 14
MIN_URUSAN_YANDAS = 6

URUSAN_YANDAS = [
    "Pendidikan",
    "Kesehatan",
    "Pekerjaan Umum dan Penataan Ruang",
    "Perumahan Rakyat dan Kawasan Permukiman",
    "Ketenteraman, Ketertiban Umum, dan Perlindungan Masyarakat",
    "Sosial",
]

# (batas bawah nilai IID dua desimal, kategori) -- Bab XI.B. Nilai 0 = "Tidak Dapat Dinilai".
KATEGORI = [
    (Decimal("65.01"), "Sangat Inovatif"),
    (Decimal("40.01"), "Inovatif"),
    (Decimal("0.01"), "Kurang Inovatif"),
]
KATEGORI_TIDAK_DINILAI = "Tidak Dapat Dinilai"
DAFTAR_KATEGORI_IID = [nama for _, nama in KATEGORI] + [KATEGORI_TIDAK_DINILAI]

# --------------------------- konstanta IIPD (perangkat daerah) ---------------------------

MAKS_PILIHAN_SPD_PD = 4               # indikator Satuan Perangkat Daerah bernilai 0-4
JUMLAH_INDIKATOR_SPD_PD = len(SPD_PD)
MAKS_NILAI_SPD_PD = Decimal(JUMLAH_INDIKATOR_SPD_PD * MAKS_PILIHAN_SPD_PD)   # 24: pembagi Skor SPD

PEMBAGI_MINIMAL_PD = 2                # MAKS(2, n): tiap PD dianggap punya paling tidak 2 inovasi Penerapan
BOBOT_JUMLAH_INOVASI_PD = Decimal("7.6")   # per inovasi tahap Penerapan
BATAS_INOVASI_PD = 10                 # inovasi yang dihitung paling banyak
MAKS_JUMLAH_INOVASI_PD = Decimal("76")
MAKS_SIPD = MAKS_SID_INDIKATOR + MAKS_JUMLAH_INOVASI_PD                  # 187: pembagi normalisasi SIPD

BOBOT_SPD = Decimal("0.252")          # 25,2%
BOBOT_SIPD = Decimal("0.748")         # 74,8%

# (batas atas nilai IIPD dua desimal, kategori) -- juknis IIPD Bab XI. Nilai 20,00 masih
# "Belum Berkembang"; "Kurang Inovatif" mulai dari lebih dari 20,00, dan seterusnya.
KATEGORI_IIPD = [
    (Decimal("20.00"), "Belum Berkembang"),
    (Decimal("40.00"), "Kurang Inovatif"),
    (Decimal("60.00"), "Cukup Inovatif"),
    (Decimal("80.00"), "Inovatif"),
    (Decimal("100.00"), "Sangat Inovatif"),
]
DAFTAR_KATEGORI_IIPD = [nama for _, nama in KATEGORI_IIPD]


# ------------------------------ perhitungan -------------------------------

def _desimal(nilai: Any) -> Decimal:
    return nilai if isinstance(nilai, Decimal) else Decimal(str(nilai))


def bulatkan(nilai: Any, digit: int = 2) -> Decimal:
    """Pembulatan ke ``digit`` desimal, setengah ke atas (seperti Excel), bukan setengah-genap."""
    return _desimal(nilai).quantize(Decimal(1).scaleb(-digit), rounding=ROUND_HALF_UP)


def maks_pilihan(aspek: str) -> int:
    """Pilihan/parameter tertinggi sebuah aspek: 4 untuk SPD perangkat daerah, 3 untuk lainnya."""
    return MAKS_PILIHAN_SPD_PD if aspek == k.SPD_PD else MAKS_PILIHAN


def skor_baris(bobot: Any, pilihan: int, maks: int = MAKS_PILIHAN) -> Decimal:
    """Satu baris indikator: bobot dikali parameter terpilih (0 bila belum diisi), ``maks`` = pilihan
    tertinggi aspeknya (3 untuk SPD pemda dan SIPD, 4 untuk SPD perangkat daerah)."""
    p = max(0, min(int(pilihan or 0), maks))
    return _desimal(bobot) * p


def parameter_iid(tahun: int) -> tuple[int, int]:
    """(pembagi minimal, minimal urusan yandas) IID tahun penilaian ``tahun`` menurut tabel prognosis.
    Tahun di luar 2025-2029 memakai tahun terdekat yang diketahui."""
    ada = sorted(PARAMETER_IID_TAHUNAN)
    return PARAMETER_IID_TAHUNAN[min(max(tahun, ada[0]), ada[-1])]


def jendela_penerapan(tahun: int) -> tuple[date, date]:
    """Rentang waktu penerapan awal/pengembangan terbaru inovasi yang boleh dinilai IID tahun ``tahun``:
    1 Januari ``tahun``-2 sampai 31 Desember ``tahun``-1 (inovasi berumur paling lama 2 tahun; untuk
    2026: 2024-2025, untuk 2027: 2025-2026). Hanya berlaku untuk IID; IIPD tidak mensyaratkan umur."""
    return date(tahun - 2, 1, 1), date(tahun - 1, 12, 31)


# ---- IID (kabupaten) ----

def kategori(iid: Any) -> str:
    """Kategori IID dari nilai akhir; dibandingkan pada nilai yang sudah dibulatkan dua desimal,
    sama dengan angka yang tampil di layar dan laporan."""
    nilai = bulatkan(iid)
    for batas, nama in KATEGORI:
        if nilai >= batas:
            return nama
    return KATEGORI_TIDAK_DINILAI


def skor_jumlah_inovasi(n: int, urusan_yandas_terpenuhi: int, *,
                        min_urusan: int = MIN_URUSAN_YANDAS) -> Decimal:
    """Indikator Jumlah Inovasi IID: nol bila urusan wajib pelayanan dasar yang terpenuhi kurang dari
    ``min_urusan``; selain itu MIN(n, 200) x 0,38.

    Ini pasal yang paling mahal: kehilangan seluruh 76 poin, atau 30,4% dari skor maksimum, hanya
    karena sebaran urusan tidak terpenuhi."""
    if urusan_yandas_terpenuhi < min_urusan:
        return Decimal("0")
    return min(max(n, 0), BATAS_INOVASI) * BOBOT_JUMLAH_INOVASI


def hitung_indeks(skor_spd: Any, skor_sid_tiap_inovasi: Sequence[Any], urusan_yandas_terpenuhi: int, *,
                  pembagi_minimal: int = PEMBAGI_MINIMAL,
                  min_urusan: int = MIN_URUSAN_YANDAS) -> dict[str, Any]:
    """Menghitung IID kabupaten (Surat BSKDN Bab XI.B).

    skor_spd                 : total skor 15 indikator SPD pemerintah daerah (0-63)
    skor_sid_tiap_inovasi    : skor 20 indikator SIPD/SID (0-111) tiap inovasi tahap Penerapan
    urusan_yandas_terpenuhi  : jumlah urusan wajib pelayanan dasar yang terisi
    pembagi_minimal, min_urusan : parameter tahun penilaian (``parameter_iid``; disimpan per periode)
    """
    skor = [_desimal(s) for s in skor_sid_tiap_inovasi]
    n = len(skor)
    pembagi = max(pembagi_minimal, n)
    rata = sum(skor, Decimal(0)) / pembagi if pembagi else Decimal(0)

    skor_jumlah = skor_jumlah_inovasi(n, urusan_yandas_terpenuhi, min_urusan=min_urusan)
    skor_sid = rata + skor_jumlah
    spd = _desimal(skor_spd)
    skor_total = spd + skor_sid
    iid = skor_total / MAKS_TOTAL * 100

    return {
        "jumlah_inovasi": n,
        "pembagi": pembagi,
        "pembagi_minimal": pembagi_minimal,
        "skor_spd": bulatkan(spd),
        "skor_spd_maks": MAKS_SPD,
        "rata_kematangan": bulatkan(rata),
        "skor_jumlah_inovasi": bulatkan(skor_jumlah),
        "skor_jumlah_inovasi_maks": MAKS_JUMLAH_INOVASI,
        "skor_sid": bulatkan(skor_sid),
        "skor_sid_maks": MAKS_SID_INDIKATOR + MAKS_JUMLAH_INOVASI,
        "skor_total": bulatkan(skor_total),
        "skor_total_maks": MAKS_TOTAL,
        "indeks": bulatkan(iid),
        "kategori": kategori(iid),
        "yandas_terpenuhi": urusan_yandas_terpenuhi,
        "yandas_minimal": min_urusan,
        "yandas_kurang": max(0, min_urusan - urusan_yandas_terpenuhi),
        "kursi_kosong": max(0, pembagi_minimal - n),
    }


def potensi_tambahan(skor_spd: Any, skor_sid_tiap_inovasi: Sequence[Any], urusan_yandas_terpenuhi: int,
                     skor_inovasi_baru: Any, *, pembagi_minimal: int = PEMBAGI_MINIMAL,
                     min_urusan: int = MIN_URUSAN_YANDAS) -> Decimal:
    """Berapa poin IID yang didapat bila satu inovasi lagi ditambahkan.

    Selama jumlah inovasi masih di bawah pembagi minimal, menambah inovasi hampir selalu
    menguntungkan: pembagi tidak berubah, sehingga skor rata-rata ikut naik."""
    sebelum = hitung_indeks(skor_spd, skor_sid_tiap_inovasi, urusan_yandas_terpenuhi,
                            pembagi_minimal=pembagi_minimal, min_urusan=min_urusan)
    sesudah = hitung_indeks(skor_spd, [*skor_sid_tiap_inovasi, skor_inovasi_baru], urusan_yandas_terpenuhi,
                            pembagi_minimal=pembagi_minimal, min_urusan=min_urusan)
    return sesudah["indeks"] - sebelum["indeks"]


# ---- IIPD (perangkat daerah) ----

def kategori_iipd(iipd: Any) -> str:
    """Kategori IIPD dari nilai akhir; dibandingkan pada nilai yang sudah dibulatkan dua desimal,
    sama dengan angka yang tampil di layar dan laporan."""
    nilai = bulatkan(iipd)
    for batas, nama in KATEGORI_IIPD:
        if nilai <= batas:
            return nama
    return KATEGORI_IIPD[-1][1]


def skor_spd_pd(jumlah_nilai: Any) -> Decimal:
    """Skor SPD = (jumlah nilai 6 indikator / 24) x 100, pada skala 0-100."""
    jumlah = min(max(_desimal(jumlah_nilai), Decimal(0)), MAKS_NILAI_SPD_PD)
    return jumlah / MAKS_NILAI_SPD_PD * 100


def skor_jumlah_inovasi_pd(jumlah_penerapan: int) -> Decimal:
    """Indikator Jumlah Inovasi IIPD: 7,6 per inovasi tahap Penerapan, paling tinggi 76 (10 inovasi).
    Tanpa syarat sebaran urusan wajib pelayanan dasar (aturan itu dihapus pada IIPD)."""
    return min(max(jumlah_penerapan, 0), BATAS_INOVASI_PD) * BOBOT_JUMLAH_INOVASI_PD


def hitung_iipd(jumlah_nilai_spd: Any, skor_sid_tiap_inovasi: Sequence[Any]) -> dict[str, Any]:
    """Menghitung IIPD satu Perangkat Daerah/Unit Pelaksana (juknis IIPD Bab XI, diadaptasi dari IID).

    jumlah_nilai_spd      : jumlah nilai 6 indikator SPD perangkat daerah (0-24)
    skor_sid_tiap_inovasi : skor 20 indikator SIPD (0-111) tiap inovasi tahap Penerapan milik PD itu

    Skor 20 indikator PD itu = JUMLAH skor inovasinya / MAKS(2, n), n = jumlah inovasi Penerapan PD itu
    (IID memakai MAKS(12, n) pada 2026): PD dengan satu inovasi tetap dibagi 2, jadi inovasi
    tunggal tidak otomatis mendongkrak rata-rata. Komponen dihitung dengan presisi penuh dan hanya
    hasil akhirnya yang dibulatkan dua desimal."""
    skor = [_desimal(s) for s in skor_sid_tiap_inovasi]
    n = len(skor)
    pembagi = max(PEMBAGI_MINIMAL_PD, n)
    rata = sum(skor, Decimal(0)) / pembagi
    skor_jml = skor_jumlah_inovasi_pd(n)
    sipd_mentah = rata + skor_jml
    spd = skor_spd_pd(jumlah_nilai_spd)
    sipd = sipd_mentah / MAKS_SIPD * 100
    iipd = spd * BOBOT_SPD + sipd * BOBOT_SIPD
    return {
        "jumlah_inovasi": n,
        "jumlah_inovasi_dihitung": min(n, BATAS_INOVASI_PD),
        "sisa_batas_inovasi": max(0, BATAS_INOVASI_PD - n),
        "pembagi": pembagi,
        "pembagi_minimal": PEMBAGI_MINIMAL_PD,
        "kursi_kosong": max(0, PEMBAGI_MINIMAL_PD - n),
        "nilai_spd": bulatkan(min(max(_desimal(jumlah_nilai_spd), Decimal(0)), MAKS_NILAI_SPD_PD)),
        "nilai_spd_maks": MAKS_NILAI_SPD_PD,
        "skor_spd": bulatkan(spd),
        "rata_skor_sipd": bulatkan(rata),
        "skor_jumlah_inovasi": bulatkan(skor_jml),
        "skor_jumlah_inovasi_maks": MAKS_JUMLAH_INOVASI_PD,
        "skor_sipd_mentah": bulatkan(sipd_mentah),
        "skor_sipd_maks": MAKS_SIPD,
        "skor_sipd": bulatkan(sipd),
        "bobot_spd": BOBOT_SPD * 100,
        "bobot_sipd": BOBOT_SIPD * 100,
        "kontribusi_spd": bulatkan(spd * BOBOT_SPD),
        "kontribusi_sipd": bulatkan(sipd * BOBOT_SIPD),
        "indeks": bulatkan(iipd),
        "kategori": kategori_iipd(iipd),
    }


# ------------------- klasifikasi kematangan per inovasi -------------------
# Bukan bagian dari juknis -- konvensi internal untuk memantau kesiapan tiap inovasi berdasarkan skor
# SIPD-nya sendiri (skala 0-111), terpisah dari kategori IID/IIPD 0-100 di atas.

KLASIFIKASI_KEMATANGAN = [
    ("danger", "Skor Rendah", 0, 65),
    ("warning", "Skor Sedang", 66, 84),
    ("hijau", "Skor Tinggi", 85, 111),
]


def klasifikasi_kematangan(skor_sid: Any) -> str:
    """Kode klasifikasi ('danger'/'warning'/'hijau') dari skor SIPD satu inovasi (0-111)."""
    nilai = _desimal(skor_sid)
    for kode, _label, _bawah, atas in KLASIFIKASI_KEMATANGAN:
        if nilai <= atas:
            return kode
    return "hijau"
