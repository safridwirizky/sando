import {
  UserProfile,
  RingkasanStatistik,
  InovasiRingkas,
  InovasiDetail,
  OPD,
  NilaiSPD,
  NilaiSPDPD,
  SPDPDData,
  RekapOPD,
  AkunOPD,
} from './types';

export const URUSAN = [
  'Pendidikan',
  'Kesehatan',
  'Pekerjaan Umum dan Penataan Ruang',
  'Perumahan Rakyat dan Kawasan Permukiman',
  'Ketenteraman, Ketertiban Umum, dan Perlindungan Masyarakat',
  'Sosial',
  'Tenaga Kerja',
  'Pemberdayaan Perempuan dan Perlindungan Anak',
  'Pangan',
  'Pertanahan',
  'Lingkungan Hidup',
  'Administrasi Kependudukan dan Pencatatan Sipil',
  'Pemberdayaan Masyarakat dan Desa',
  'Pengendalian Penduduk dan Keluarga Berencana',
  'Perhubungan',
  'Komunikasi dan Informatika',
  'Koperasi, Usaha Kecil, dan Menengah',
  'Penanaman Modal',
  'Kepemudaan dan Olah Raga',
  'Kebudayaan',
  'Perpustakaan',
  'Kearsipan',
  'Kelautan dan Perikanan',
  'Pariwisata',
  'Pertanian',
  'Kehutanan',
  'Energi dan Sumber Daya Mineral',
  'Perdagangan',
  'Perindustrian',
  'Transmigrasi',
  'Fungsi Penunjang / Sekretariat / Perencanaan',
];

// Indikator SIPD 18 "Kemanfaatan Inovasi" (juknis IIPD Bab IX butir 18) punya 6 basis
// ukur alternatif -- OPD memilih tepat satu, tiap basis punya ambang
// parameter 1-3 sendiri (lihat PARAMETER_KEMANFAATAN di bawah). Nomor ini harus sama
// dengan konstanta.NOMOR_KEMANFAATAN di backend.
export const NOMOR_KEMANFAATAN = 18;

export const BASIS_KEMANFAATAN: { kode: string; label: string }[] = [
  { kode: 'a', label: 'Jumlah penerima manfaat (orang)' },
  { kode: 'b', label: 'Cakupan unit penerima manfaat (persentase dari unit sasaran)' },
  { kode: 'c', label: 'Efisiensi belanja sebelum dan sesudah inovasi' },
  { kode: 'd', label: 'Penambahan pendapatan sebelum dan sesudah inovasi' },
  { kode: 'e', label: 'Jumlah produk yang dihasilkan atau diperjualbelikan' },
  { kode: 'f', label: 'Tren kinerja positif dalam periode pengukuran' },
];

export const PARAMETER_KEMANFAATAN: Record<string, [string, string, string]> = {
  a: [
    'Cakupan penerima manfaat 1-200 orang',
    'Cakupan penerima manfaat 201-500 orang',
    'Cakupan penerima manfaat 501 orang atau lebih',
  ],
  b: [
    'Cakupan unit penerima manfaat 5,00% s.d. 20,00% dari unit sasaran',
    'Cakupan unit penerima manfaat 20,01% s.d. 50,00% dari unit sasaran',
    'Cakupan unit penerima manfaat di atas 50,00% dari unit sasaran',
  ],
  c: [
    'Efisiensi belanja sebesar 0,01% - 10,00%',
    'Efisiensi belanja sebesar 10,01% - 20,00%',
    'Efisiensi belanja sebesar 20,01% - 30,00%',
  ],
  d: [
    'Penambahan pendapatan sebesar 0,01% - 9,99%',
    'Penambahan pendapatan sebesar 10,00% - 19,99%',
    'Penambahan pendapatan sebesar ≥20%',
  ],
  e: [
    'Jumlah produk dihasilkan/diperjualbelikan 1-100 barang',
    'Jumlah produk dihasilkan/diperjualbelikan 101-200 barang',
    'Jumlah produk dihasilkan/diperjualbelikan lebih dari 200 barang',
  ],
  f: [
    'Tren kinerja positif dalam 1 periode waktu pengukuran',
    'Tren kinerja positif dalam 2 periode waktu pengukuran',
    'Tren kinerja positif dalam 3 periode waktu pengukuran',
  ],
};

// Indikator SIPD (nomor 1-20) yang bukti dukungnya lazim berupa surat/dokumen resmi
// (SK, surat penugasan, undangan bimtek, DPA, dsb) -- untuk baris ini modal menampilkan
// kolom nomor dan tanggal surat/dokumen tambahan. Harus sama persis dengan
// iga.INDIKATOR_PERLU_DOKUMEN di backend.
export const INDIKATOR_PERLU_DOKUMEN = [1, 2, 3, 5, 6, 7, 8, 9, 13, 16];

// Ekstensi berkas yang diterima. Satuan Pemerintah Daerah (IID): PDF saja. Satuan Perangkat Daerah
// (IIPD): dokumen atau foto. SIPD/SID: default PDF saja, kecuali indikator yang bukti dukungnya
// foto/tangkapan layar (PDF atau gambar) dan indikator 20 (Video inovasi daerah, wajib video).
// Harus sama persis dengan iga.EKSTENSI_SPD, iga.EKSTENSI_SPD_PD dan iga.ekstensi_sid_diizinkan() di
// backend -- pengecekan yang sesungguhnya tetap dilakukan di server, ini cuma untuk atribut
// `accept` dan pesan bantuan di formulir.
export const EKSTENSI_SPD = ['pdf'];
export const EKSTENSI_SPD_PD = ['pdf', 'jpg', 'jpeg', 'png'];
export const EKSTENSI_SID_DEFAULT = ['pdf'];
export const EKSTENSI_SID_GAMBAR = ['pdf', 'jpg', 'jpeg', 'png'];
export const EKSTENSI_SID_VIDEO = ['mp4', 'mov', 'avi', 'mkv', 'webm', 'wmv', 'm4v', '3gp', 'mpeg', 'mpg'];
const INDIKATOR_SID_VIDEO = [20];
const INDIKATOR_SID_GAMBAR = [4, 10, 11, 12, 14, 15, 18];

export function ekstensiSidDiizinkan(nomorIndikator: number): string[] {
  if (INDIKATOR_SID_VIDEO.includes(nomorIndikator)) return EKSTENSI_SID_VIDEO;
  if (INDIKATOR_SID_GAMBAR.includes(nomorIndikator)) return EKSTENSI_SID_GAMBAR;
  return EKSTENSI_SID_DEFAULT;
}

export function acceptBerkas(ekstensi: string[]): string {
  return ekstensi.map((e) => `.${e}`).join(',');
}

// Klasifikasi kematangan per inovasi berdasarkan skor_klaim SIPD-nya sendiri (0-111) --
// bukan bagian juknis, konvensi internal untuk memantau kesiapan tiap inovasi. Ambang
// batasnya harus sama persis dengan iga.KLASIFIKASI_KEMATANGAN di backend.
export const KLASIFIKASI_KEMATANGAN: Record<
  'danger' | 'warning' | 'hijau',
  { label: string; deskripsi: string; badge: string; dot: string; solid: string }
> = {
  danger: {
    label: 'Skor Rendah',
    deskripsi: 'Skor 0 - 65',
    badge: 'bg-rose-100 text-rose-800 border-rose-200',
    dot: 'bg-rose-500',
    solid: 'bg-rose-500 text-white',
  },
  warning: {
    label: 'Skor Sedang',
    deskripsi: 'Skor 66 - 84',
    badge: 'bg-amber-100 text-amber-800 border-amber-200',
    dot: 'bg-amber-500',
    solid: 'bg-amber-500 text-white',
  },
  hijau: {
    label: 'Skor Tinggi',
    deskripsi: 'Skor 85 - 111',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    dot: 'bg-emerald-500',
    solid: 'bg-emerald-500 text-white',
  },
};

// Kategori IIPD (juknis Bab XI). Nama harus sama dengan iga.DAFTAR_KATEGORI_IIPD di backend; nilai
// 20,00 masih "Belum Berkembang", "Kurang Inovatif" mulai dari lebih dari 20,00, dan seterusnya.
export interface MetaKategori {
  label: string;
  rentang: string;
  badge: string; // pil pada latar terang
  bar: string; // batang/titik
  teks: string;
}

export const DAFTAR_KATEGORI_IIPD: MetaKategori[] = [
  {
    label: 'Belum Berkembang',
    rentang: '0 – 20',
    badge: 'bg-rose-100 text-rose-800 border-rose-300',
    bar: 'bg-rose-500',
    teks: 'text-rose-600',
  },
  {
    label: 'Kurang Inovatif',
    rentang: '> 20 – 40',
    badge: 'bg-orange-100 text-orange-800 border-orange-300',
    bar: 'bg-orange-500',
    teks: 'text-orange-600',
  },
  {
    label: 'Cukup Inovatif',
    rentang: '> 40 – 60',
    badge: 'bg-amber-100 text-amber-800 border-amber-300',
    bar: 'bg-amber-500',
    teks: 'text-amber-600',
  },
  {
    label: 'Inovatif',
    rentang: '> 60 – 80',
    badge: 'bg-sky-100 text-sky-800 border-sky-300',
    bar: 'bg-sky-500',
    teks: 'text-sky-600',
  },
  {
    label: 'Sangat Inovatif',
    rentang: '> 80 – 100',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-300',
    bar: 'bg-emerald-500',
    teks: 'text-emerald-600',
  },
];

const KATEGORI_TAK_DIKENAL: MetaKategori = {
  label: '-',
  rentang: '',
  badge: 'bg-slate-100 text-slate-700 border-slate-300',
  bar: 'bg-slate-400',
  teks: 'text-slate-500',
};

export function metaKategori(nama: string | null | undefined): MetaKategori {
  return DAFTAR_KATEGORI_IIPD.find((m) => m.label === nama) ?? { ...KATEGORI_TAK_DIKENAL, label: nama || '-' };
}

// Kategori IID Kabupaten (juknis IID Kemendagri Bab XI.B). Nama harus sama dengan iga.DAFTAR_KATEGORI_IID
// di backend; batas bawah memakai nilai IID yang sudah dibulatkan dua desimal.
export const DAFTAR_KATEGORI_IID: MetaKategori[] = [
  {
    label: 'Sangat Inovatif',
    rentang: '≥ 65,01',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-300',
    bar: 'bg-emerald-500',
    teks: 'text-emerald-600',
  },
  {
    label: 'Inovatif',
    rentang: '≥ 40,01',
    badge: 'bg-sky-100 text-sky-800 border-sky-300',
    bar: 'bg-sky-500',
    teks: 'text-sky-600',
  },
  {
    label: 'Kurang Inovatif',
    rentang: '≥ 0,01',
    badge: 'bg-amber-100 text-amber-800 border-amber-300',
    bar: 'bg-amber-500',
    teks: 'text-amber-600',
  },
  {
    label: 'Tidak Dapat Dinilai',
    rentang: '0',
    badge: 'bg-slate-100 text-slate-700 border-slate-300',
    bar: 'bg-slate-400',
    teks: 'text-slate-500',
  },
];

export function metaKategoriIID(nama: string | null | undefined): MetaKategori {
  return DAFTAR_KATEGORI_IID.find((m) => m.label === nama) ?? { ...KATEGORI_TAK_DIKENAL, label: nama || '-' };
}

// Bilangan dengan koma desimal Indonesia: 25,2 -> "25,2"; 72.6 -> "72,60" (dua desimal).
export function angka(nilai: number | null | undefined, desimal = 2): string {
  if (nilai === null || nilai === undefined || Number.isNaN(nilai)) return '-';
  return nilai.toLocaleString('id-ID', { minimumFractionDigits: desimal, maximumFractionDigits: desimal });
}

// Kosong berarti origin yang sama (proxy Vite dev, atau Nginx di produksi).
const API_BASE = import.meta.env.VITE_API_URL || '';

const getHeaders = () => {
  const token = localStorage.getItem('simonda_token');
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
};

const getAuthHeader = (): Record<string, string> => {
  const token = localStorage.getItem('simonda_token');
  return token ? { Authorization: `Bearer ${token}` } : {};
};

// Backend (FastAPI) membalas galat sebagai {"detail": "pesan"} atau, untuk galat
// validasi, {"detail": [{"msg": "...", ...}, ...]}.
async function extractError(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((d: any) => d.msg || JSON.stringify(d)).join('; ');
    }
    return data.message || fallback;
  } catch {
    return fallback;
  }
}

// Penanda sesi dari Esa Office (SSO). Disimpan di browser ini saja.
const KUNCI_VIA_ESA = 'simonda_via_esa';      // '1': sesi SANDO ini berasal dari login Esa Office
const KUNCI_ULANG_ESA = 'simonda_esa_ulang';  // '1': login Esa Office berikutnya wajib minta kata sandi lagi

// Menghapus sesi SANDO di browser ini. Sesi di Esa Office sendiri tetap hidup, jadi
// bila sesi ini berasal dari Esa Office, login Esa Office berikutnya meminta kata
// sandi lagi (prompt=login): di komputer bersama, pengguna berikutnya tidak boleh
// langsung masuk sebagai pengguna sebelumnya.
function hapusSesiLokal(): void {
  try {
    if (localStorage.getItem(KUNCI_VIA_ESA) === '1') localStorage.setItem(KUNCI_ULANG_ESA, '1');
    localStorage.removeItem(KUNCI_VIA_ESA);
  } catch {
    /* penyimpanan diblokir: lewati */
  }
  localStorage.removeItem('simonda_token');
}

export async function fetchProfile(): Promise<UserProfile | null> {
  const token = localStorage.getItem('simonda_token');
  if (!token) return null;
  try {
    const res = await fetch(`${API_BASE}/api/auth/saya`, { headers: getHeaders() });
    if (!res.ok) {
      hapusSesiLokal();
      return null;
    }
    return await res.json();
  } catch {
    return null;
  }
}

export async function login(username: string, password: string): Promise<UserProfile> {
  const res = await fetch(`${API_BASE}/api/auth/masuk`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    throw new Error(await extractError(res, 'Login gagal'));
  }
  const data = await res.json();
  localStorage.setItem('simonda_token', data.akses);
  try {
    localStorage.removeItem(KUNCI_VIA_ESA); // sesi ini lokal, bukan dari Esa Office
  } catch {
    /* penyimpanan diblokir: lewati */
  }

  const profile = await fetchProfile();
  if (!profile) {
    localStorage.removeItem('simonda_token');
    throw new Error('Gagal memuat profil setelah masuk.');
  }
  return profile;
}

export async function logout(): Promise<void> {
  hapusSesiLokal();
}

// ---------------------------------------------------------------------------
// Masuk lewat Esa Office (OpenID Connect). Seluruh alurnya terjadi di backend:
// frontend hanya mengarahkan browser ke /api/auth/esa/mulai, lalu menukar tiket
// sekali pakai yang dibawa kembali di fragmen alamat (#esa_tiket=...) dengan JWT
// SANDO. Kata sandi Esa Office tidak pernah melewati SANDO, dan rahasia klien OIDC
// hanya ada di server.
//
// Tiket itu hanya sah bagi browser yang memulai login. Sebelum berangkat, frontend
// membuat `verifier` acak yang disimpan di sessionStorage tab ini saja, dan hanya
// SHA-256-nya (tantangan) yang dikirim ke backend. Tiket baru bisa ditukar bila
// disertai verifier-nya. Tanpa ini, orang yang punya akun Esa Office bisa mengirim
// tautan berisi tiketnya sendiri ke korban dan membuat korban masuk sebagai dirinya.
// ---------------------------------------------------------------------------

const KUNCI_VERIFIER_ESA = 'simonda_esa_verifier'; // sessionStorage, bukan localStorage: hanya tab ini

export interface OpsiMasuk {
  esa_office: boolean;   // tombol "Masuk dengan Esa Office" ditampilkan
  login_lokal: boolean;  // false: kata sandi lokal hanya untuk administrator
}

// Backend lama atau tak terjangkau: tampil seperti sebelum ada SSO (hanya form lokal).
export async function fetchOpsiMasuk(): Promise<OpsiMasuk> {
  const pembatal = new AbortController();
  const timer = window.setTimeout(() => pembatal.abort(), 5000);
  try {
    const res = await fetch(`${API_BASE}/api/auth/opsi`, { signal: pembatal.signal });
    if (!res.ok) throw new Error(String(res.status));
    const d = await res.json();
    return { esa_office: d.esa_office === true, login_lokal: d.login_lokal !== false };
  } catch {
    return { esa_office: false, login_lokal: true };
  } finally {
    window.clearTimeout(timer);
  }
}

function base64Url(bytes: Uint8Array): string {
  let s = '';
  bytes.forEach((b) => {
    s += String.fromCharCode(b);
  });
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

// Mengarahkan browser ke Esa Office lewat backend. Melempar Error (pesan siap tampil)
// bila browser tidak bisa menyiapkan verifier: Web Crypto hanya ada di halaman https://
// (atau localhost), dan sessionStorage bisa saja diblokir.
export async function mulaiLoginEsa(): Promise<void> {
  let tantangan: string;
  try {
    const verifier = base64Url(window.crypto.getRandomValues(new Uint8Array(32)));
    const hash = await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    tantangan = base64Url(new Uint8Array(hash));
    window.sessionStorage.setItem(KUNCI_VERIFIER_ESA, verifier);
  } catch {
    throw new Error(
      'Browser ini tidak dapat memulai masuk lewat Esa Office. Buka SANDO lewat alamat https:// dan pastikan penyimpanan sesi browser tidak diblokir.',
    );
  }

  let ulang = false;
  try {
    ulang = localStorage.getItem(KUNCI_ULANG_ESA) === '1';
  } catch {
    /* penyimpanan diblokir: lewati */
  }
  const q = new URLSearchParams({ tantangan });
  if (ulang) q.set('ulang', '1');
  window.location.assign(`${API_BASE}/api/auth/esa/mulai?${q.toString()}`);
}

// Backend hanya mengirim kode galat yang tetap; teks yang tampil ditentukan di sini,
// sehingga isi alamat (yang bisa dibuat siapa saja) tidak pernah tampil sebagai pesan.
const PESAN_GALAT_ESA: Record<string, string> = {
  dibatalkan: 'Masuk dibatalkan.',
  kedaluwarsa: 'Sesi masuk kedaluwarsa atau tidak cocok. Mulai lagi dari tombol Masuk dengan Esa Office.',
  tidak_tersedia:
    'Esa Office sedang tidak dapat dihubungi atau belum dikonfigurasi dengan benar. Coba lagi sebentar lagi; bila berulang, hubungi administrator.',
  opd_tidak_dikenal: 'Perangkat daerah Anda di Esa Office belum terdaftar di SANDO. Hubungi administrator.',
  akun_nonaktif: 'Akun Anda dinonaktifkan di SANDO. Hubungi administrator.',
  belum_ditautkan:
    'Akun verifikator/admin dengan NIP ini dibuat di SANDO dengan kata sandi lokal dan belum ditautkan ke Esa Office. Hubungi administrator.',
  identitas_tidak_lengkap: 'Data akun Esa Office Anda belum lengkap (nama atau perangkat daerah). Hubungi administrator.',
  akun_ganda: 'Ditemukan lebih dari satu akun SANDO untuk identitas ini. Hubungi administrator.',
  tiket: 'Tiket masuk tidak valid atau sudah kedaluwarsa. Ulangi masuk dengan Esa Office.',
  gagal: 'Masuk lewat Esa Office gagal. Coba lagi.',
};

export function pesanGalatEsa(kode: string): string {
  return Object.prototype.hasOwnProperty.call(PESAN_GALAT_ESA, kode) ? PESAN_GALAT_ESA[kode] : PESAN_GALAT_ESA.gagal;
}

export type HasilEsa = { tiket: string } | { galat: string } | null;

// Setelah login di Esa Office, backend mengalihkan browser ke frontend dengan #esa_tiket=...
// atau #esa_galat=.... Dibaca SEKALI saat modul dimuat, lalu fragmen langsung dibuang dari
// bilah alamat dan riwayat (tiket tidak boleh tertinggal di sana). Membaca sekali juga
// mencegah tiket dipakai dua kali oleh React StrictMode, yang menjalankan efek dua kali.
function bacaFragmenEsa(): HasilEsa {
  try {
    const p = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    const tiket = p.get('esa_tiket');
    const galat = p.get('esa_galat');
    if (!tiket && !galat) return null;
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    if (tiket) return { tiket };
    try {
      window.sessionStorage.removeItem(KUNCI_VERIFIER_ESA); // login gagal: verifier-nya tak terpakai lagi
    } catch {
      /* penyimpanan diblokir: lewati */
    }
    return { galat: galat as string };
  } catch {
    return null;
  }
}

export const hasilEsaAwal: HasilEsa = bacaFragmenEsa();

// Menukar tiket sekali pakai (berlaku semenit) dengan JWT SANDO, hasilnya sama dengan login lokal.
export async function selesaikanLoginEsa(tiket: string): Promise<UserProfile> {
  // Verifier hanya ada di tab yang memulai login dan hanya dipakai sekali. Tanpanya,
  // tiket ini bukan hasil login yang dimulai di sini (mis. tautan kiriman orang lain),
  // jadi tidak perlu dikirim ke server sama sekali.
  let verifier: string | null = null;
  try {
    verifier = window.sessionStorage.getItem(KUNCI_VERIFIER_ESA);
    window.sessionStorage.removeItem(KUNCI_VERIFIER_ESA);
  } catch {
    /* penyimpanan diblokir: verifier tetap null */
  }
  if (!verifier) throw new Error(PESAN_GALAT_ESA.tiket);

  const res = await fetch(`${API_BASE}/api/auth/esa/tukar`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tiket, verifier }),
  });
  if (!res.ok) {
    throw new Error(await extractError(res, PESAN_GALAT_ESA.tiket));
  }
  const data = await res.json();
  localStorage.setItem('simonda_token', data.akses);
  try {
    localStorage.setItem(KUNCI_VIA_ESA, '1');
    localStorage.removeItem(KUNCI_ULANG_ESA); // sudah login ulang di Esa Office; tidak perlu memaksa lagi
  } catch {
    /* penyimpanan diblokir: lewati */
  }

  const profile = await fetchProfile();
  if (!profile) {
    hapusSesiLokal();
    throw new Error('Gagal memuat profil setelah masuk.');
  }
  return profile;
}

// Parameter ?opd_id= untuk Perangkat Daerah yang dipilih verifikator/admin. Operator tidak perlu
// menyebutnya (selalu PD-nya sendiri).
function queryOpd(opdId?: number | null): string {
  return opdId ? `?opd_id=${encodeURIComponent(String(opdId))}` : '';
}

// Tanpa opdId, verifikator/admin menerima tampilan seluruh daerah (sebaran kategori, tanpa proyeksi).
export async function fetchRingkasan(opdId?: number | null): Promise<RingkasanStatistik> {
  const res = await fetch(`${API_BASE}/api/statistik/ringkasan${queryOpd(opdId)}`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil statistik ringkasan'));
  return await res.json();
}

export async function fetchInovasiList(params?: any): Promise<InovasiRingkas[]> {
  let url = `${API_BASE}/api/inovasi`;
  if (params) {
    const qp = new URLSearchParams(params).toString();
    if (qp) url += `?${qp}`;
  }
  const res = await fetch(url, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil daftar inovasi'));
  return await res.json();
}

export async function fetchInovasiDetail(id: number): Promise<InovasiDetail> {
  const res = await fetch(`${API_BASE}/api/inovasi/${id}`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil rincian inovasi'));
  return await res.json();
}

export async function createInovasi(data: any): Promise<InovasiDetail> {
  const res = await fetch(`${API_BASE}/api/inovasi`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal membuat inovasi'));
  return await res.json();
}

export async function updateInovasi(id: number, data: any): Promise<InovasiDetail> {
  const res = await fetch(`${API_BASE}/api/inovasi/${id}`, {
    method: 'PUT',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memperbarui inovasi'));
  return await res.json();
}

export async function deleteInovasi(id: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${id}`, {
    method: 'DELETE',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal menghapus inovasi'));
}

export async function submitInovasi(id: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${id}/ajukan`, {
    method: 'POST',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengajukan inovasi'));
}

export async function verifyInovasi(id: number, keputusan: 'terima' | 'revisi', catatan: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${id}/verifikasi`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify({ keputusan, catatan }),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memverifikasi inovasi'));
}

export async function updateNilaiBukti(
  inovasiId: number,
  indikatorId: number,
  data: {
    pilihan: number;
    basis_ukur?: string;
    catatan?: string;
    tautan?: string;
    nomor_dokumen?: string;
    tanggal_dokumen?: string | null;
  }
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${inovasiId}/nilai/${indikatorId}`, {
    method: 'PUT',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memperbarui nilai indikator'));
}

export async function uploadBerkasBukti(inovasiId: number, indikatorId: number, file: File): Promise<void> {
  const formData = new FormData();
  formData.append('berkas', file);

  const res = await fetch(`${API_BASE}/api/inovasi/${inovasiId}/nilai/${indikatorId}/berkas`, {
    method: 'POST',
    headers: getAuthHeader(),
    body: formData,
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengunggah berkas bukti'));
}

export async function deleteBerkasBukti(inovasiId: number, indikatorId: number, berkasId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${inovasiId}/nilai/${indikatorId}/berkas/${berkasId}`, {
    method: 'DELETE',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal menghapus berkas bukti'));
}

export async function verifyNilaiBukti(
  inovasiId: number,
  indikatorId: number,
  data: { keputusan: 'menunggu' | 'diterima' | 'ditolak'; catatan: string }
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/inovasi/${inovasiId}/nilai/${indikatorId}/verifikasi`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memverifikasi nilai indikator'));
}

// Satuan Pemerintah Daerah (SPD, IID kabupaten): 15 indikator/20 baris, nilai 0-3, satu isian untuk
// seluruh kabupaten. Hanya verifikator/admin yang boleh membuka dan mengisinya (/api/spd).
export async function fetchSpdPemda(): Promise<NilaiSPD[]> {
  const res = await fetch(`${API_BASE}/api/spd`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil data Satuan Pemerintah Daerah'));
  return await res.json();
}

export async function updateSpdPemda(
  indikatorId: number,
  data: { pilihan: number; keterangan?: string; tautan?: string }
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/spd/${indikatorId}`, {
    method: 'PUT',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memperbarui Satuan Pemerintah Daerah'));
}

export async function uploadBerkasSpdPemda(indikatorId: number, file: File): Promise<void> {
  const formData = new FormData();
  formData.append('berkas', file);

  const res = await fetch(`${API_BASE}/api/spd/${indikatorId}/berkas`, {
    method: 'POST',
    headers: getAuthHeader(),
    body: formData,
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengunggah berkas Satuan Pemerintah Daerah'));
}

export async function deleteBerkasSpdPemda(indikatorId: number, berkasId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/spd/${indikatorId}/berkas/${berkasId}`, {
    method: 'DELETE',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal menghapus berkas Satuan Pemerintah Daerah'));
}

// Satuan Perangkat Daerah (SPD per OPD, IIPD): 6 indikator, nilai 0-4, satu isian per Perangkat Daerah
// (/api/spd-opd). Operator hanya membukanya bila akunnya Admin OPD (is_admin_opd) dan selalu milik
// OPD-nya sendiri; verifikator/admin wajib menyebut PD lewat opdId dan boleh memverifikasi tiap baris.
export async function fetchSpdPd(opdId?: number | null): Promise<SPDPDData> {
  const res = await fetch(`${API_BASE}/api/spd-opd${queryOpd(opdId)}`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil data Satuan Perangkat Daerah'));
  return await res.json();
}

export async function updateSpdPd(
  indikatorId: number,
  data: { pilihan: number; keterangan?: string; tautan?: string },
  opdId?: number | null
): Promise<NilaiSPDPD> {
  const res = await fetch(`${API_BASE}/api/spd-opd/${indikatorId}${queryOpd(opdId)}`, {
    method: 'PUT',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memperbarui Satuan Perangkat Daerah'));
  return await res.json();
}

export async function uploadBerkasSpdPd(indikatorId: number, file: File, opdId?: number | null): Promise<void> {
  const formData = new FormData();
  formData.append('berkas', file);

  const res = await fetch(`${API_BASE}/api/spd-opd/${indikatorId}/berkas${queryOpd(opdId)}`, {
    method: 'POST',
    headers: getAuthHeader(),
    body: formData,
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengunggah berkas Satuan Perangkat Daerah'));
}

export async function deleteBerkasSpdPd(indikatorId: number, berkasId: number, opdId?: number | null): Promise<void> {
  const res = await fetch(`${API_BASE}/api/spd-opd/${indikatorId}/berkas/${berkasId}${queryOpd(opdId)}`, {
    method: 'DELETE',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal menghapus berkas Satuan Perangkat Daerah'));
}

// Keputusan verifikator atas satu indikator Satuan Perangkat Daerah (diterima/ditolak/menunggu).
export async function verifySpdPd(
  indikatorId: number,
  data: { keputusan: 'menunggu' | 'diterima' | 'ditolak'; catatan: string },
  opdId: number
): Promise<NilaiSPDPD> {
  const res = await fetch(`${API_BASE}/api/spd-opd/${indikatorId}/verifikasi${queryOpd(opdId)}`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal memverifikasi indikator Satuan Perangkat Daerah'));
  return await res.json();
}

export async function fetchRekapOpd(): Promise<RekapOPD[]> {
  const res = await fetch(`${API_BASE}/api/statistik/opd`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil rekapitulasi OPD'));
  return await res.json();
}

export async function fetchOpdList(): Promise<OPD[]> {
  const res = await fetch(`${API_BASE}/api/opd`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil daftar OPD'));
  return await res.json();
}

export async function fetchAkunOpdList(): Promise<AkunOPD[]> {
  const res = await fetch(`${API_BASE}/api/akun-opd`, { headers: getHeaders() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengambil daftar akun OPD'));
  return await res.json();
}

export async function createAkunOpd(data: {
  username: string;
  password: string;
  nama_depan?: string;
  opd_id: number;
  nip?: string;
  telepon?: string;
  is_admin_opd?: boolean;
}): Promise<AkunOPD> {
  const res = await fetch(`${API_BASE}/api/akun-opd`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal membuat akun OPD'));
  return await res.json();
}

// Menjadikan/mencabut operator sebagai Admin OPD (boleh mengisi Satuan Perangkat Daerah OPD-nya).
// Berlaku untuk akun sandi lokal maupun akun Esa Office; hanya verifikator/admin.
export async function ubahAdminOpd(id: number, isAdminOpd: boolean): Promise<AkunOPD> {
  const res = await fetch(`${API_BASE}/api/akun-opd/${id}/admin-opd`, {
    method: 'PUT',
    headers: getHeaders(),
    body: JSON.stringify({ is_admin_opd: isAdminOpd }),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengubah status Admin OPD'));
  return await res.json();
}

export async function nonaktifkanAkun(id: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/akun-opd/${id}/nonaktifkan`, {
    method: 'POST',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal menonaktifkan akun'));
}

export async function aktifkanAkun(id: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/akun-opd/${id}/aktifkan`, {
    method: 'POST',
    headers: getHeaders(),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengaktifkan akun'));
}

export async function resetSandiAkun(id: number, password: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/akun-opd/${id}/reset-sandi`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify({ password }),
  });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mereset sandi akun'));
}

// Ekspor resmi format IGA (hanya inovasi terverifikasi dan layak). Endpoint ini
// terproteksi Bearer token sehingga tidak bisa dipakai lewat tautan <a href> biasa.
export async function exportIgaCsv(): Promise<void> {
  const res = await fetch(`${API_BASE}/api/ekspor/iga`, { headers: getAuthHeader() });
  if (!res.ok) throw new Error(await extractError(res, 'Gagal mengekspor data ke CSV'));

  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : 'inovasi-rote-ndao.csv';

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

// Ekspor baris-baris inovasi yang sedang terlihat/terfilter di tab Inovasi
// Daerah (termasuk draft, dari semua OPD yang boleh dilihat pengguna).
async function unduhDariEkspor(endpoint: string, ids: number[], pesanGagal: string, namaBerkas: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/${endpoint}`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify({ ids }),
  });
  if (!res.ok) throw new Error(await extractError(res, pesanGagal));

  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : namaBerkas;

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export async function exportInovasiTerfilterCsv(ids: number[]): Promise<void> {
  await unduhDariEkspor('inovasi/ekspor', ids, 'Gagal mengekspor data ke CSV', 'inovasi-daerah.csv');
}

// Rekap Word (.docx) berisi Rancang Bangun, Tujuan, Manfaat, dan Dampak/Hasil
// untuk inovasi yang sedang terlihat/difilter di tab Inovasi Daerah.
export async function exportInovasiRekapDocx(ids: number[]): Promise<void> {
  await unduhDariEkspor('inovasi/ekspor-rekap', ids, 'Gagal mengekspor rekap ke Word', 'rekap-inovasi-daerah.docx');
}
