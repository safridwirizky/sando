export interface OPD {
  id: number;
  kode: string;
  nama: string;
  singkatan?: string;
  aktif?: boolean;
}

export interface UserProfile {
  id: number;
  username: string;
  nama: string;
  peran: 'admin' | 'verifikator' | 'operator';
  bisa_verifikasi: boolean;
  // Operator Admin OPD: satu-satunya operator yang boleh membuka dan mengisi halaman Satuan
  // Perangkat Daerah milik OPD-nya. Selalu false untuk admin/verifikator (mereka tidak memerlukannya).
  is_admin_opd: boolean;
  opd?: OPD | null;
}

export interface AkunOPD {
  id: number;
  username: string;
  nama: string;
  opd: OPD;
  nip?: string;
  telepon?: string;
  is_active: boolean;
  is_admin_opd: boolean;
  // Akun ditautkan ke Esa Office (login SSO), bukan akun dengan sandi lokal.
  esa_office: boolean;
}

export interface Periode {
  id: number;
  tahun: number;
  window_buka?: string | null;
  window_tutup?: string | null;
  aktif: boolean;
}

// Indikator aktif periode berjalan. Kode aspek di basis data:
//   'sid'    = Satuan Inovasi (20 indikator, parameter 1-3): SID pada IID, SIPD pada IIPD;
//   'spd'    = Satuan Pemerintah Daerah (IID kabupaten, 15 indikator/20 baris, nilai 0-3);
//   'spd_pd' = Satuan Perangkat Daerah (IIPD, 6 indikator, nilai 0-4: parameter_0 .. parameter_4).
export interface Indikator {
  id: number;
  aspek: 'spd' | 'spd_pd' | 'sid';
  nomor: number;
  kode: string;
  variabel: string;
  nama: string;
  bobot: number;
  wajib: boolean;
  parameter_0?: string;
  parameter_1: string;
  parameter_2: string;
  parameter_3: string;
  parameter_4?: string;
  panduan?: string;
}

export interface BerkasFile {
  id: number;
  url: string;
  nama_asli: string;
  diunggah_pada: string;
}

export interface NilaiBukti {
  indikator_id: number;
  kode: string;
  nomor: number;
  variabel: string;
  nama_indikator: string;
  bobot: number;
  wajib: boolean;
  parameter_1: string;
  parameter_2: string;
  parameter_3: string;
  panduan?: string; // petunjuk bukti dukung menurut juknis
  pilihan: number; // 0, 1, 2, 3
  basis_ukur?: string;
  skor: number;
  skor_maks: number;
  catatan?: string;
  tautan?: string;
  nomor_dokumen?: string;
  tanggal_dokumen?: string | null;
  berkas: BerkasFile[];
  verifikasi: 'menunggu' | 'diterima' | 'ditolak';
  catatan_verifikator?: string;
  diperbarui_pada?: string | null;
}

export interface InovasiRingkas {
  id: number;
  nama: string;
  tahapan: 'inisiatif' | 'uji_coba' | 'penerapan';
  jenis: 'digital' | 'non_digital';
  bentuk: 'tata_kelola' | 'pelayanan_publik' | 'lainnya';
  urusan: string;
  status: 'draft' | 'diajukan' | 'revisi' | 'terverifikasi';
  opd: OPD;
  skor_klaim: number;
  skor_terverifikasi: number;
  persen_terverifikasi: number;
  klasifikasi_kematangan: 'danger' | 'warning' | 'hijau';
  // Syarat IIPD: rancang bangun 300 kata dan indikator mandatori SIPD terisi.
  layak: boolean;
  // `layak` dan memenuhi syarat umur IID kabupaten (diterapkan dalam jendela dua tahun penilaian).
  layak_iid: boolean;
  diperbarui_pada: string;
}

export interface InovasiDetail extends InovasiRingkas {
  inisiator: string;
  nama_inisiator?: string;
  klasifikasi: string;
  lintang?: number | null;
  bujur?: number | null;
  asta_cita?: string;
  pkpn_klaster?: string;
  pkpn_program?: string;
  mulai_uji_coba?: string | null;
  mulai_penerapan?: string | null;
  pengembangan_terbaru?: string | null;
  rancang_bangun: string;
  tujuan: string;
  manfaat: string;
  hasil: string;
  anggaran?: number | null;
  sumber_anggaran?: string;
  pic_nama?: string;
  pic_kontak?: string;
  catatan_internal?: string;
  catatan_verifikasi?: string;
  diajukan_pada?: string | null;
  diverifikasi_pada?: string | null;
  bisa_diubah: boolean;
  masalah_kelayakan: string[];
  // Syarat umur IID kabupaten. Tidak berlaku untuk IIPD, jadi hanya ditampilkan kepada admin/verifikator.
  masalah_umur: string[];
  wajib_belum_terisi: string[];
  bukti: NilaiBukti[];
}

// ---------------------------------------------------------------------------------------------
// Satuan Pemerintah Daerah (SPD) -- IID kabupaten. Nilai 0-3, satu isian per periode untuk seluruh
// kabupaten, diisi verifikator/admin (GET/PUT /api/spd).
// ---------------------------------------------------------------------------------------------
export interface NilaiSPD {
  indikator_id: number;
  kode: string;
  variabel: string;
  nama: string;
  bobot: number;
  wajib: boolean;
  parameter_1: string;
  parameter_2: string;
  parameter_3: string;
  pilihan: number;
  skor: number;
  skor_maks: number;
  keterangan: string;
  tautan: string;
  berkas: BerkasFile[];
}

// ---------------------------------------------------------------------------------------------
// Satuan Perangkat Daerah (SPD per OPD) -- IIPD. Nilai 0-4, satu isian per Perangkat Daerah, diisi
// Admin OPD dan diperiksa verifikator (GET/PUT /api/spd-opd).
// ---------------------------------------------------------------------------------------------
export interface NilaiSPDPD {
  indikator_id: number;
  kode: string;
  nomor: number;
  variabel: string;
  nama: string;
  bobot: number;
  wajib: boolean;
  parameter_0: string;
  parameter_1: string;
  parameter_2: string;
  parameter_3: string;
  parameter_4: string;
  panduan?: string;
  pilihan: number; // 0 .. 4
  skor: number; // nilai yang terhitung (0 bila belum ada berkas/tautan)
  skor_maks: number; // 4
  keterangan: string;
  tautan: string;
  berkas: BerkasFile[];
  verifikasi: 'menunggu' | 'diterima' | 'ditolak';
  catatan_verifikator?: string;
  diperbarui_pada?: string | null;
}

// Jawaban GET /api/spd-opd: 6 indikator Satuan Perangkat Daerah satu OPD dan skor SPD-nya (0-100).
export interface SPDPDData {
  tahun: number;
  opd: OPD;
  indikator: NilaiSPDPD[];
  jumlah_nilai_klaim: number;
  jumlah_nilai_terverifikasi: number;
  jumlah_nilai_maks: number; // 24
  skor_spd_klaim: number;
  skor_spd_terverifikasi: number;
}

export type KategoriIIPD =
  | 'Belum Berkembang'
  | 'Kurang Inovatif'
  | 'Cukup Inovatif'
  | 'Inovatif'
  | 'Sangat Inovatif';

export type KategoriIID = 'Sangat Inovatif' | 'Inovatif' | 'Kurang Inovatif' | 'Tidak Dapat Dinilai';

// IIPD satu Perangkat Daerah/Unit Pelaksana (juknis IIPD Bab XI):
// indeks = skor_spd x bobot_spd% + skor_sipd x bobot_sipd%, skala 0-100.
export interface ProyeksiIIPD {
  jumlah_inovasi: number; // inovasi tahap Penerapan yang ikut dihitung (n)
  jumlah_inovasi_dihitung: number; // paling banyak 10
  sisa_batas_inovasi: number;
  pembagi: number; // MAKS(2, n)
  pembagi_minimal: number; // 2
  kursi_kosong: number; // 2 dikurangi n (paling sedikit 0)
  bukan_penerapan: number; // inovasi yang tidak ikut karena belum tahap Penerapan
  nilai_spd: number; // jumlah nilai 6 indikator Satuan Perangkat Daerah
  nilai_spd_maks: number; // 24
  skor_spd: number; // 0-100
  rata_skor_sipd: number; // jumlah skor 20 indikator seluruh inovasi / pembagi (maks 111)
  skor_jumlah_inovasi: number;
  skor_jumlah_inovasi_maks: number; // 76
  skor_sipd_mentah: number; // rata + jumlah inovasi
  skor_sipd_maks: number; // 187
  skor_sipd: number; // 0-100
  bobot_spd: number; // 25.2 (persen)
  bobot_sipd: number; // 74.8 (persen)
  kontribusi_spd: number;
  kontribusi_sipd: number;
  indeks: number; // IIPD 0-100
  kategori: KategoriIIPD | string;
}

// IID Kabupaten Rote Ndao (juknis IID Kemendagri, Bab XI.B):
// indeks = (skor_spd + rata_kematangan + skor_jumlah_inovasi) / skor_total_maks x 100.
export interface ProyeksiIID {
  jumlah_inovasi: number; // inovasi Penerapan yang memenuhi syarat umur dan ikut dihitung (n)
  pembagi: number; // MAKS(pembagi_minimal, n)
  pembagi_minimal: number; // mengikuti tahun penilaian (2026: 12)
  kursi_kosong: number;
  skor_spd: number; // 15 indikator Satuan Pemerintah Daerah (maks 63)
  skor_spd_maks: number;
  rata_kematangan: number; // rata-rata skor SID (maks 111)
  skor_jumlah_inovasi: number; // MIN(n, 200) x 0,38; NOL bila urusan pelayanan dasar kurang
  skor_jumlah_inovasi_maks: number; // 76
  skor_sid: number;
  skor_sid_maks: number; // 187
  skor_total: number;
  skor_total_maks: number; // 250
  indeks: number; // IID 0-100
  kategori: KategoriIID | string;
  yandas_terpenuhi: number;
  yandas_minimal: number;
  yandas_kurang: number;
  yandas_terisi: string[];
  yandas_kosong: string[];
  bukan_penerapan: number;
  di_luar_jendela: number; // inovasi Penerapan yang umurnya tidak memenuhi syarat IID
  jendela_umur?: string | null; // mis. "1 Januari 2025 s.d. 31 Desember 2026"
}

export interface RingkasanStatistik {
  tahun: number;
  // 'iid': admin/verifikator tanpa memilih PD -- yang dihitung IID Kabupaten (iid_klaim/iid_terverifikasi)
  //        dan sebaran_kategori berisi jumlah PD tiap kategori IIPD.
  // 'iipd': operator (PD-nya sendiri) atau admin/verifikator yang memilih satu PD -- yang dihitung IIPD PD
  //        itu (iipd_klaim/iipd_terverifikasi), `opd` terisi.
  mode: 'iid' | 'iipd';
  opd?: OPD | null;
  total_inovasi: number;
  layak: number;
  menunggu_verifikasi: number;
  terverifikasi: number;
  opd_terlibat: number;
  opd_belum_lapor: number;
  iid_klaim: ProyeksiIID | null;
  iid_terverifikasi: ProyeksiIID | null;
  iipd_klaim: ProyeksiIIPD | null;
  iipd_terverifikasi: ProyeksiIIPD | null;
  sebaran_kategori: { label: string; jumlah: number }[];
  per_tahapan: { label: string; jumlah: number }[];
  per_bentuk: { label: string; jumlah: number }[];
}

export interface RekapOPD {
  opd: OPD;
  jumlah: number;
  penerapan: number;
  terverifikasi: number;
  layak: number;
  skor_spd_klaim: number;
  skor_spd_terverifikasi: number;
  skor_sipd_klaim: number;
  skor_sipd_terverifikasi: number;
  iipd_klaim: number;
  iipd_terverifikasi: number;
  kategori_klaim: KategoriIIPD | string;
  kategori_terverifikasi: KategoriIIPD | string;
}
