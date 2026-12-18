# SANDO Rote Ndao

Sistem Analisis dan Monitoring Data Inovasi Kabupaten Rote Ndao. Dipakai sepanjang tahun untuk
mengumpulkan inovasi dan mencicil bukti dukungnya, lalu menghitung dua indeks:

- **Indeks Inovasi Daerah (IID) Kabupaten Rote Ndao**, menurut juknis IID Kementerian Dalam Negeri
  (Surat BSKDN 400.10.11/1887/BSKDN, Penilaian Inovasi Daerah Tahun 2026): satu angka untuk seluruh
  kabupaten, tampil di beranda akun **administrator dan verifikator** (Bapperida).
- **Indeks Inovasi Perangkat Daerah (IIPD)** tiap Perangkat Daerah dan Unit Pelaksana, menurut juknis
  IIPD Kabupaten Rote Ndao Tahun 2026 (Bapperida). IIPD mengadaptasi juknis IID dengan beberapa
  penyesuaian (lihat [Dua indeks](#dua-indeks)). Tampil di beranda akun **operator**; administrator dan
  verifikator membukanya lewat pemilih Perangkat Daerah di beranda dan lewat Rekap OPD.

Dengan begitu, saat window pelaporan Innovative Government Award (IGA) dibuka, datanya tinggal disalin.

FastAPI (async) dan PostgreSQL di belakang, React di depan. Backend ini menggantikan versi
Django 5 + Django Ninja; cara memindahkan data lamanya ada di
[Pindah dari versi Django](#pindah-dari-versi-django).

| Lapisan | Pilihan |
|---|---|
| Bahasa dan alat | Python 3.14, [uv](https://docs.astral.sh/uv/) |
| API | FastAPI (`fastapi[standard]`), seluruhnya `async` |
| Basis data | PostgreSQL lewat SQLAlchemy 2 (async) + asyncpg; skema dikelola Alembic |
| Kata sandi | pwdlib (`pwdlib[argon2]`): Argon2id untuk administrator, verifikator, dan pengguna non-ASN yang masuk dengan kata sandi lokal. Hash PBKDF2 dari versi Django tetap diterima dan diganti Argon2 pada login berikutnya yang berhasil |
| Token | PyJWT (`pyjwt[crypto]`): JWT akses HS256 12 jam dari SANDO, dan pemeriksaan ID token Esa Office (RS256/ES256) |
| Masuk ASN | OpenID Connect ke Esa Office (Authorization Code + PKCE), lihat [SSO dengan Esa Office](#sso-dengan-esa-office) |
| Lainnya | httpx (klien OIDC), python-docx (rekap Word), pdfplumber (impor laporan PDF), boto3 (Cloudflare R2, bila dipakai) |
| Kontainer | Docker: `backend/Dockerfile`, dan `docker-compose.yml` untuk pengembangan lokal; deploy ke Render lewat [Deploy ke Render](#deploy-ke-render-docker-neon-dan-r2) |

---

## Mulai cepat (lokal)

Urutannya selalu **basis data → backend → frontend → uji**. Ini ringkasan yang bisa diikuti dari atas ke
bawah; rujukan lengkapnya ada di [Memasang](#memasang). Butuh [uv](https://docs.astral.sh/uv/), Node 20 atau
lebih baru, dan PostgreSQL (paling mudah lewat Docker).

**1. Basis data.** Pilih salah satu.

- *Docker* (tanpa memasang PostgreSQL). Dari akar repositori:

  ```bash
  docker compose up -d db      # PostgreSQL 16 di localhost:5432; pengguna, sandi, dan basis data: sando
  ```

- *PostgreSQL yang sudah terpasang*, mis. peran dan basis data `simonda` dari [Memasang](#memasang):
  dipakai apa adanya.

Bila port 5432 sudah dipakai PostgreSQL lain, `docker compose up` gagal dengan pesan "port is already
allocated". Salin `.env.example` di akar repositori menjadi `.env`, isi `POSTGRES_PORT=5433`, dan pakai
`DB_PORT=5433` di `backend/.env` (langkah 2).

**2. Backend** (terminal pertama):

```bash
cd backend
uv sync                                       # dependensi ke backend/.venv; Python 3.14 dipasang uv bila belum ada
cp .env.example .env                          # lalu sunting, lihat di bawah
uv run python -c "import secrets; print(secrets.token_urlsafe(50))"    # hasilnya untuk SECRET_KEY
uv run alembic upgrade head                   # membuat skema
uv run python -m app.cli seed --tahun 2027    # data awal; catat kata sandi administrator yang dicetak
uv run fastapi dev app/main.py                # http://127.0.0.1:8000
```

Isi `backend/.env` untuk PostgreSQL dari Docker (di templat, baris `DB_*` diawali `#`: hapus tandanya):

```
DEBUG=1
SECRET_KEY=<hasil perintah di atas>
DB_NAME=sando
DB_USER=sando
DB_PASSWORD=sando
DB_HOST=localhost
DB_PORT=5432
```

Untuk PostgreSQL yang sudah terpasang, `DB_NAME` dan `DB_USER` berisi `simonda`, dan `DB_PASSWORD` berisi sandi
peran itu. Biarkan baris `DATABASE_URL=` tetap kosong: bila terisi, ia mengalahkan semua `DB_*`.

`seed` membuat 46 OPD dengan satu akun operator tiap OPD (username = kode OPD huruf kecil, sandi awal
`admin123`), periode 2027 beserta katalog indikatornya, dan akun `admin` dengan kata sandi acak yang dicetak
satu kali. Dokumentasi API ada di `http://127.0.0.1:8000/api/docs`; alamat `/docs` yang dicetak `fastapi dev`
tidak berlaku di aplikasi ini.

**3. Frontend** (terminal kedua):

```bash
cd frontend
npm install                     # atau npm ci: persis menurut package-lock.json
cp .env.example .env.local      # VITE_API_URL dibiarkan kosong: Vite meneruskan /api ke localhost:8000
npm run dev                     # http://localhost:5173
```

Buka `http://localhost:5173`, lalu masuk sebagai `admin` (sandi dari `seed`) atau sebagai operator OPD.

**4. Uji.**

```bash
cd backend
uv run pytest                                  # uji murni saja; uji berbasis basis data dilewati
TEST_DATABASE_URL=postgresql+asyncpg://sando:sando@localhost:5432/sando_uji uv run pytest   # semuanya
cd ../frontend && npm run lint && npm run build   # pemeriksaan tipe dan build frontend
```

`docker compose` membuat basis data `sando_uji` sendiri saat volume basis data pertama kali dibuat; pada
PostgreSQL yang sudah terpasang, buat dengan `CREATE DATABASE sando_uji`. Isinya dikosongkan setiap uji
(lihat [Uji](#uji)).

**Sudah ada data?** Jangan jalankan `seed` pada basis data yang sudah berisi data.

| Keadaan | Yang dikerjakan |
|---|---|
| Basis data baru dan kosong | Langkah 2 di atas: `alembic upgrade head`, lalu `seed` |
| Basis data FastAPI lama yang sudah berisi data (dibuat sebelum juknis IIPD) | Cadangkan dulu (`pg_dump -Fc`), lalu ikuti [Beralih ke aturan IID dan IIPD](#beralih-ke-aturan-iid-dan-iipd-basis-data-yang-sudah-berisi-data): `alembic upgrade head` dan `indikator-muat`, tanpa `seed` |
| Data versi Django (`backend/db.sqlite3`) | Basis data harus **kosong**: `alembic upgrade head`, `migrasi-django db.sqlite3 --dry-run`, lalu tanpa `--dry-run`; tanpa `seed`, dan sesudahnya `indikator-muat` untuk tiap periode. Lihat [Pindah dari versi Django](#pindah-dari-versi-django) |

Bila macet:

- `connection refused`: PostgreSQL belum menyala (`docker compose ps`) atau `DB_PORT` tidak cocok.
- `password authentication failed`: `DB_USER` dan `DB_PASSWORD` harus sama dengan yang dipakai basis datanya
  (Docker: `sando` dan `sando`).
- `address already in use` pada port 8000: backend lain masih jalan, mis. layanan `api` dari Docker
  (`docker compose stop api`).
- Semua uji berbasis basis data dilewati: `TEST_DATABASE_URL` belum diisi.
- `docker: command not found` di WSL2: nyalakan integrasi WSL di Docker Desktop
  (Settings → Resources → WSL integration).

---

## Alur kerja

    Operator PD / Unit Pelaksana        Verifikator (Bapperida)
    ────────────────────────────        ────────────────────────────
    buat inovasi (draft)
    isi bukti 20 indikator SIPD
    ajukan  ──────────────────────────▶ baca, periksa berkas
                                        ├─ kembalikan + catatan ─▶ status "revisi"
                                        └─ terima ──────────────▶ status "terverifikasi"
                                        verifikasi bukti per indikator (SPD dan SIPD)
                                        ekspor CSV saat window IGA buka

    Admin OPD (operator bertanda)       Administrator / verifikator
    ─────────────────────────────       ──────────────────────────────────
    isi 6 indikator Satuan Perangkat    isi 15 indikator Satuan Pemerintah
    Daerah unitnya (untuk IIPD)         Daerah tingkat kabupaten (untuk IID)

Semua ASN bisa masuk SANDO lewat Esa Office, tetapi hanya operator bertanda **Admin OPD** yang
melihat dan mengisi halaman Satuan Perangkat Daerah unitnya; tanpa tanda itu, akun biasa tidak bisa
mengutak-atik isian tersebut (lihat [Membuat akun](#membuat-akun)).

## Dua indeks

| | **IID Kabupaten Rote Ndao** | **IIPD** (tiap Perangkat Daerah / Unit Pelaksana) |
|---|---|---|
| Dasar | Surat BSKDN 400.10.11/1887/BSKDN (juknis IID 2026) | Juknis IIPD Rote Ndao 2026 (Bapperida), adaptasi juknis IID |
| Tampil di beranda | administrator dan verifikator | operator; administrator/verifikator lewat pemilih Perangkat Daerah |
| Satuan | **Satuan Pemerintah Daerah**: 15 indikator (20 baris dengan sub a/b), nilai 0–3, bukti PDF; satu isian untuk seluruh kabupaten, diisi administrator/verifikator | **Satuan Perangkat Daerah**: 6 indikator tiap unit, nilai 0–4, bukti PDF/JPG/PNG; diisi Admin OPD; tanpa indikator mandatori |
| Indikator inovasi | 20 indikator SID (maks 111) | 20 indikator SIPD, **sama persis dengan SID** (maks 111) |
| Inovasi yang dihitung | hanya tahap Penerapan yang masuk jendela umur (versi terverifikasi: juga harus lolos kelayakan) | hanya tahap Penerapan (versi terverifikasi: juga harus lolos kelayakan); **tanpa syarat umur** |
| Pembagi rata-rata skor 20 indikator | MAKS(pembagi minimal tahun itu, n): 2026 = **12** | MAKS(**2**, n) |
| Jumlah Inovasi | MIN(n, 200) × 0,38 (maks 76); **nol** bila urusan wajib pelayanan dasar yang terwakili kurang dari minimal (2026: 5 dari 6) | 7,6 per inovasi, paling banyak 10 inovasi (maks 76); **tanpa aturan pelayanan dasar** |
| Rumus | (Skor SPD + rata-rata skor SID + Jumlah Inovasi) ÷ 250 × 100 | 25,2% × Skor SPD + 74,8% × Skor SIPD |
| Kategori | Sangat Inovatif ≥ 65,01 · Inovatif ≥ 40,01 · Kurang Inovatif ≥ 0,01 · Tidak Dapat Dinilai (0,00) | Belum Berkembang ≤ 20 · Kurang Inovatif ≤ 40 · Cukup Inovatif ≤ 60 · Inovatif ≤ 80 · Sangat Inovatif > 80 |

Yang sama pada keduanya: hanya inovasi tahap **Penerapan** yang dihitung; syarat kelayakan bersama
(rancang bangun minimal 300 kata dan semua indikator mandatori SIPD, yaitu nomor 1, 2, 17, 18, dan 20,
terisi); indikator tanpa bukti dukung bernilai nol; dan setiap indeks tampil dalam dua versi:

- **Klaim**: semua inovasi Penerapan yang sudah diisi OPD, dengan nilai yang dipilih OPD sendiri
  selama ada bukti dukungnya.
- **Terverifikasi**: hanya inovasi berstatus terverifikasi yang lolos kelayakan, dan hanya baris
  indikator yang sudah dibenarkan verifikator.

Angka kedua yang dibawa ke rapat; selisihnya menunjukkan siapa yang melaporkan lebih baik daripada
kenyataannya.

### IIPD: satu Perangkat Daerah atau Unit Pelaksana (juknis IIPD Bab XI)

    IIPD = (Skor SPD × 25,2%) + (Skor SIPD × 74,8%)                    skala 0–100

| Komponen | Isi | Skor maks | Menjadi skala 0–100 |
|---|---|---|---|
| **SPD**, Satuan Perangkat Daerah (Bab VIII) | 6 indikator ekosistem inovasi unit itu, tiap indikator bernilai 0–4 | 24 | jumlah nilai ÷ 24 × 100 |
| **SIPD**, Satuan Inovasi Perangkat Daerah (Bab IX–X) | skor 20 indikator semua inovasi Penerapan unit itu dijumlahkan, dibagi MAKS(2, n), ditambah Jumlah Inovasi: 7,6 per inovasi Penerapan, paling banyak 10 inovasi | 187 (111 + 76) | (jumlah ÷ pembagi + Jumlah Inovasi) ÷ 187 × 100 |

Contoh: jumlah nilai SPD 18 dari 24 memberi Skor SPD 75,00. Dua inovasi tahap Penerapan dengan
skor 74 dan 56: jumlah 130 ÷ MAKS(2, 2) = 65, ditambah Jumlah Inovasi 2 × 7,6 = 15,2, totalnya 80,2
dari 187, atau Skor SIPD 42,89. IIPD = 75,00 × 25,2% + 42,89 × 74,8% = 18,90 + 32,08 = **50,98**
(Cukup Inovatif). Unit yang baru punya satu inovasi Penerapan berskor 74 tetap dibagi 2, jadi rata-rata
37 (bukan 74): satu inovasi tidak otomatis menjadi seluruh nilai unit itu. Beranda menampilkan
berapa slot pembagi yang masih kosong.

Kategori IIPD (Bab XI), menurut nilai yang sudah dibulatkan dua desimal:

| Nilai IIPD | Kategori |
|---|---|
| 0,00 – 20,00 | Belum Berkembang |
| > 20,00 – 40,00 | Kurang Inovatif |
| > 40,00 – 60,00 | Cukup Inovatif |
| > 60,00 – 80,00 | Inovatif |
| > 80,00 – 100,00 | Sangat Inovatif |

### IID: seluruh Kabupaten Rote Ndao (Surat BSKDN, Bab XI.B)

    IID = (Skor SPD + rata-rata skor SID + Skor Jumlah Inovasi) ÷ 250 × 100        skala 0–100

| Komponen | Isi | Skor maks |
|---|---|---|
| **SPD**, Satuan Pemerintah Daerah | 15 indikator tingkat kabupaten (20 baris), tiap baris bernilai bobot × nilai 0–3 | 63 |
| **Rata-rata skor SID** | skor 20 indikator semua inovasi Penerapan yang dihitung, dijumlahkan, dibagi MAKS(pembagi minimal, n) | 111 |
| **Skor Jumlah Inovasi** | MIN(n, 200) × 0,38; **nol** bila urusan wajib pelayanan dasar yang terwakili kurang dari minimal | 76 |

Pembagi minimal dan minimal urusan wajib mengikuti tabel prognosis Bab XIV surat BSKDN, disimpan
per periode (`periode.pembagi_minimal`, `periode.min_urusan_yandas`) dan terisi otomatis menurut
tahun periode saat periode dibuat; `periode-iid` melihat atau mengubahnya
([Perintah CLI](#perintah-cli)):

| Tahun penilaian | Pembagi minimal | Minimal urusan wajib pelayanan dasar (dari 6) |
|---|---|---|
| 2025 dan sebelumnya | 10 | 3 |
| 2026 | 12 | 5 |
| 2027 | 14 | 6 |
| 2028 | 16 | 6 |
| 2029 dan sesudahnya | 18 | 6 |

Enam urusan wajib pelayanan dasar: Pendidikan; Kesehatan; Pekerjaan Umum dan Penataan Ruang;
Perumahan Rakyat dan Kawasan Permukiman; Ketenteraman, Ketertiban Umum, dan Perlindungan
Masyarakat; Sosial. Sebuah urusan terhitung terwakili bila ada inovasi yang ikut dihitung dengan isian
**Urusan** persis sama dengan nama urusan itu (huruf besar/kecil diabaikan). Beranda administrator
memperlihatkan daftar periksanya dan, bila kurang, berapa urusan yang masih perlu terwakili sebelum
poin Jumlah Inovasi terbuka.

Contoh (2026): Skor SPD 44,5 dari 63; dua inovasi Penerapan yang layak dan lolos syarat umur dengan
skor SID 100 dan 65: jumlah 165 ÷ MAKS(12, 2) = 13,75. Baru 1 dari 6 urusan wajib yang terwakili
(minimal 5), jadi Skor Jumlah Inovasi 0. Total 44,5 + 13,75 + 0 = 58,25, dan IID = 58,25 ÷ 250 × 100 =
**23,30** (Kurang Inovatif). Bila 5 urusan terwakili: Jumlah Inovasi 2 × 0,38 = 0,76, total 59,01,
IID **23,60**.

Kategori IID (Bab XI.B), menurut nilai yang sudah dibulatkan dua desimal: Sangat Inovatif mulai
65,01; Inovatif mulai 40,01; Kurang Inovatif mulai 0,01; nilai 0,00 berarti Tidak Dapat Dinilai.

## Aturan yang menentukan skor

**Yang dinilai pada IIPD satu unit, bukan seluruh daerah.** Perangkat Daerah, UPTD, Puskesmas, SD,
dan SMP masing-masing satu baris di tabel OPD, dengan akun, nilai SPD, dan inovasinya sendiri. `seed`
memuat 46 perangkat daerah; unit lain didaftarkan dengan `opd-tambah` (lihat
[Perintah CLI](#perintah-cli)). Juknis Bab XII butir 6 meminta kepala Perangkat Daerah
mengoordinasikan pengisian data unit di bawahnya; SANDO belum memodelkan hubungan induk–unit, jadi
skor unit tidak digabung ke Perangkat Daerah induknya dan koordinasi itu berlangsung di luar sistem.
IID, sebaliknya, satu angka untuk kabupaten dari seluruh inovasi yang lolos.

**Satuan Perangkat Daerah (IIPD) diisi Admin OPD.** Operator bertanda Admin OPD mengisi nilai 0–4
untuk 6 indikator unitnya dan mengunggah buktinya. Operator lain di OPD yang sama tidak melihat
halamannya dan API menolak permintaannya (403). Verifikator dan administrator membuka unit mana pun
(`?opd_id=` pada API, pemilih unit pada layar), boleh mengisinya, dan memutuskan diterima, ditolak,
atau menunggu untuk tiap indikator, persis seperti pada SIPD.

**Satuan Pemerintah Daerah (IID) milik kabupaten.** 15 indikator (20 baris dengan sub a/b) bernilai
0–3, buktinya PDF atau tautan, tersimpan sebagai isian tanpa Perangkat Daerah (`nilai_spd.opd_id`
kosong). Hanya administrator dan verifikator yang membukanya; operator, termasuk Admin OPD, tidak.
Halaman ini terpisah dari Satuan Perangkat Daerah per unit.

**Hanya inovasi tahap Penerapan yang dihitung, pada kedua indeks.** Inovasi Inisiatif dan Uji Coba
tidak masuk rata-rata skor dan tidak menambah Jumlah Inovasi; API melaporkan banyaknya sebagai
`bukan_penerapan`. Pada IIPD Jumlah Inovasi berhenti di 10 inovasi (76 poin): inovasi ke-11 dan
seterusnya tidak menambah skor. Pada IID batasnya 200 inovasi.

**Pembagi rata-rata.** Skor 20 indikator tiap inovasi Penerapan yang dihitung dijumlahkan, lalu dibagi
MAKS(pembagi minimal, n). Juknis IID menetapkan pembagi minimal per tahun (2026: 12) supaya daerah
dengan sedikit inovasi tidak mendapat rata-rata semu tinggi; IIPD menggantinya dengan paling tidak
2 inovasi Penerapan per Perangkat Daerah. Komponen ini tetap berskala 0–111, jadi penyebut 187 (IIPD)
dan 250 (IID) pada juknis tetap benar. Unit tanpa inovasi Penerapan mendapat skor SIPD 0.

**Kelayakan inovasi.** Dua syarat berlaku untuk IID dan IIPD sekaligus: rancang bangun minimal 300
kata, dan indikator mandatori SIPD (nomor 1, 2, 17, 18, 20) terisi. Syarat ketiga, **umur inovasi**,
hanya untuk IID: waktu penerapan awal atau pengembangan terbaru harus jatuh antara 1 Januari
(tahun − 2) dan 31 Desember (tahun − 1); untuk penilaian 2026, 1 Januari 2024 sampai 31 Desember
2025; pada IID, inovasi di luar rentang itu tidak dihitung sama sekali, baik pada versi klaim maupun
terverifikasi. IIPD tidak mengenal syarat umur. Karena itu inovasi lama yang belum dikembangkan bisa
**Layak IIPD** tetapi **Belum Layak IID**: ia dihitung pada IIPD unitnya, tidak pada IID kabupaten.
Inovasi yang belum layak tetap tampil pada versi klaim; ia baru dihitung pada versi terverifikasi
setelah lolos kelayakan dan diverifikasi.
API memberi `layak` (syarat bersama, dipakai IIPD) dan `layak_iid` (ditambah syarat umur) serta alasan
umurnya di `masalah_umur`. Tampilan mengikuti indeks yang dilihat pengguna: operator melihat "Layak
IGA"/"Memenuhi Syarat" menurut `layak`, sedangkan administrator dan verifikator melihat "Layak IID"
atau "Layak IIPD saja" beserta alasan umurnya; kolom "Layak IGA" pada ekspor CSV mengikuti aturan yang
sama.

**Indikator SIPD = SID.** 20 indikator SIPD sama persis dengan 20 indikator SID juknis IID. Nomornya
1–20 (pada Pedoman IGA/IID 16–35 karena nomor 1–15 dipakai SPD kabupaten); redaksi indikator 10
(Sosialisasi Inovasi Daerah) dan 15 (Layanan Terintegrasi) mengikuti juknis IID.

**Indikator tanpa bukti dukung tidak menyumbang skor.** Berlaku sama untuk SPD dan SIPD (juknis:
"Apabila tidak ada bukti atau parameter pertama tidak terpenuhi, skor indikator adalah 0"):
memilih nilai atau parameter tidak langsung terhitung — skor baris itu tetap nol sampai ada bukti
dukungnya. Bukti dukung boleh berupa **berkas terunggah atau tautan** — dokumen di atas 1 MB tidak
lolos batas unggah, jadi tautan (mis. Google Drive) dipakai sebagai gantinya dan tetap membuka skor.
`penilaian.ada_bukti()` dan `penilaian.skor_nilai()` (`app/penilaian.py`) adalah satu-satunya titik
sumber kebenaran: keduanya mengecek berkas atau tautan sebelum menghitung `bobot x pilihan`, dan
dipakai baik untuk baris individual maupun agregat klaim/terverifikasi. Klaim tanpa bukti sama
sekali tidak boleh memengaruhi indeks mana pun.

Setiap kali OPD mengubah bukti, status verifikasinya otomatis kembali ke "menunggu".
Bukti lama tidak bisa diam-diam diganti setelah disetujui.

**Pembulatan.** Seluruh komponen dihitung dengan presisi penuh; hanya angka yang ditampilkan
dibulatkan ke dua desimal, setengah ke atas (seperti Excel). Kategori ditentukan dari nilai yang
sudah dibulatkan itu, sama dengan angka di layar: pada IIPD, 20,004 tampil 20,00 dan masih Belum
Berkembang, 20,005 tampil 20,01 dan sudah Kurang Inovatif.

**Format berkas dibatasi per jenis bukti.** Satuan Pemerintah Daerah (IID) hanya menerima PDF;
Satuan Perangkat Daerah (IIPD) menerima PDF dan gambar (JPG, JPEG, PNG). SIPD menerima PDF secara
default, kecuali indikator 20 (Video inovasi daerah) yang hanya menerima berkas video, dan indikator
4, 10, 11, 12, 14, 15, dan 18 yang menerima PDF maupun gambar (JPG/PNG) — buktinya lazim berupa
tangkapan layar atau foto kegiatan, bukan dokumen resmi. `iga.ekstensi_sid_diizinkan()` menyimpan
pemetaan SIPD ini, dipakai endpoint unggah berkas (`app/routers/inovasi.py`) sebelum berkas disimpan;
berkas dengan ekstensi yang tidak sesuai ditolak (415) sebelum sempat menyentuh penyimpanan.

**Satu indikator boleh punya banyak berkas.** Mengunggah berkas baru menambah
daftar, bukan menimpa berkas sebelumnya — model `BerkasSPD`/`BerkasSID`
menyimpan tiap berkas sebagai baris tersendiri (relasi satu-ke-banyak ke
`NilaiSPD`/`NilaiSID`). Setiap berkas juga bisa dihapus satu per satu. Unggahan
menyimpan berkas lebih dulu lalu barisnya; bila penyimpanan baris gagal, berkasnya
dibuang lagi. Penghapusan membuang baris lebih dulu, lalu berkasnya dari penyimpanan
(lokal atau R2); bila penghapusan di penyimpanan itu gagal, galatnya dicatat di log
(`app.storage`) dan permintaan tetap berhasil, jadi berkas yatim bisa tertinggal dan
perlu dibersihkan manual.

**Indikator 18 (Kemanfaatan Inovasi) punya 6 basis ukur, OPD pilih satu.**
Sesuai juknis Bab IX butir 18 a–f, ambang parameter 1–3 berbeda tergantung basis
yang dipakai (jumlah penerima manfaat, cakupan unit, efisiensi belanja,
penambahan pendapatan, jumlah produk, atau tren kinerja) — bobot indikatornya
sama (3) untuk semua basis, tapi teks dan ambang parameternya tidak boleh
tercampur. `iga.PARAMETER_KEMANFAATAN` menyimpan keenam set ambang itu;
`NilaiSID.basis_ukur` menyimpan basis mana yang dipilih OPD, dan
`baris_nilai()` di `app/layanan.py` menukar `parameter_1/2/3` yang ditampilkan sesuai
basis tersimpan. Memilih parameter 1–3 tanpa memilih basis dulu ditolak API
(400) karena "2" berarti hal yang berbeda di tiap basis.

---

## Memasang

Ringkasan urutan langkahnya ada di [Mulai cepat (lokal)](#mulai-cepat-lokal); bagian ini adalah rujukan lengkapnya. Memakai Docker: [Docker (lokal)](#docker-lokal).

### Backend

Butuh [uv](https://docs.astral.sh/uv/) dan PostgreSQL. Python 3.14 dipasang uv sendiri
bila belum ada (versinya tercatat di `backend/.python-version`). Basis data memakai
PostgreSQL termasuk untuk pengembangan lokal: JSONB, indeks unik parsial, dan `ON CONFLICT`
tidak punya padanan di SQLite. Siapkan peran dan basis datanya sekali saja:

```bash
sudo -u postgres psql -c "CREATE ROLE simonda WITH LOGIN PASSWORD 'ganti-ini';"
sudo -u postgres psql -c "CREATE DATABASE simonda WITH OWNER simonda ENCODING 'UTF8';"
```

```bash
cd backend
uv sync                                  # dependensi ke backend/.venv
cp .env.example .env                     # lalu isi SECRET_KEY dan DB_* (atau DATABASE_URL)
uv run python -c "import secrets; print(secrets.token_urlsafe(50))"   # untuk SECRET_KEY

uv run alembic upgrade head              # membuat skema
uv run python -m app.cli seed --tahun 2027   # catat kata sandi administrator yang dicetak
uv run fastapi dev app/main.py           # http://127.0.0.1:8000
```

Isi minimal `.env` untuk pengembangan lokal:

```
DEBUG=1
SECRET_KEY=<hasil perintah di atas>
DB_NAME=simonda
DB_USER=simonda
DB_PASSWORD=ganti-ini
```

Seluruh variabel dijelaskan di `backend/.env.example`. Dua hal yang perlu diingat:
`DATABASE_URL` dan kunci `R2_*` di `backend/.env` **selalu menang** atas variabel yang sudah
di-export di shell (supaya variabel nyasar dari proyek lain tidak membelokkan SANDO ke basis data
yang salah); variabel lain mengikuti aturan biasa, shell menang. Dengan `DEBUG=0` aplikasi menolak
berjalan bila `SECRET_KEY` bukan acak sepanjang 32 karakter atau lebih, atau basis data belum
dikonfigurasi.

`DATABASE_URL` boleh berbentuk `postgresql://…`, `postgres://…`, atau `postgresql+psycopg://…` (dan
sejenisnya; `?sslmode=require` ikut diubah): semuanya otomatis dipakai dengan asyncpg, satu-satunya
driver yang dipasang. SQLAlchemy 2.1 membaca `postgresql://` polos sebagai psycopg, jadi URL itu tidak
boleh sampai ke SQLAlchemy tanpa diubah; itu sebabnya `alembic/env.py` dan aplikasi memakai satu
fungsi normalisasi yang sama. URL non-PostgreSQL (mis. `sqlite:///…`) ditolak dengan pesan yang jelas.

Dokumentasi API otomatis tersedia di `http://127.0.0.1:8000/api/docs`. Tidak ada antarmuka admin
web: pengelolaan akun operator ada di menu **Kelola Akun** SANDO, dan yang selebihnya (akun
verifikator/administrator, ID Esa Office tiap OPD, periode, katalog indikator) lewat
[perintah CLI](#perintah-cli).

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local     # sesuaikan VITE_API_URL bila perlu
npm run dev                    # http://localhost:5173
```

React 18, Vite 6, TypeScript, dan Tailwind CSS 4; butuh Node 20 atau lebih baru.
`npm run lint` menjalankan pemeriksaan tipe (`tsc --noEmit`). Selama pengembangan, Vite
meneruskan `/api` dan `/media` ke backend di `http://localhost:8000` (atau alamat di
`VITE_API_URL`), jadi tidak perlu mengatur CORS untuk pengembangan lokal.

Bila npm menahan skrip `postinstall` milik esbuild dengan peringatan
`allow-scripts`, biarkan saja. Skrip itu hanya optimasi; binernya sudah datang
lewat paket `@esbuild/*` sesuai platform, dan `npm run dev` maupun
`npm run build` tetap berjalan normal. Membiarkannya tertahan justru pilihan
yang lebih aman.

Untuk produksi, `npm run build` menghasilkan `dist/` yang bisa disajikan Nginx
sebagai berkas statis di depan backend, atau di hosting statis (Cloudflare Pages, Vercel).

### Uji

```bash
cd backend
uv run pytest                                   # uji murni; uji berbasis basis data dilewati
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/sando_uji uv run pytest
```

Basis data di `TEST_DATABASE_URL` **dikosongkan setiap uji** dan namanya wajib berakhiran
`_uji` atau `_test` (pytest berhenti bila tidak); jangan diarahkan ke data sungguhan. Buat dulu
basis datanya (`CREATE DATABASE sando_uji`). Tanpa variabel itu, uji berbasis data dilewati. Dengan PostgreSQL dari `docker compose`, basis data `sando_uji` sudah ada: `TEST_DATABASE_URL=postgresql+asyncpg://sando:sando@localhost:5432/sando_uji`.

| Berkas | Yang dibuktikan | Perlu PostgreSQL |
|---|---|---|
| `test_skor.py` | Katalog indikator serta rumus IIPD dan IID terhadap angka juknis (IIPD 24 / 111 / 76 / 187 dan 25,2% / 74,8%; IID 63 / 111 / 76 / 250; batas kategori; parameter per tahun), per baris dan agregat | tidak |
| `test_penilaian.py`, `test_rekap_docx.py`, `test_laporan_pdf.py` | Aturan bukti dukung, kelayakan, proyeksi; rekap Word; pembacaan PDF laporan | tidak |
| `test_esa_office.py` | Protokol OIDC terhadap Esa Office tiruan (`tests/idp_palsu.py`, menandatangani ID token RS256/ES256 sungguhan): PKCE, `state`, `nonce`, ID token palsu/kedaluwarsa, JWKS | tidak |
| `test_security.py`, `test_django_hash.py`, `test_sandi_pwdlib.py`, `test_kebijakan_sandi.py` | JWT, Argon2, hash PBKDF2 Django, kebijakan kata sandi | tidak |
| `test_config.py`, `test_storage.py`, `test_middleware.py`, `test_data_awal.py` | Konfigurasi dan URL basis data, penyimpanan lokal/R2, middleware, data awal | tidak |
| `test_cli.py`, `test_migrasi_django.py` | Pengurai argumen CLI, tampilan tabel, pembacaan dan pengubahan data Django (SQLite) | tidak |
| `test_kontrak.py` | Setiap kolom yang dibaca frontend benar-benar ada di respons API — inilah yang biasanya jebol saat backend diubah tetapi frontend belum menyusul | ya |
| `test_inovasi_alur.py`, `test_spd.py`, `test_spd_opd.py`, `test_proyeksi.py`, `test_ekspor.py` | Alur kerja: isolasi antar OPD, Satuan Pemerintah Daerah (IID) dan Satuan Perangkat Daerah per unit (IIPD, hanya Admin OPD), penguncian saat menunggu verifikasi, kelayakan dan syarat umur IID, hanya tahap Penerapan yang dihitung, klaim versus terverifikasi, ekspor CSV/Word (kolom "Layak IGA" mengikuti indeks yang dilihat pengguna) | ya |
| `test_akun_opd.py`, `test_auth_api.py`, `test_esa_akun.py` | Kelola Akun OPD (termasuk tanda Admin OPD), masuk lokal, aturan akun Esa Office (penautan, peran, OPD, mutasi, akun nonaktif) lewat API | ya |
| `test_seed.py`, `test_cli_db.py`, `test_impor_db.py`, `test_migrasi_django_db.py` | Data awal, perintah CLI, impor PDF, dan pemuatan data Django ke PostgreSQL sungguhan | ya |
| `test_migrasi.py` | Alembic: riwayat revisi, SQL offline, `upgrade`/`downgrade`, dan skema hasil migrasi identik dengan model | sebagian |
| `test_kesehatan.py` | `GET`/`HEAD /api/health`: menjawab 200 tanpa login dan tanpa menyentuh basis data (pinger tidak membangunkan Neon), `operationId` di OpenAPI unik, `Host` asing tetap ditolak | tidak |
| `test_docker.py` | Berkas Docker: `.dockerignore` membuang rahasia dan data Django, kontainer bukan root, skrip titik masuk valid, compose hanya `db` dan `api` dengan port ke `127.0.0.1` dan `DB_*` (bukan `DATABASE_URL`), serta berkas Docker SANDO tidak diabaikan `.gitignore` | tidak (cek compose butuh PyYAML, cek `.gitignore` butuh salinan git) |

Uji skor membuktikan ulang angka resmi pedoman dari bobot yang dimasukkan; jalankan setiap kali
katalog di `app/iga.py` disunting. Uji yang mengubah skema (`test_migrasi.py`) memakai basis data
uji yang sama dan membuat ulang tabel model sesudahnya.

## Peta antarmuka

| Halaman | Siapa | Isi |
|---|---|---|
| Beranda | semua | **Administrator/verifikator**: IID Kabupaten Rote Ndao (klaim dan terverifikasi) dengan rincian SPD, rata-rata skor SID, dan Jumlah Inovasi, daftar periksa urusan wajib pelayanan dasar, jendela umur inovasi, dan sebaran kategori IIPD seluruh Perangkat Daerah; pemilih Perangkat Daerah beralih ke IIPD satu unit. **Operator**: IIPD unitnya (klaim dan terverifikasi), kategori, skor SPD dan SIPD, penjelasan cara membaca skor |
| Daftar inovasi | semua | Operator hanya melihat OPD sendiri. Lencana kelayakan mengikuti indeks yang dilihat pengguna: operator "Layak IGA", administrator/verifikator "Layak IID" atau "Layak IIPD saja" (alasan umur terlihat di detail inovasi) |
| Satuan Pemerintah Daerah | administrator, verifikator | 15 indikator tingkat kabupaten (20 baris, nilai 0–3, bukti PDF atau tautan) untuk IID |
| Satuan Perangkat Daerah | **Admin OPD**; administrator, verifikator | 6 indikator ekosistem inovasi per Perangkat Daerah/Unit (nilai 0–4, bukti PDF/JPG/PNG atau tautan) untuk IIPD: Admin OPD mengisi unitnya sendiri; verifikator memilih unit lalu mengisi dan memutuskan diterima/ditolak. Halaman ini tidak muncul bagi operator biasa |
| Rekap OPD | administrator, verifikator | IIPD klaim dan terverifikasi (dengan lencana kategori) tiap Perangkat Daerah/Unit, diurut dari tertinggi, dengan pintasan ke inovasi dan Satuan Perangkat Daerah unit itu |
| Monitoring | administrator, verifikator | Klasifikasi kesiapan inovasi menurut skor klaim SIPD |
| Kelola Akun | administrator, verifikator | Buat, nonaktifkan/aktifkan, dan reset sandi akun operator OPD (membuat akun dan reset sandi ditolak bila `ESA_OFFICE_LOGIN_LOKAL=0`); sakelar **Admin OPD** per akun |

---

## Membuat akun

> Bagian ini untuk login lokal (kata sandi di SANDO, di-hash Argon2). Bila SSO Esa Office
> menyala, akun operator dibuat otomatis saat pegawai pertama kali masuk lewat Esa Office;
> lihat [SSO dengan Esa Office](#sso-dengan-esa-office).

Perintah `seed` langsung membuat satu akun operator per OPD (username = kode OPD huruf kecil,
sandi awal `admin123` untuk semua — **wajib diganti** sebelum dipakai sungguhan; pakai
`--sandi-operator` untuk sandi awal lain, `--tanpa-sandi-operator` agar akun hanya bisa masuk lewat
Esa Office, atau `--tanpa-operator` untuk tidak membuatnya) dan satu administrator dengan kata
sandi acak yang dicetak sekali.

Akun operator berikutnya dibuat verifikator sendiri dari dalam SANDO, lewat menu **Kelola Akun**
(buat, lihat daftar, nonaktifkan/aktifkan, dan reset sandi). Akun `verifikator` dan `admin` dibuat
dari server, karena itu batas kepercayaan yang lebih tinggi dan bukan tugas rutin:

```bash
uv run python -m app.cli pengguna-buat budi --peran verifikator --nama "Budi Santoso"   # sandi diminta di terminal
uv run python -m app.cli pengguna-buat tim-esa --peran verifikator --tanpa-sandi        # hanya lewat Esa Office
uv run python -m app.cli pengguna-ubah budi --peran admin
uv run python -m app.cli pengguna-sandi admin                                            # ganti kata sandi lokal
```

**Admin OPD.** Semua ASN boleh masuk SANDO lewat Esa Office, tetapi hanya operator bertanda **Admin
OPD** (`pengguna.is_admin_opd`) yang melihat dan mengisi halaman Satuan Perangkat Daerah OPD-nya, supaya
tidak sembarang orang mengutak-atik isian itu. Tanda ini diatur administrator atau verifikator lewat
sakelar di menu **Kelola Akun**, atau dari server:

```bash
uv run python -m app.cli pengguna-buat budi-opd --peran operator --opd DINKES --admin-opd
uv run python -m app.cli pengguna-ubah 198501012010011001 --admin-opd         # jadikan Admin OPD
uv run python -m app.cli pengguna-ubah 198501012010011001 --bukan-admin-opd   # cabut
```

Akun yang dibuat otomatis oleh login Esa Office selalu mulai **tanpa** tanda ini, dan login berikutnya
tidak pernah mengubahnya. `seed` menandai operator bawaan tiap OPD; migrasi `0004` menandai operator
berkata sandi lokal yang sudah ada (akun resmi OPD). Begitu tanda dicabut, akses ke Satuan
Perangkat Daerah langsung hilang (API menjawab 403).

Kata sandi lokal minimal 10 karakter, bukan angka semua, dan bukan kata sandi yang terlalu umum.
Hindari `--sandi` di baris perintah (tersimpan di riwayat shell); tanpa opsi itu sandi diminta di
terminal, atau pakai `--sandi-stdin`.

| Peran | Bisa apa |
|---|---|
| Operator OPD | Hanya inovasi OPD-nya sendiri dan IIPD unitnya di beranda. Tidak bisa memverifikasi. Halaman Satuan Perangkat Daerah hanya bila bertanda **Admin OPD**. |
| Verifikator | Melihat semua OPD dan IID kabupaten di beranda, memverifikasi, mengisi Satuan Pemerintah Daerah (kabupaten) dan Satuan Perangkat Daerah unit mana pun, mengekspor, kelola akun operator (termasuk tanda Admin OPD). |
| Administrator | Hak verifikator, ditambah masuk dengan kata sandi lokal tetap diizinkan walau `ESA_OFFICE_LOGIN_LOKAL=0`. Perintah CLI menolak menurunkan atau menonaktifkan administrator aktif yang terakhir. |

---

## Perintah CLI

`uv run python -m app.cli PERINTAH` (dari `backend/`) menggantikan `python manage.py ...` pada
versi Django. `--help` menjelaskan tiap perintah. Kode keluar: 0 berhasil, 1 bila perintah gagal
(galat yang dikenali tampil sebagai `Galat: …` di stderr tanpa traceback), 2 untuk salah pemakaian
argumen.

| Perintah | Fungsi |
|---|---|
| `seed` | Isi data awal: OPD, operator per OPD (bertanda Admin OPD), periode aktif, katalog indikator, administrator. Aman diulang; tidak menimpa isian yang sudah diubah |
| `opd-daftar` | OPD beserta ID Esa Office dan jumlah akunnya |
| `opd-tambah KODE "NAMA"` | Daftarkan Perangkat Daerah/Unit Pelaksana baru (UPTD, Puskesmas, SD, SMP), mis. `opd-tambah PKM-BATUTUA "Puskesmas Batutua" --singkatan "Pkm Batutua"`. Tiap unit dinilai sendiri; akun operatornya dibuat lewat `pengguna-buat --peran operator --opd KODE` atau menu Kelola Akun |
| `opd-esa-id KODE [ESA_ID]` | Atur ID perangkat daerah di Esa Office (`--hapus` untuk mengosongkan) |
| `periode-daftar`, `periode-buat`, `periode-aktifkan` | Kelola periode penilaian; `periode-buat --tahun 2028 --aktif` membuat periode beserta katalog indikatornya dan parameter IID tahun itu (`--pembagi`, `--min-urusan` bila ingin lain) |
| `periode-iid [TAHUN]` | Lihat atau ubah parameter IID sebuah periode (bawaan: periode aktif): `--pembagi N` (pembagi minimal rata-rata skor SID) dan `--min-urusan N` (minimal urusan wajib pelayanan dasar). Tanpa opsi hanya menampilkan nilai yang berlaku; daftar semua periode ada di kolom PEMBAGI IID dan URUSAN IID pada `periode-daftar` |
| `indikator-muat [TAHUN]` | Segarkan katalog indikator sebuah periode (bawaan: periode aktif) dari `app/iga.py`: 15 indikator Satuan Pemerintah Daerah (`spd`, 20 baris), 6 indikator Satuan Perangkat Daerah (`spd_pd`), dan 20 indikator SIPD (`sid`); teks panduan tidak disentuh |
| `indikator-panduan TAHUN NOMOR` | Isi teks panduan bukti dukung sebuah indikator (`--teks` atau `--berkas`); `--aspek spd` (Satuan Pemerintah Daerah), `spd-pd` (Satuan Perangkat Daerah), atau `sipd` wajib untuk nomor 1–6 karena ada pada ketiganya |
| `pengguna-daftar`, `pengguna-buat`, `pengguna-ubah`, `pengguna-sandi` | Kelola pengguna dan kata sandi lokal; `--admin-opd` (pada `pengguna-buat` dan `pengguna-ubah`) dan `--bukan-admin-opd` (`pengguna-ubah`) mengatur tanda Admin OPD, yang tampil di kolom ADMIN OPD pada `pengguna-daftar` |
| `pengguna-lepas-tautan USERNAME` | Lepas akun dari identitas Esa Office-nya (mis. setelah `akun_ganda`) |
| `esa-office-cek` | Periksa SSO dari server ini: setelan, discovery, JWKS (tidak memakai basis data) |
| `import-data SUMBER...` | Impor inovasi dari PDF "Laporan Inovasi Daerah" (IGA/BSKDN); `--dry-run` untuk pratinjau, `--perbarui` untuk menimpa inovasi yang namanya sudah ada |
| `migrasi-django [SUMBER]` | Pindahkan data dari basis data Django ke basis data kosong (tanpa `SUMBER`, dipakai `DJANGO_DATABASE_URL`), lihat [Pindah dari versi Django](#pindah-dari-versi-django) |

---

## SSO dengan Esa Office

Akun pegawai dipusatkan di **Esa Office**, yang berperan sebagai penyedia identitas
OpenID Connect (OAuth 2.0 *Authorization Code* + PKCE). SANDO adalah klien OIDC
pertamanya. Kata sandi diketik hanya di halaman login Esa Office: SANDO tidak
pernah melihat, meneruskan, atau menyimpannya, dan token Esa Office tidak disimpan.

| | Esa Office | SANDO |
|---|---|---|
| Menjawab | Siapa orang ini: ASN, NIP, nama, perangkat daerah | Apa yang boleh ia lakukan di sini: peran, OPD yang datanya terlihat, akun aktif atau tidak |
| Menyimpan | Akun dan kata sandi | Peran, OPD, dan tautan ke identitas Esa Office (`sub`) |

SSO menyala bila `ESA_OFFICE_ISSUER` diisi di `backend/.env`; dikosongkan, SANDO
memakai login lokal saja. Login lokal tidak dihapus: administrator awal (dibuat `seed`
atau `pengguna-buat --peran admin`) bisa masuk dengan kata sandi lokal sebagai cadangan
bila Esa Office sedang mati, dan begitu pula pengguna non-ASN yang memang tidak punya akun
Esa Office.

> Bagian ini mengandaikan Esa Office sudah menyediakan endpoint OIDC yang
> dijelaskan di [Kontrak untuk Esa Office](#kontrak-untuk-esa-office). Selama itu
> belum ada, biarkan `ESA_OFFICE_ISSUER` kosong.

### Alur

1. Tombol **Masuk dengan Esa Office** membuat `verifier` acak yang disimpan di
   `sessionStorage` tab itu, lalu mengarahkan browser ke
   `GET /api/auth/esa/mulai?tantangan=SHA256(verifier)`.
2. Backend membuat `state`, `nonce`, dan pasangan PKCE (S256), menyimpannya di cookie
   bertanda tangan (`sando_esa`: HttpOnly, SameSite=Lax, Secure di luar mode DEBUG,
   hanya terkirim ke `/api/auth/esa/`, berlaku 10 menit), lalu mengalihkan browser ke
   `authorization_endpoint` Esa Office.
3. Pengguna login di Esa Office, yang mengalihkan browser ke
   `ESA_OFFICE_REDIRECT_URI` (`/api/auth/esa/callback?code=…&state=…`).
4. Backend mencocokkan `state` dengan cookie, menukar `code` di `token_endpoint`
   (client secret + `code_verifier`), lalu memeriksa ID token: tanda tangan lewat
   JWKS, `iss`, `aud`, `exp`, `iat`, dan `nonce`.
5. Backend mencari atau membuat akun SANDO untuk `sub` itu (aturan di bawah),
   menerbitkan tiket sekali pakai (berlaku 60 detik; yang disimpan hanya hash-nya)
   yang terikat ke `tantangan` tadi, lalu mengalihkan browser ke
   `ESA_OFFICE_FRONTEND_URL#esa_tiket=…`. Fragmen URL tidak pernah dikirim ke server
   mana pun.
6. Frontend menukar tiket beserta `verifier` lewat `POST /api/auth/esa/tukar` dan
   menerima JWT SANDO (HS256, 12 jam) yang sama persis dengan hasil login lokal.
   Dependensi `pengguna_saat_ini` (`app/deps.py`) dan semua hak akses tidak berubah.

`verifier` di langkah 1 dan 6 menutup *login CSRF*: tanpanya, orang yang punya akun
Esa Office bisa menyelesaikan login di browsernya sendiri lalu mengirim korban
tautan `https://<frontend>/#esa_tiket=…`, dan korban masuk sebagai dirinya.
`verifier` si penyerang tidak ada di browser korban, jadi tiketnya tidak bisa
ditukar (dan satu percobaan salah sudah menghanguskan tiketnya).

| Persyaratan | Penerapan di SANDO |
|---|---|
| HTTPS | Issuer, redirect URI, alamat frontend, dan semua endpoint dari dokumen discovery wajib `https://` (`http` hanya untuk `localhost` saat uji). Alamat yang memuat `#`, spasi, atau `user:sandi@` ditolak. |
| Tanda tangan | Hanya algoritma asimetris (bawaan RS256/ES256). Kunci diambil dari JWKS dan dicocokkan lewat `kid`; `none`, `HS*`, dan kunci `oct` ditolak, dan algoritma ditentukan setelan SANDO, bukan header token. |
| Masa berlaku | `exp` dan `iat` wajib (toleransi selisih jam 60 detik). Tiket SANDO 60 detik sekali pakai; JWT SANDO 12 jam. |
| Klien terdaftar | `client_id` dan `client_secret` dari Esa Office. Rahasia hanya di `.env` server: tidak pernah ke frontend, URL, atau log. |
| `state` | Acak, diikat ke browser lewat cookie; callback tanpa `state` yang cocok ditolak. |
| `nonce` | Acak per login; harus sama dengan klaim `nonce` di ID token. |
| Redirect URI | Selalu dari setelan SANDO (bukan dari permintaan) dan harus persis sama dengan yang didaftarkan di Esa Office. |
| PKCE | S256, `code_verifier` acak per login. |
| `iss` dan `aud` | `iss` harus persis sama dengan `ESA_OFFICE_ISSUER`; `aud` harus memuat `client_id`. |

### Memasang SSO

1. **Daftarkan SANDO di Esa Office** sebagai klien rahasia (*confidential client*):
   `client_id`, `client_secret`, dan satu redirect URI persis
   `https://<backend-sando>/api/auth/esa/callback` (tanpa wildcard).
2. Di server: `uv sync`, lalu `uv run alembic upgrade head` (revisi awal sudah memuat
   kolom Esa Office pada OPD dan pengguna, serta tabel tiket masuk).
3. Isi `backend/.env`:

   ```bash
   ESA_OFFICE_ISSUER=https://esa-office.rotendaokab.go.id   # contoh; pakai issuer yang sebenarnya
   ESA_OFFICE_CLIENT_ID=sando
   ESA_OFFICE_CLIENT_SECRET=<dari Esa Office; hanya di server>
   ESA_OFFICE_REDIRECT_URI=https://<backend-sando>/api/auth/esa/callback
   ESA_OFFICE_FRONTEND_URL=https://<frontend-sando>
   ```

   `ESA_OFFICE_ISSUER` harus persis sama dengan `issuer` di dokumen discovery Esa Office,
   dan tanpa `#`: bagian alamat setelah `#` (mis. `https://…/#/api/…`) adalah rute halaman
   web yang tidak pernah sampai ke server, jadi bukan alamat API.
4. Jalankan `uv run python -m app.cli esa-office-cek` **dari server SANDO**. Perintah ini
   memeriksa setelan, dokumen discovery, dan JWKS Esa Office apa adanya (tanpa menulis ke
   basis data dan tanpa menampilkan rahasia), mencetak redirect URI yang harus
   didaftarkan, dan berhenti dengan galat bila ada yang salah. Firewall atau daftar putih
   domain bisa berbeda antara laptop dan server.
5. Coba masuk dengan satu akun nyata sebelum dibuka untuk semua pengguna.

Frontend tidak punya setelan baru: tombol muncul sendiri bila backend melaporkan SSO
menyala (`GET /api/auth/opsi`). Di produksi frontend harus dilayani lewat `https://`:
browser hanya menyediakan Web Crypto (untuk `verifier`) di halaman https atau
`localhost`.

Setelan opsional:

| Variabel | Bawaan | Arti |
|---|---|---|
| `ESA_OFFICE_SCOPE` | `openid profile` | Harus memuat `openid`. |
| `ESA_OFFICE_ALGORITMA` | `RS256,ES256` | Algoritma tanda tangan ID token yang diterima. Hanya yang asimetris (`RS`/`PS`/`ES` 256–512); `HS256` atau `none` ditolak. |
| `ESA_OFFICE_TIMEOUT` | `8` | Detik, untuk tiap panggilan jaringan ke Esa Office. Nilai yang bukan angka positif menghentikan aplikasi dengan pesan yang menyebut nama variabelnya. |
| `ESA_OFFICE_TAUTKAN_NIP` | kosong | NIP verifikator/admin lama yang boleh ditautkan otomatis, dipisah koma (lihat [Aturan akun](#aturan-akun)). |
| `ESA_OFFICE_PETAKAN_OPD_OTOMATIS` | `1` | `0`: OPD hanya dikenali lewat `esa_id` yang diisi admin (lihat [Pemetaan perangkat daerah](#pemetaan-perangkat-daerah)). |
| `ESA_OFFICE_LOGIN_LOKAL` | `1` | `0`: selama SSO menyala, kata sandi lokal hanya berlaku bagi administrator. Gunakan setelah semua pegawai pindah ke Esa Office. |

### Kontrak untuk Esa Office

Yang SANDO harapkan dari Esa Office. `backend/tests/idp_palsu.py` adalah contoh kecil yang
bisa dijalankan dari perilaku ini (khusus pengujian, bukan untuk produksi).

**Discovery** — `GET {ESA_OFFICE_ISSUER}/.well-known/openid-configuration` berisi
`issuer` (persis sama dengan `ESA_OFFICE_ISSUER`), `authorization_endpoint`,
`token_endpoint`, dan `jwks_uri`, semuanya `https://`; `userinfo_endpoint` opsional.
Bila diiklankan, SANDO memeriksa bahwa `response_types_supported` memuat `code`,
`code_challenge_methods_supported` memuat `S256`, `id_token_signing_alg_values_supported`
beririsan dengan `ESA_OFFICE_ALGORITMA`, dan `token_endpoint_auth_methods_supported`
memuat `client_secret_basic` (dipilih bila ada) atau `client_secret_post`. Bila tidak
diiklankan, SANDO memakai `client_secret_basic` dan tetap mengirim PKCE S256.

**`/authorize`** — Authorization Code. SANDO mengirim `response_type=code`, `client_id`,
`redirect_uri`, `scope`, `state`, `nonce`, `code_challenge`, `code_challenge_method=S256`,
dan `prompt=login` setelah pengguna keluar dari SANDO. Esa Office harus mengautentikasi
pengguna di halamannya sendiri, hanya menerima redirect URI yang terdaftar persis,
mengembalikan `code` dan `state` apa adanya, membalas `error=access_denied` bila
pengguna membatalkan, dan menghormati `prompt=login` (meminta kata sandi lagi walau sesi
Esa Office masih hidup).

**`/token`** — `POST` form-urlencoded: `grant_type=authorization_code`, `code`,
`redirect_uri`, `code_verifier`. Klien mengautentikasi diri dengan header Basic atau
`client_id` dan `client_secret` di badan. Kode berumur pendek dan sekali pakai, PKCE S256
diperiksa di sini, dan kode yang salah/terpakai/kedaluwarsa dijawab
`400 {"error": "invalid_grant"}`. Balasan memuat `id_token` (dan `access_token` bila
`userinfo_endpoint` dipakai).

**ID token** — JWT bertanda tangan RS256 atau ES256 dengan kunci dari `jwks_uri`
(`kid` di header; wajib bila JWKS punya lebih dari satu kunci yang cocok) dan klaim:

| Klaim | Wajib | Dipakai SANDO untuk |
|---|---|---|
| `iss` | ya | Harus persis sama dengan `ESA_OFFICE_ISSUER`. |
| `aud` | ya | Harus memuat `client_id` SANDO (bila lebih dari satu, `azp` harus `client_id`). |
| `exp`, `iat` | ya | Masa berlaku (toleransi jam 60 detik). Buat berumur pendek: ID token hanya dipakai sekali, saat callback. |
| `nonce` | ya | Harus sama dengan nilai yang dikirim SANDO. |
| `sub` | ya | Identitas tetap pengguna di Esa Office: stabil, unik, dan tidak pernah dipakai ulang oleh orang lain (≤ 255 karakter). Satu-satunya kunci penautan akun. |
| `name` | ya | Nama tampil; mengikuti Esa Office di setiap login. |
| `perangkat_daerah.id` | ya | ID perangkat daerah yang stabil (≤ 100 karakter), dipetakan ke OPD SANDO. |
| `perangkat_daerah.name` | disarankan | Dipakai untuk pemasangan pertama ke OPD dan untuk pesan log. |
| `nip` | disarankan | Angka saja (≤ 25 digit). Tanpa NIP, akun hanya bisa ditautkan lewat `sub`. |
| `phone_number`, `email` | opsional | Boleh ada; SANDO tidak membaca dan tidak menyimpannya. |

`name`, `nip`, dan `perangkat_daerah` yang tidak ada di ID token dilengkapi dari
`userinfo_endpoint` bila tersedia (`Authorization: Bearer <access_token>`); `sub` di
sana harus sama dengan ID token, dan klaim di ID token yang menang.

**JWKS** — `jwks_uri` memuat kunci publik RSA atau EC (kunci `oct` diabaikan). SANDO
menyimpannya satu jam dan, bila ada `kid` yang tak dikenal, mengunduh ulang paling
sering sekali per 30 detik, jadi rotasi kunci cukup dengan menerbitkan kunci baru
berikut `kid` baru.

### Aturan akun

| Hal | Perilaku |
|---|---|
| Penautan | Akun SANDO ditautkan ke `sub` Esa Office (kolom `identity_provider` = `esa-office` dan `external_subject`, unik bila terisi), bukan ke nama, NIP, atau telepon. |
| Pengguna baru | Dibuat otomatis saat login pertama sebagai **operator** di OPD hasil pemetaan, tanpa kata sandi lokal dan **tanpa tanda Admin OPD**. Username = NIP (atau `esa-…` bila NIP kosong atau bentrok). |
| Admin OPD | Tidak pernah datang dari Esa Office dan tidak pernah diubah oleh login. Administrator/verifikator menandai akunnya lewat Kelola Akun (sakelar **Admin OPD**) atau `pengguna-ubah USERNAME --admin-opd`; tanpa tanda itu pegawai tetap bisa masuk, mengelola inovasi OPD-nya, dan melihat IIPD unitnya, tetapi tidak membuka Satuan Perangkat Daerah. |
| Peran | Tidak pernah datang dari Esa Office. Untuk menaikkan peran, pegawai masuk sekali lalu administrator mengubah perannya: `pengguna-ubah USERNAME --peran verifikator`. Administrator awal tetap disediakan terpisah (`seed`). |
| Akun SANDO lama | Dipakai ulang lewat NIP: akun yang belum punya identitas Esa Office dan `nip`-nya sama persis ditautkan satu kali; seterusnya hanya `sub` yang dipakai. Lebih dari satu akun ber-NIP sama, atau NIP yang sudah ditautkan ke `sub` lain (mis. akun Esa Office dibuat ulang), ditolak (`akun_ganda`) sampai administrator membereskannya (`pengguna-lepas-tautan USERNAME` pada akun yang keliru). |
| Verifikator/admin lama | Bila punya kata sandi lokal, **tidak** ditautkan otomatis: login ditolak (`belum_ditautkan`) sampai NIP-nya didaftarkan di `ESA_OFFICE_TAUTKAN_NIP`. Daftarkan hanya setelah dipastikan pemilik NIP itu di Esa Office memang pemegang akunnya. Operator lama tidak perlu didaftarkan. |
| Nama dan NIP | Nama mengikuti Esa Office di setiap login; NIP diperbarui bila belum dipakai akun lain. |
| Identitas tak lengkap | Tanpa `name` atau `perangkat_daerah.id`, atau dengan `nip` yang bukan angka: ditolak (`identitas_tidak_lengkap`). |
| Akun dinonaktifkan di SANDO | Ditolak (`akun_nonaktif`); login tidak pernah mengaktifkannya kembali. |
| Login lokal | Bawaan: tetap bisa bagi akun yang punya kata sandi lokal. Dengan `ESA_OFFICE_LOGIN_LOKAL=0`, hanya administrator; **Kelola Akun** lalu menolak (409) pembuatan akun dan reset sandi, karena kata sandi lokal tidak dipakai lagi (menonaktifkan/mengaktifkan tetap bisa). |
| Catatan | Penautan, pembuatan akun, pemasangan OPD, dan perpindahan OPD tercatat di log aktivitas; login lewat Esa Office diberi keterangan “via Esa Office”. |

### Pemetaan perangkat daerah

`perangkat_daerah.id` dari Esa Office dipetakan ke OPD SANDO lewat kolom **`OPD.esa_id`**
(unik bila terisi; diisi administrator dengan `opd-esa-id KODE ESA_ID`, daftarnya di
`opd-daftar`). Bila belum ada OPD yang memegang ID itu dan
`ESA_OFFICE_PETAKAN_OPD_OTOMATIS=1` (bawaan), SANDO memasangkannya sendiri ke
**tepat satu** OPD aktif yang belum punya `esa_id` dan yang kode, singkatan, atau namanya
sama persis dengan `perangkat_daerah.name` atau ID-nya (huruf besar/kecil, tanda baca, dan
imbuhan “Kabupaten Rote Ndao” diabaikan). Tidak ada tebakan “mirip”: nol atau lebih dari
satu kecocokan berarti perangkat daerah itu tidak dikenal. Pasangan yang sudah terpasang
tidak pernah diubah oleh login (pemekaran atau penggabungan diperbaiki administrator
dengan `opd-esa-id`), dan pemasangan otomatis dicatat di log aktivitas.

Pemasangan otomatis mempercayai pasangan ID–nama yang pertama kali dikirim Esa Office.
Untuk kontrol penuh di produksi, isi `esa_id` semua OPD lebih dulu, lalu set
`ESA_OFFICE_PETAKAN_OPD_OTOMATIS=0`.

### Mutasi ASN (pindah perangkat daerah)

Esa Office adalah sumber kebenaran tempat tugas; SANDO hanya menyesuaikan akses datanya.

- **Operator mengikuti Esa Office di setiap login.** Bila `perangkat_daerah.id` berubah,
  akun dipindah ke OPD hasil pemetaan yang baru dan perpindahan itu dicatat di log
  aktivitas (“pindah OPD via Esa Office”, `LAMA -> BARU`). Setelahnya operator hanya
  melihat data OPD baru. Inovasi dan berkas lama tetap milik OPD lama, karena data SANDO
  menempel pada OPD, bukan pada orangnya.
- **Perangkat daerah baru yang belum dikenal SANDO = login ditolak**
  (`opd_tidak_dikenal`), bukan dibiarkan di OPD lama: operator yang sudah pindah tidak
  boleh terus melihat data OPD asalnya. Administrator memasangkan OPD barunya
  (`opd-esa-id`), lalu pegawai mencoba lagi.
- **Verifikator dan admin tidak dipindahkan** (mereka melihat semua OPD), dan
  perangkat daerah yang tak dikenal tidak menghalangi mereka masuk. OPD dari Esa Office
  hanya diisikan bila akunnya belum punya OPD.
- **Berlaku di login berikutnya.** SANDO baru tahu pegawai itu pindah saat ia masuk lagi
  lewat Esa Office; sampai itu, ia masih memakai OPD lama. Untuk pemindahan yang
  mendesak, nonaktifkan akunnya atau ubah OPD-nya (`pengguna-ubah USERNAME --opd KODE`;
  untuk operator, nilai itu ditimpa lagi oleh Esa Office saat login berikutnya).

### Bila pegawai gagal masuk

Layar login hanya menampilkan pesan tetap yang dipilih frontend dari kode di bawah;
isi alamat tidak pernah ditampilkan. Alasan rinci ada di log server (logger
`app.esa_office` dan `app.esa_akun`, di keluaran uvicorn atau log platform tempat SANDO berjalan).

| Kode | Biasanya karena | Tindakan |
|---|---|---|
| `dibatalkan` | Pengguna menekan batal di Esa Office. | — |
| `kedaluwarsa` | Login lebih dari 10 menit, cookie diblokir, callback dibuka di browser lain, dua login dimulai bersamaan di browser yang sama (cookie saling menimpa), atau kode otorisasi sudah terpakai. | Ulangi dari tombol Masuk. |
| `tiket` | Tiket sudah terpakai/kedaluwarsa, atau bukan dari tab ini. | Ulangi dari tombol Masuk, di tab yang sama. |
| `tidak_tersedia` | Esa Office mati/lambat, server SANDO tidak boleh keluar ke domainnya (firewall, daftar putih), atau setelan salah. | `esa-office-cek`, lalu periksa log. |
| `opd_tidak_dikenal` | Perangkat daerahnya belum dipetakan ke OPD. | `opd-esa-id KODE ESA_ID`. |
| `akun_nonaktif` | Akun SANDO-nya dinonaktifkan. | `pengguna-ubah USERNAME --aktif` bila memang sah. |
| `belum_ditautkan` | Akun verifikator/admin lama dengan kata sandi lokal. | Daftarkan NIP-nya di `ESA_OFFICE_TAUTKAN_NIP`. |
| `identitas_tidak_lengkap` | Esa Office tidak mengirim `name`, `perangkat_daerah.id`, atau `nip` yang wajar. | Lengkapi data di Esa Office. |
| `akun_ganda` | NIP sama di beberapa akun SANDO, atau sudah ditautkan ke `sub` lain. | `pengguna-lepas-tautan USERNAME`, atau rapikan NIP dengan `pengguna-ubah`. |
| `gagal` | Lainnya (termasuk ID token ditolak atau galat tak terduga). | Lihat log server. |

### Batasan yang perlu diketahui

- **Pencabutan tidak seketika.** JWT SANDO tetap sah sampai 12 jam setelah akses pegawai
  dicabut di Esa Office. Untuk memutusnya segera, nonaktifkan akunnya di SANDO
  (`pengguna_saat_ini` menolak token akun nonaktif pada permintaan berikutnya).
- **Keluar belum terpusat.** Keluar dari SANDO hanya mengakhiri sesi SANDO; sesi di Esa
  Office tetap hidup (endpoint `/logout` Esa Office belum dipakai). Supaya komputer
  bersama aman, login Esa Office berikutnya di browser itu otomatis memakai
  `prompt=login`.
- **Login harus selesai di tab yang sama.** `verifier` ada di `sessionStorage` tab yang
  memulai login; membuka tautan callback di browser atau tab lain berakhir di galat
  `tiket`. Mulai ulang saja.
- **Unik NIP dicek saat login, bukan oleh basis data**, karena kolom `nip` lama boleh
  kosong atau kembar. Batasan unik yang ditegakkan basis data adalah `esa_id` dan pasangan
  (`identity_provider`, `external_subject`) (indeks unik parsial PostgreSQL).
- **Cache per proses.** Dokumen discovery dan JWKS disimpan satu jam per proses (kegagalan
  discovery diingat 15 detik); bila ada beberapa worker atau instans fungsi, tiap
  proses mengunduh sendiri.
- **Aplikasi daerah lain.** Esa Office dimaksudkan menjadi SSO terpusat bagi semua
  aplikasi pemerintah daerah: tiap aplikasi mendaftar sebagai klien sendiri (`client_id`,
  rahasia, dan redirect URI sendiri) dan menentukan sendiri peran serta izinnya.
  Kontrak di atas tidak perlu berubah.

---

## Sebelum dipakai sungguhan

**Juknis IIPD yang dipakai masih draf.** Aturan IIPD di aplikasi ini mengikuti berkas "Draft Juknis
IIPD Rote Ndao 2026" (Bab VIII–XI) sebagaimana disesuaikan Bapperida: SIPD sama persis dengan SID juknis
IID dan hanya menilai tahap Penerapan; pembagi MAKS(2, n); Jumlah Inovasi 7,6 per inovasi (paling
banyak 10 inovasi); tanpa aturan minimal 6 pelayanan dasar dan tanpa syarat umur; syarat 300 kata dan
indikator mandatori SIPD tetap berlaku. Aturan IID mengikuti Surat BSKDN 400.10.11/1887/BSKDN. Bila
juknis yang disahkan atau pedoman Kementerian Dalam Negeri berubah, ubah katalog dan konstanta di
`app/iga.py`, sesuaikan angka di `tests/test_skor.py`, lalu jalankan `indikator-muat`.

**Katalog indikator** tersimpan di `app/iga.py`. `tests/test_skor.py` memverifikasinya terhadap
angka yang disebut juknis sendiri (IIPD: 24 / 111 / 76 / 187, bobot 25,2% / 74,8%; IID: 63 / 111 / 76 /
250; batas kategori keduanya). Jalankan uji itu setiap kali katalog atau konstanta disunting, lalu
`indikator-muat` untuk menyegarkan katalog di basis data.

Konstanta IIPD (`BOBOT_SPD`, `BOBOT_SIPD`, `PEMBAGI_MINIMAL_PD`, `BOBOT_JUMLAH_INOVASI_PD`,
`BATAS_INOVASI_PD`, `KATEGORI_IIPD` di `app/iga.py`) berlaku sama untuk semua periode. Parameter IID
berbeda tiap tahun: `iga.PARAMETER_IID_TAHUNAN` (pembagi minimal dan minimal urusan wajib),
`iga.jendela_penerapan(tahun)` (jendela umur inovasi), dan `iga.URUSAN_YANDAS` (enam urusan wajib
pelayanan dasar). Nilai tiap periode tersimpan di tabel periode dan bisa dikoreksi dengan `periode-iid`.
Syarat 300 kata dan indikator mandatori ada di `app/penilaian.py`.

**Unit Pelaksana** (UPTD, Puskesmas, SD, SMP) belum ada di daftar OPD bawaan. Daftarkan yang akan
dinilai dengan `opd-tambah`, lalu buat akun operatornya (beri tanda Admin OPD bila akun itu yang mengisi
Satuan Perangkat Daerah unitnya).

**Daftar OPD** di `app/data_awal.py` memuat 46 perangkat daerah Rote Ndao.
Cek ulang terhadap Perda SOTK yang berlaku bila ada pemekaran/penggabungan OPD
setelahnya.

**Ganti SECRET_KEY**, kata sandi administrator hasil `seed`, dan sandi awal operator
(`admin123` bila tidak diganti).

**CORS.** Selain `CORS_ORIGINS`, backend menerima origin `https://*.vercel.app`
(pola tetap di `Settings.cors_origin_regex`, untuk pratinjau Vercel). Token dikirim lewat
header `Authorization`, bukan cookie, jadi origin lain tidak bisa memakai sesi pengguna;
ubah pola itu bila frontend tidak di Vercel.

---

## Menaikkan ke produksi (VPS / server sendiri)

Di `backend/.env`:

```bash
DEBUG=0
SECRET_KEY=<acak, 50 karakter>
ALLOWED_HOSTS=inovasi.rotendaokab.go.id
CORS_ORIGINS=https://inovasi.rotendaokab.go.id
DB_NAME=simonda
DB_USER=simonda
DB_PASSWORD=<acak>
DB_HOST=localhost
```

```bash
cd backend
uv sync --no-dev
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 3 \
    --proxy-headers --forwarded-allow-ips=127.0.0.1
```

Taruh Nginx di depan sebagai reverse proxy dengan sertifikat HTTPS, dan teruskan `Host` dan
`X-Forwarded-Proto` (`--proxy-headers` hanya mempercayainya dari alamat di
`--forwarded-allow-ips`; tanpa itu pengalihan https berputar-putar, atau isi `SSL_REDIRECT=0`
bila TLS memang diakhiri di depan dan tidak diteruskan). Saat `DEBUG=0`, HSTS, cookie aman, dan
pengalihan SSL menyala sendiri. Jalankan uvicorn lewat systemd atau pengawas proses lain,
dan jalankan `uv run alembic upgrade head` setiap kali menarik kode baru. Revisi 0003 dan 0004 (aturan
IIPD dan IID) butuh langkah tambahan; lihat
[Beralih ke aturan IID dan IIPD](#beralih-ke-aturan-iid-dan-iipd-basis-data-yang-sudah-berisi-data).

Berkas bukti dukung disimpan di `backend/media/` (atau `MEDIA_ROOT`) bila R2 tidak dipakai. Folder
ini wajib masuk jadwal backup — isinya SK, laporan, dan foto kegiatan yang tidak ada salinannya di
tempat lain. Backup basis data saja tidak cukup. Di luar mode `DEBUG` folder ini tidak dilayani
aplikasi; berkas lokal tidak bisa diunduh lewat `/media` di produksi, jadi pakai R2 bila
bukti dukung harus bisa dibuka dari frontend.

Simpan juga `LogAktivitas` (jejak audit) minimal satu siklus penilaian penuh.

---

## Docker (lokal)

`docker-compose.yml` di akar repositori menjalankan dua layanan: `db` (PostgreSQL 16) dan `api` (backend SANDO,
dibangun dari `backend/Dockerfile`). Frontend tidak ikut: jalankan `npm run dev` seperti biasa, Vite meneruskan
`/api` ke `localhost:8000`. Butuh Docker dengan Compose v2 (Docker Desktop, atau Docker Engine di WSL2).

```bash
docker compose up -d --build     # pertama kali membangun image (beberapa menit); skema dibuat otomatis saat api menyala
docker compose ps                # tunggu db dan api berstatus healthy
docker compose exec api python -m app.cli seed --tahun 2027      # data awal, sekali saja; catat sandi admin
docker compose logs -f api       # ikuti log backend
docker compose down              # berhenti; data tetap ada di volume
docker compose down -v           # berhenti DAN menghapus basis data serta berkas unggahan
```

Backend ada di `http://127.0.0.1:8000` (dokumentasi di `/api/docs`) dan PostgreSQL di `127.0.0.1:5432`; keduanya
hanya dibuka ke komputer itu sendiri, bukan ke jaringan. Perintah CLI apa pun dijalankan dengan
`docker compose exec api python -m app.cli …`.

| Hal | Isi |
|---|---|
| Basis data | Pengguna, sandi, dan basis data `sando`. Basis data kedua, `sando_uji` (untuk pytest), dibuat otomatis saat volume baru pertama kali dibuat; pada volume yang sudah ada: `docker compose exec db createdb -U sando sando_uji` |
| Volume | `pgdata` (basis data) dan `media` (berkas bukti dukung bila R2 tidak dipakai) |
| Setelan | Berkas `.env` di akar repositori, salinan `.env.example`; semuanya opsional. Ini **bukan** `backend/.env`, yang hanya dibaca saat backend dijalankan langsung dengan `uv` |

Cara yang paling praktis untuk sehari-hari: hanya basis datanya di Docker (`docker compose up -d db`), sedangkan
backend dan frontend dijalankan seperti di [Mulai cepat (lokal)](#mulai-cepat-lokal). Jangan menjalankan layanan
`api` Docker bersamaan dengan `uv run fastapi dev`: keduanya memakai port 8000 (atur `API_PORT` di `.env` bila
memang ingin dua-duanya).

**Memindahkan data Django ke PostgreSQL di Docker.** `db.sqlite3` sengaja tidak masuk image (`.dockerignore`),
jadi perintahnya dijalankan dari komputer, dengan `backend/.env` yang menunjuk ke PostgreSQL Docker
(`DB_HOST=localhost`; `DB_NAME`, `DB_USER`, dan `DB_PASSWORD` berisi `sando`):

```bash
docker compose up -d db
cd backend
uv run alembic upgrade head
uv run python -m app.cli migrasi-django db.sqlite3 --dry-run
uv run python -m app.cli migrasi-django db.sqlite3
uv run python -m app.cli indikator-muat          # periode aktif; untuk periode lain: indikator-muat 2026
```

Basis data tujuan harus kosong dan **tidak** boleh di-`seed` lebih dulu; rinciannya ada di
[Pindah dari versi Django](#pindah-dari-versi-django).

**Isi image.** `backend/Dockerfile` bertahap dua. Tahap pertama memasang dependensi persis menurut `uv.lock`
(`uv sync --locked --no-dev`). Tahap kedua, `python:3.14-slim` tanpa uv dan tanpa kompiler, berjalan sebagai
pengguna biasa (uid 10001), bukan root. Titik masuknya, `backend/docker-entrypoint.sh`:

1. menjalankan `alembic upgrade head` setiap kali kontainer menyala (aman diulang); bila basis data belum siap,
   dicoba lagi sampai `MIGRASI_PERCOBAAN` kali (bawaan 10, jeda 3 detik), lalu berhenti dengan pesan yang jelas;
2. menjalankan uvicorn di `0.0.0.0:$PORT` (bawaan 8000) dengan `--proxy-headers`, karena kontainer hanya
   dijangkau lewat proxy yang meneruskan `X-Forwarded-Proto`. Bila kontainer dijalankan dengan perintah sendiri
   (`docker compose run --rm api python -m app.cli …`), perintah itu menggantikan uvicorn dan berjalan sesudah
   migrasi; `docker compose exec` masuk ke kontainer yang sudah berjalan.

Variabel khusus image: `PORT`, `WEB_CONCURRENCY` (jumlah proses uvicorn, bawaan 1), `JALANKAN_MIGRASI=0` (lewati
migrasi), dan `MIGRASI_PERCOBAAN`; selebihnya variabel backend biasa (lihat
[`backend/.env.example`](backend/.env.example)). Konteks build adalah folder `backend/`
(`docker build -t sando-api backend`), dan `.dockerignore` membuang `.env`, `db.sqlite3*`, `.venv`, `tests`, dan
`media` dari konteks supaya rahasia dan data tidak ikut ke image. `GET /api/health` menjawab
`{"status":"ok"}` tanpa login dan tanpa menyentuh basis data; dipakai healthcheck compose dan bisa dipakai
pemantau uptime.

Compose memakai `DB_*`, bukan `DATABASE_URL`: URL ke host selain localhost otomatis diberi `ssl=require`,
sedangkan PostgreSQL di compose tidak memakai SSL. Nilai bawaan compose (sandi `sando`, `DEBUG=1`, kunci contoh)
**hanya untuk lokal**.

**`.gitignore`.** Repositori ini mengabaikan `docker-compose.yml`, `Dockerfile`, `.dockerignore`, dan `nginx.conf`
di mana pun. Tiga berkas Docker SANDO dikecualikan dari aturan itu (`!/docker-compose.yml`,
`!/backend/Dockerfile`, `!/backend/.dockerignore`) karena Render membangun image dari repositori dan harus
menemukan Dockerfile-nya di Git; berkas Docker lain tetap diabaikan. Bila sebuah berkas tidak muncul di
`git status`, periksa dengan `git check-ignore -v <berkas>`.

---

## Deploy ke Render (Docker), Neon, dan R2

Susunan gratisnya: backend sebagai **Web Service Docker** di [Render](https://render.com), frontend sebagai
**Static Site** Render, PostgreSQL di [Neon](https://neon.com), dan berkas bukti dukung di Cloudflare R2.
Alternatif lain ada di [bagian Vercel](#deploy-tanpa-server-sendiri-vercel--postgresql-terkelola--r2).

| Bagian | Layanan | Catatan |
|---|---|---|
| Backend | Render, Web Service (Language: Docker) | Image dari `backend/Dockerfile`; skema dibuat otomatis tiap kali menyala |
| Basis data | Neon (PostgreSQL) | `DATABASE_URL` |
| Berkas bukti dukung | Cloudflare R2 | **Wajib**: sistem berkas layanan gratis Render tidak permanen |
| Frontend | Render, Static Site | Berkas statis hasil `npm run build` |

**1. Neon.** Buat proyek, lalu salin connection string-nya (bentuk
`postgresql://…@ep-….neon.tech/neondb?sslmode=require`). Pakai string **langsung**, bukan yang memuat `-pooler`:
backend punya kolam sambungan sendiri dan memeriksa sambungan sebelum memakainya, jadi aman terhadap Neon yang
tidur. Bila tetap memakai endpoint `-pooler`, isi juga `DB_PGBOUNCER=1`. Pilih wilayah Neon dan Render yang
berdekatan (mis. Singapore, bila tersedia di akunmu).

**2. R2.** Buat bucket dan token API S3 dengan hak baca-tulis pada bucket itu. Hasilnya mengisi
`R2_ENDPOINT_URL` (`https://<account_id>.r2.cloudflarestorage.com`), `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
dan `R2_BUCKET_NAME`. Berkas dibuka dari frontend lewat tautan bertanda tangan sementara, jadi bucket tidak perlu
dibuat publik.

**3. Backend: New → Web Service**, pilih repositori ini.

| Isian | Nilai |
|---|---|
| Language | Docker |
| Root Directory | `backend` |
| Dockerfile Path | `./Dockerfile` (bawaan); Docker Command dibiarkan kosong |
| Instance Type | Free |
| Health Check Path | `/api/health` (disarankan; perhatikan catatan `ALLOWED_HOSTS` di bawah) |

Environment Variables. Jangan isi `PORT`: Render mengisinya sendiri (bawaan 10000) dan image membacanya.

| Variabel | Nilai |
|---|---|
| `DEBUG` | `0` |
| `SECRET_KEY` | acak, dari `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DATABASE_URL` | connection string Neon (langkah 1) |
| `ALLOWED_HOSTS` | host layanan ini tanpa `https://`, mis. `sando-api.onrender.com` (domain sendiri ditambahkan dengan koma) |
| `CORS_ORIGINS` | alamat Static Site tanpa `/` di akhir, mis. `https://sando-web.onrender.com` |
| `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME` | dari langkah 2 |
| `ESA_OFFICE_*` | hanya bila SSO dipakai; `ESA_OFFICE_REDIRECT_URI` berbentuk `https://sando-api.onrender.com/api/auth/esa/callback` dan `ESA_OFFICE_FRONTEND_URL` berisi alamat Static Site (lihat [SSO dengan Esa Office](#sso-dengan-esa-office)) |

`ALLOWED_HOSTS` harus benar: aplikasi menjawab 400 untuk `Host` yang tidak terdaftar, termasuk pada pemeriksaan
kesehatan Render, yang memakai nama `onrender.com` layanan (atau domain sendiri yang sudah terverifikasi)
sebagai `Host`. `SSL_REDIRECT` dan `WEB_CONCURRENCY` biarkan bawaan.

**4. Deploy pertama dan data awal.** Saat menyala, kontainer menjalankan migrasi Alembic ke Neon, jadi skema
terbentuk sendiri; basis datanya masih kosong. Isi data pertama dari komputer. Untuk sementara isi
`DATABASE_URL=<string Neon>` di `backend/.env` (nilai di berkas itu mengalahkan shell; kosongkan lagi sesudahnya
supaya uji dan pengembangan tidak menyentuh data produksi), lalu:

```bash
cd backend
uv run python -m app.cli seed --tahun 2027           # basis data baru; atau, untuk data versi Django:
uv run python -m app.cli migrasi-django db.sqlite3   # lihat "Pindah dari versi Django": --dry-run lebih dulu, tanpa seed
```

**5. Frontend: New → Static Site**, repositori yang sama.

| Isian | Nilai |
|---|---|
| Root Directory | `frontend` |
| Build Command | `npm ci && npm run build` |
| Publish Directory | `dist` |
| Environment | `VITE_API_URL` = alamat backend, mis. `https://sando-api.onrender.com` (tanpa `/` di akhir dan tanpa `/api`) |

`VITE_API_URL` ditanam ke dalam berkas hasil build, jadi mengubahnya berarti deploy ulang Static Site. Bila build
gagal karena versi Node, isi variabel `NODE_VERSION` (mis. `22`). Aturan *rewrite* tidak diperlukan: SANDO tidak
punya rute sisi-klien (hasil login Esa Office kembali lewat fragmen `#`).

Urutan membuatnya: Web Service dulu (alamatnya menentukan `VITE_API_URL`), lalu Static Site, lalu isi
`CORS_ORIGINS` di Web Service dengan alamat Static Site dan deploy ulang.

**6. Periksa.** `curl -i https://sando-api.onrender.com/api/health` harus menjawab `200` dengan
`{"status":"ok"}`, dan `https://sando-api.onrender.com/api/docs` terbuka. Dari alamat Static Site, masuk sebagai
`admin`, unggah satu berkas bukti dukung (membuktikan R2 dan CORS), dan bila SSO dipakai, coba alur Esa Office.

**Perilaku paket gratis.**

- Web Service gratis tidur setelah 15 menit tanpa lalu lintas masuk; permintaan berikutnya membangunkannya
  (sekitar satu menit). Komputasi Neon gratis tidur setelah 5 menit tanpa aktivitas (tidak bisa diubah), jadi
  permintaan pertama sesudah itu juga sedikit lebih lambat.
- Agar backend tetap menyala, jadwalkan pemantau uptime atau cron gratis yang memanggil
  `GET https://sando-api.onrender.com/api/health` tiap 10 menit (`HEAD` juga dijawab). Titik itu tidak menyentuh
  basis data, jadi Neon tetap boleh tidur.
- Render memberi 750 jam instans gratis per bulan untuk satu *workspace*, dipakai bersama semua web service
  gratis. Satu layanan yang menyala terus memakai 720 sampai 744 jam: cukup untuk satu, tidak untuk dua. Bila
  jatah habis, web service gratis ditangguhkan sampai bulan berikutnya.
- Sistem berkas Render tidak permanen: semua berkas bukti dukung harus ke R2, jangan mengandalkan `MEDIA_ROOT`.
- Cukup satu instans dan satu proses uvicorn.

> Konfigurasi Render dan Neon di atas mengikuti dokumentasi kedua layanan (dibaca Desember 2026) dan belum
> dicoba di akun sungguhan dari repositori ini. Image dan titik masuknya sudah dicoba tiruan di komputer
> (pengguna biasa, `PORT`, `DEBUG=0`, pemeriksaan `Host`, CORS, dan pengalihan HTTPS), tetapi bukan lewat
> `docker build` sungguhan. Uji lebih dulu pada layanan percobaan sebelum mengarahkan domain produksi.

---

## Deploy tanpa server sendiri (Vercel + PostgreSQL terkelola + R2)

Pilihan lain selain [Render](#deploy-ke-render-docker-neon-dan-r2).

`vercel.json` di akar repo mendefinisikan dua layanan Vercel dari satu repositori: `backend` (FastAPI,
entrypoint `app.main:app`) dan `frontend` (Vite), dengan `/api/*` diteruskan ke backend. Susunan yang
dimaksud:

| Bagian | Layanan | Peran |
|---|---|---|
| Backend | [Vercel](https://vercel.com/docs/services) (layanan FastAPI) | Fungsi Python; Python 3.14 dipilih lewat `backend/.python-version` |
| Basis data | PostgreSQL terkelola, mis. [Neon](https://neon.tech) | `DATABASE_URL`; untuk endpoint ber-pooler isi `DB_PGBOUNCER=1` |
| Berkas bukti dukung | [Cloudflare R2](https://www.cloudflare.com/products/r2/) | **Wajib**: sistem berkas fungsi serverless tidak permanen |
| Frontend | Vercel (layanan Vite) atau Cloudflare Pages | Berkas statis hasil `npm run build` |

Variabel lingkungan di proyek Vercel (bukan berkas `.env`): `DEBUG=0`, `SECRET_KEY`, `ALLOWED_HOSTS`
(domain proyek, mis. `sando.example.com`), `CORS_ORIGINS`, `DATABASE_URL`, `DB_PGBOUNCER`, `R2_*`,
dan `ESA_OFFICE_*` bila SSO dipakai. `SSL_REDIRECT` biarkan bawaan; Vercel meneruskan skema asli lewat
`X-Forwarded-Proto`.

Skema tidak dibuat otomatis saat deploy. Jalankan migrasi dari mesin yang `backend/.env`-nya menunjuk
ke basis data produksi (laptop atau CI yang menulis `.env` dari rahasia), sebelum deploy pertama dan
setiap ada revisi Alembic baru:

```bash
cd backend
uv run alembic upgrade head
uv run python -m app.cli seed --tahun 2027      # hanya sekali, pada basis data kosong
```

> Konfigurasi Vercel di atas mengikuti dokumentasi layanan Vercel dan belum dicoba di akun sungguhan
> dari repositori ini. Uji lebih dulu pada proyek pratinjau: cek `/api/docs`, masuk lokal, unggah
> berkas ke R2, dan (bila dipakai) alur Esa Office, sebelum mengarahkan domain produksi.

---

## Beralih ke aturan IID dan IIPD (basis data yang sudah berisi data)

Untuk basis data FastAPI yang dibuat sebelum juknis IIPD, yaitu SPD 15 indikator tingkat daerah dan
SID bernomor 16–35 menurut Pedoman IGA. Dua revisi Alembic mengerjakannya berurutan: `0003` (SIPD
bernomor 1–20 dan Satuan Perangkat Daerah per unit) dan `0004` (IID kabupaten berdampingan dengan
IIPD, serta tanda Admin OPD). Latih langkah ini dulu pada salinan basis data.

```bash
# 1. Cadangkan basis data (mis. pg_dump -Fc). Turun ke revisi sebelumnya mengurangi data, lihat catatan di bawah.

cd backend
uv sync
uv run alembic upgrade head                      # 2. revisi 0003 lalu 0004: skema, penomoran, parameter IID, tanda Admin OPD
uv run python -m app.cli indikator-muat          # 3. muat 6 indikator Satuan Perangkat Daerah dan teks 20 indikator SIPD
                                                 #    (redaksi nomor 10 dan 15 mengikuti IID); bila ada beberapa periode:
                                                 #    indikator-muat TAHUN untuk tiap periode
uv run python -m app.cli periode-iid             # 4. periksa pembagi minimal dan minimal urusan wajib periode aktif
uv run python -m app.cli opd-tambah PKM-BATUTUA "Puskesmas Batutua"    # 5. tiap UPTD/Puskesmas/SD/SMP yang dinilai sendiri
uv run python -m app.cli pengguna-ubah USERNAME --admin-opd             # 6. tandai operator yang boleh mengisi SPD unitnya
```

Yang dilakukan kedua revisi pada data yang ada:

- `0003`: indikator SIPD (aspek `sid`) bernomor 16–35 dinomori ulang menjadi 1–20 pada baris yang sama.
  `id`-nya tetap, jadi seluruh nilai dan berkas bukti ikut tanpa disalin.
- `0003`: 15 indikator SPD tingkat daerah (nilai 0–3) diarsipkan sementara (nonaktif, nomor 101–115),
  `nilai_spd` mendapat kolom `opd_id` (SPD per unit), kolom keputusan verifikator, dan batas nilai 0–4.
- `0004`: aspek baru `spd_pd` (Satuan Perangkat Daerah, 6 indikator IIPD). Kode `spd` kembali berarti
  Satuan Pemerintah Daerah (15 indikator IID): lima belas indikator yang diarsipkan `0003` dikembalikan ke
  nomor semula dan diaktifkan lagi, lengkap dengan nilai dan berkasnya (`opd_id` kosong), jadi IID
  kabupaten memakai kembali isian SPD tingkat daerah yang lama. Enam indikator `spd` bernomor di bawah
  101 yang sempat dimuat sesudah `0003` pindah ke `spd_pd`. `nilai_spd` mendapat indeks unik parsial
  untuk baris tingkat kabupaten.
- `0004`: `periode.pembagi_minimal` dan `periode.min_urusan_yandas` kembali, terisi menurut tahun periode
  (2026: 12 dan 5; lihat tabel di [Dua indeks](#dua-indeks)).
- `0004`: kolom `pengguna.is_admin_opd`. Operator berkata sandi lokal (akun resmi OPD, tanpa identitas
  Esa Office) diberi `true`; akun yang ditautkan ke Esa Office tetap `false` dan diatur administrator.
- Teks indikator tidak dimuat oleh migrasi (migrasi sengaja tidak memakai kode aplikasi); itulah gunanya
  langkah 3. Kolom `spd_pd` baru baru terisi sesudah `indikator-muat`.

Sesudahnya, inovasi dan nilai SIPD yang ada langsung dihitung dengan aturan baru, IID kabupaten tampil
di beranda administrator/verifikator, dan Admin OPD tiap unit perlu mengisi 6 indikator SPD-nya;
selama belum terisi, skor SPD unit itu 0. Angka IIPD tidak bisa dibandingkan dengan proyeksi IID
(skala 250 poin): keduanya indeks berbeda.

Menurunkan revisi (`alembic downgrade`): `0004` ke `0003` mengarsipkan lagi SPD tingkat daerah (nomor 101
ke atas, nonaktif), mengembalikan nama `spd_pd` menjadi `spd`, dan membuang kolom baru
(`pengguna.is_admin_opd`, parameter IID periode); nilai SPD tidak ikut terhapus. `0003` ke `0002`
menghapus nilai SPD per unit. Cadangkan sebelum menurunkan.

---

## Pindah dari versi Django

Perintah `migrasi-django` memindahkan seluruh data (OPD, pengguna, periode, indikator, nilai
SPD/SID beserta daftar berkasnya, inovasi, log aktivitas) dari basis data Django ke basis data baru,
dengan `id` yang sama sehingga semua rujukan tetap utuh. Sumbernya berkas SQLite Django (mis.
`db.sqlite3`) atau DSN PostgreSQL basis data Django; sumber hanya dibaca, tidak diubah.

```bash
cd backend
uv run alembic upgrade head                           # skema baru, basis data tujuan KOSONG
uv run python -m app.cli migrasi-django db.sqlite3 --dry-run
uv run python -m app.cli migrasi-django db.sqlite3
```

- **Jangan jalankan `seed` lebih dulu.** Tujuan harus kosong (perintah menolak bila ada isinya);
  data awal ikut terbawa dari sumber.
- `--dry-run` memuat semuanya ke basis data tujuan lalu membatalkannya, jadi pelanggaran batasan
  ketahuan sebelum ada yang tersimpan. Laporan di awal mencantumkan galat (menghentikan migrasi)
  dan peringatan. Teks yang lebih panjang daripada kolom barunya dianggap galat; `--potong`
  memotongnya dengan peringatan.
- SQLite tidak menegakkan lebar `varchar`, PostgreSQL menegakkannya. Karena itu `inovasi.urusan`
  berlebar 255 karakter (revisi Alembic `0002`): di data asli isiannya berupa daftar urusan dipisah
  koma yang bisa lebih dari 100 karakter. Basis data yang dulu dibuat dari revisi `0001` dilebarkan
  oleh `uv run alembic upgrade head`.
- Sumber PostgreSQL: beri DSN-nya, atau isi `DJANGO_DATABASE_URL` supaya kata sandi basis data tidak
  tertulis di riwayat shell.
- Pengguna lama masuk dengan kata sandi lama: hash PBKDF2 Django dibawa apa adanya dan diganti
  Argon2 pada login pertama yang berhasil. Kata sandi yang tak dapat dipakai di Django (`!…`) atau
  kosong menjadi "tanpa kata sandi lokal" (hanya bisa masuk lewat Esa Office, atau setelah
  `pengguna-sandi`).
- Berkas bukti dukung tidak ikut dipindahkan oleh perintah ini. Kunci berkasnya disalin apa
  adanya, jadi arahkan `MEDIA_ROOT` ke folder `media/` lama atau `R2_*` ke bucket yang sama.
- Setelah selesai, urutan identitas (`id`) tiap tabel dilanjutkan dari `id` terbesar, dan sebuah
  catatan "migrasi dari Django (CLI)" ditambahkan ke log aktivitas. Periksa dengan `pengguna-daftar`,
  `opd-daftar`, dan `periode-daftar`.
- Tiket masuk Esa Office, sesi, dan tabel bawaan Django (`auth_group`, `django_admin_log`, dan
  sebagainya) tidak dipindahkan.
- Data Django berskema Pedoman IGA diterjemahkan ke aturan IID/IIPD saat dimuat (sama dengan migrasi
  Alembic `0003` dan `0004`): nomor indikator SID 16–35 menjadi SIPD 1–20; 15 indikator SPD tingkat daerah
  tetap (aspek `spd`, isian tingkat kabupaten untuk IID); `pembagi_minimal` dan `min_urusan_yandas` tiap
  periode diisi menurut tahunnya; operator berkata sandi lokal ditandai Admin OPD. Indikator Satuan
  Perangkat Daerah (`spd_pd`) belum ada di Django: jalankan `indikator-muat` sesudah migrasi (satu kali per
  periode), lalu `opd-tambah` untuk unit pelaksana yang dinilai sendiri (lihat
  [Beralih ke aturan IID dan IIPD](#beralih-ke-aturan-iid-dan-iipd-basis-data-yang-sudah-berisi-data)).

---

## Perbedaan dengan versi Django

- Semua rute tetap di bawah `/api` dengan kontrak yang sama untuk frontend, kecuali yang berubah
  karena aturan IIPD (butir terakhir di bawah); galat berbentuk `{"detail": ...}`. Dokumentasi interaktif pindah dari `/api/docs` Django Ninja ke `/api/docs`
  FastAPI (OpenAPI di `/api/openapi.json`).
- Django Admin dan `manage.py` diganti perintah CLI (`python -m app.cli`) dan menu Kelola Akun.
- Skema dikelola Alembic (`backend/alembic/`), bukan migrasi Django; SQLite tidak lagi didukung.
- Kata sandi lokal di-hash Argon2 (pwdlib), bukan PBKDF2; hash lama tetap berlaku (lihat di atas).
- Token akses JWT HS256 12 jam, sama seperti sebelumnya; kunci penandatangannya `SECRET_KEY`.
- Selain IID kabupaten (juknis IID Kemendagri 2026, seperti sebelumnya), SANDO kini menghitung IIPD per
  Perangkat Daerah/Unit Pelaksana (lihat [Dua indeks](#dua-indeks)). Rute baru: `/api/spd-opd` (Satuan
  Perangkat Daerah per unit; hanya Admin OPD, atau verifikator/administrator dengan `?opd_id=`) dan
  `PUT /api/akun-opd/{id}/admin-opd`. `/api/spd` tetap Satuan Pemerintah Daerah tingkat kabupaten,
  `/api/statistik/ringkasan` mengembalikan IID kabupaten (`mode: "iid"`, untuk administrator/verifikator)
  atau IIPD satu unit (`mode: "iipd"`, untuk operator atau dengan `?opd_id=`), dan `/api/statistik/opd`
  memuat rekap IIPD tiap unit.
- Deploy ke PythonAnywhere (WSGI + SQLite) tidak lagi berlaku: aplikasi ini ASGI dan butuh PostgreSQL.
