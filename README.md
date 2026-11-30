# SANDO Rote Ndao

Sistem Analisis dan Monitoring Data Inovasi Kabupaten Rote Ndao. Dipakai sepanjang tahun untuk
mengumpulkan inovasi dan mencicil bukti dukungnya, supaya saat window pelaporan
Innovative Government Award (IGA) dibuka, datanya tinggal disalin.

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

---

## Alur kerja

    Operator OPD                  Verifikator (Bapperida)
    ────────────                  ────────────────────────────
    buat inovasi (draft)
    isi bukti 21 indikator
    ajukan  ───────────────────▶  baca, periksa berkas
                                  ├─ kembalikan + catatan ─▶ status "revisi"
                                  └─ terima ──────────────▶ status "terverifikasi"
                                  verifikasi bukti per indikator
                                  ekspor CSV saat window IGA buka

Sistem menghitung **proyeksi Indeks Inovasi Daerah** memakai rumus asli Lampiran I
butir XI.B, dan menampilkannya dalam dua versi:

- **Klaim** — memakai parameter yang dipilih OPD sendiri.
- **Terverifikasi** — hanya nilai yang sudah dibenarkan verifikator, dan hanya
  inovasi yang lolos syarat kelayakan.

Angka kedua yang dibawa ke rapat. Selisihnya menunjukkan OPD mana yang melaporkan
lebih baik daripada kenyataannya.

Struktur penilaian mengikuti Lampiran II:

| Aspek | Isi | Skor maks | Porsi |
|---|---|---|---|
| SPD | 15 indikator daerah, 20 baris skor | 63 | 25,20% |
| SID | 20 indikator per inovasi | 111 | 44,40% |
| Jumlah Inovasi | dihitung otomatis | 76 | 30,40% |
| **Total** | | **250** | **100%** |

Tiap indikator punya tiga parameter. Skor satu baris = bobot x parameter terpilih.

## Lima aturan yang menentukan skor

**Seluruh 6 urusan wajib pelayanan dasar harus terpenuhi.** Kurang satu saja,
Skor Jumlah Inovasi jadi nol — hilang sampai 76 poin atau 30,4% dari skor
maksimum. Beranda menampilkan urusan mana yang masih kosong.

**Pembagi MAX(14, n).** Melaporkan kurang dari 14 inovasi tetap dibagi 14, jadi
rata-rata kematangan ikut turun. Sistem menampilkan berapa "kursi kosong" tersisa.

**Syarat umur inovasi.** Penerapan harus antara 1 Januari 2025 dan 31 Desember
2026, atau ada pengembangan dalam rentang itu. Rancang bangun minimal 300 kata.
Inovasi yang gagal syarat ini ditandai dan tidak ikut diekspor.

**Indikator tanpa bukti dukung tidak menyumbang skor.** Berlaku sama untuk
SPD dan SID: memilih parameter 1–3 tidak langsung terhitung — skor baris itu
tetap nol sampai ada bukti dukungnya (Bapperida untuk SPD, OPD pelapor untuk
SID). Bukti dukung boleh berupa **berkas terunggah atau tautan** — dokumen di
atas 1 MB tidak lolos batas unggah, jadi tautan (mis. Google Drive) dipakai
sebagai gantinya dan tetap membuka skor. `penilaian.ada_bukti()` dan
`penilaian.skor_nilai()` (`app/penilaian.py`) adalah satu-satunya titik sumber
kebenaran: keduanya mengecek berkas atau tautan sebelum menghitung `bobot x pilihan`,
dan dipakai baik untuk baris individual maupun agregat klaim/terverifikasi. Klaim
tanpa bukti sama sekali tidak boleh memengaruhi proyeksi indeks.

Setiap kali OPD mengubah bukti, status verifikasinya otomatis kembali ke
"menunggu". Bukti lama tidak bisa diam-diam diganti setelah disetujui.

**Format berkas dibatasi per jenis bukti.** SPD selalu PDF. SID juga PDF
secara default, kecuali indikator 35 (Video inovasi daerah) yang hanya
menerima berkas video, dan indikator 25 & 30 (Sosialisasi Inovasi Daerah,
Layanan Terintegrasi) yang menerima PDF maupun gambar (JPG/PNG) — keduanya
lazim berupa tangkapan layar atau foto kegiatan, bukan dokumen resmi.
`iga.ekstensi_sid_diizinkan()` menyimpan pemetaan ini, dipakai endpoint
unggah berkas (`app/routers/inovasi.py`) sebelum berkas disimpan; berkas dengan
ekstensi yang tidak sesuai ditolak (415) sebelum sempat menyentuh penyimpanan.

**Satu indikator boleh punya banyak berkas.** Mengunggah berkas baru menambah
daftar, bukan menimpa berkas sebelumnya — model `BerkasSPD`/`BerkasSID`
menyimpan tiap berkas sebagai baris tersendiri (relasi satu-ke-banyak ke
`NilaiSPD`/`NilaiSID`). Setiap berkas juga bisa dihapus satu per satu. Unggahan
menyimpan berkas lebih dulu lalu barisnya; bila penyimpanan baris gagal, berkasnya
dibuang lagi. Penghapusan membuang baris lebih dulu, lalu berkasnya dari penyimpanan
(lokal atau R2); bila penghapusan di penyimpanan itu gagal, galatnya dicatat di log
(`app.storage`) dan permintaan tetap berhasil, jadi berkas yatim bisa tertinggal dan
perlu dibersihkan manual.

**Indikator 33 (Kemanfaatan Inovasi) punya 6 basis ukur, OPD pilih satu.**
Sesuai Lampiran II butir 33 a–f, ambang parameter 1–3 berbeda tergantung basis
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
basis datanya (`CREATE DATABASE sando_uji`). Tanpa variabel itu, uji berbasis data dilewati.

| Berkas | Yang dibuktikan | Perlu PostgreSQL |
|---|---|---|
| `test_skor.py` | Katalog indikator dan rumus terhadap angka resmi pedoman (63 / 111 / 76 / 250; 25,20% / 44,40% / 30,40%), per baris dan agregat | tidak |
| `test_penilaian.py`, `test_rekap_docx.py`, `test_laporan_pdf.py` | Aturan bukti dukung, kelayakan, proyeksi; rekap Word; pembacaan PDF laporan | tidak |
| `test_esa_office.py` | Protokol OIDC terhadap Esa Office tiruan (`tests/idp_palsu.py`, menandatangani ID token RS256/ES256 sungguhan): PKCE, `state`, `nonce`, ID token palsu/kedaluwarsa, JWKS | tidak |
| `test_security.py`, `test_django_hash.py`, `test_sandi_pwdlib.py`, `test_kebijakan_sandi.py` | JWT, Argon2, hash PBKDF2 Django, kebijakan kata sandi | tidak |
| `test_config.py`, `test_storage.py`, `test_middleware.py`, `test_data_awal.py` | Konfigurasi dan URL basis data, penyimpanan lokal/R2, middleware, data awal | tidak |
| `test_cli.py`, `test_migrasi_django.py` | Pengurai argumen CLI, tampilan tabel, pembacaan dan pengubahan data Django (SQLite) | tidak |
| `test_kontrak.py` | Setiap kolom yang dibaca frontend benar-benar ada di respons API — inilah yang biasanya jebol saat backend diubah tetapi frontend belum menyusul | ya |
| `test_inovasi_alur.py`, `test_spd.py`, `test_proyeksi.py`, `test_ekspor.py` | Alur kerja: isolasi antar OPD, penguncian saat menunggu verifikasi, kelayakan, 6 dari 6 urusan, pembagi MAX(14, n), klaim versus terverifikasi, ekspor CSV/Word | ya |
| `test_akun_opd.py`, `test_auth_api.py`, `test_esa_akun.py` | Kelola Akun OPD, masuk lokal, aturan akun Esa Office (penautan, peran, OPD, mutasi, akun nonaktif) lewat API | ya |
| `test_seed.py`, `test_cli_db.py`, `test_impor_db.py`, `test_migrasi_django_db.py` | Data awal, perintah CLI, impor PDF, dan pemuatan data Django ke PostgreSQL sungguhan | ya |
| `test_migrasi.py` | Alembic: riwayat revisi, SQL offline, `upgrade`/`downgrade`, dan skema hasil migrasi identik dengan model | sebagian |

Uji skor membuktikan ulang angka resmi pedoman dari bobot yang dimasukkan; jalankan setiap kali
katalog di `app/iga.py` disunting. Uji yang mengubah skema (`test_migrasi.py`) memakai basis data
uji yang sama dan membuat ulang tabel model sesudahnya.

## Peta antarmuka

| Halaman | Siapa | Isi |
|---|---|---|
| Beranda | semua | Proyeksi indeks, batang komposisi 250 poin, dua aturan penentu |
| Daftar inovasi | semua | Operator hanya melihat OPD sendiri |
| Antrean verifikasi | verifikator | Inovasi berstatus menunggu, dengan lencana jumlah |
| Indikator daerah | verifikator | 20 baris SPD, dikelompokkan per variabel |
| Rekap OPD | verifikator | Rata skor per OPD dan daftar yang belum melapor |
| Kelola Akun | verifikator | Buat, nonaktifkan/aktifkan, dan reset sandi akun operator OPD (membuat akun dan reset sandi ditolak bila `ESA_OFFICE_LOGIN_LOKAL=0`) |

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

Kata sandi lokal minimal 10 karakter, bukan angka semua, dan bukan kata sandi yang terlalu umum.
Hindari `--sandi` di baris perintah (tersimpan di riwayat shell); tanpa opsi itu sandi diminta di
terminal, atau pakai `--sandi-stdin`.

| Peran | Bisa apa |
|---|---|
| Operator OPD | Hanya inovasi OPD-nya sendiri. Tidak bisa memverifikasi. |
| Verifikator | Melihat semua OPD, memverifikasi, mengekspor, kelola akun operator. |
| Administrator | Hak verifikator, ditambah masuk dengan kata sandi lokal tetap diizinkan walau `ESA_OFFICE_LOGIN_LOKAL=0`. Perintah CLI menolak menurunkan atau menonaktifkan administrator aktif yang terakhir. |

---

## Perintah CLI

`uv run python -m app.cli PERINTAH` (dari `backend/`) menggantikan `python manage.py ...` pada
versi Django. `--help` menjelaskan tiap perintah. Kode keluar: 0 berhasil, 1 bila perintah gagal
(galat yang dikenali tampil sebagai `Galat: …` di stderr tanpa traceback), 2 untuk salah pemakaian
argumen.

| Perintah | Fungsi |
|---|---|
| `seed` | Isi data awal: OPD, operator per OPD, periode aktif, katalog indikator, administrator. Aman diulang; tidak menimpa isian yang sudah diubah |
| `opd-daftar` | OPD beserta ID Esa Office dan jumlah akunnya |
| `opd-esa-id KODE [ESA_ID]` | Atur ID perangkat daerah di Esa Office (`--hapus` untuk mengosongkan) |
| `periode-daftar`, `periode-buat`, `periode-aktifkan` | Kelola periode penilaian; `periode-buat --tahun 2028 --aktif` membuat periode beserta katalog indikatornya |
| `indikator-muat [TAHUN]` | Segarkan katalog indikator sebuah periode dari `app/iga.py` (teks panduan tidak disentuh) |
| `indikator-panduan TAHUN KODE` | Isi teks panduan bukti dukung sebuah indikator (`--teks` atau `--berkas`) |
| `pengguna-daftar`, `pengguna-buat`, `pengguna-ubah`, `pengguna-sandi` | Kelola pengguna dan kata sandi lokal |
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
| Pengguna baru | Dibuat otomatis saat login pertama sebagai **operator** di OPD hasil pemetaan, tanpa kata sandi lokal. Username = NIP (atau `esa-…` bila NIP kosong atau bentrok). |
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

**Katalog indikator** diambil dari Lampiran II Surat Kepala BSKDN Nomor
400.10.11/1887/BSKDN tanggal 29 April 2026, tersimpan di `app/iga.py`.
`tests/test_skor.py` memverifikasinya terhadap angka yang disebut pedoman sendiri
(63 / 111 / 76 / 250 dan proporsi 25,20% / 44,40% / 30,40%). Jalankan uji itu
setiap kali katalog disunting, lalu `indikator-muat` untuk menyegarkan katalog di basis data.

Sistem ini sudah dikonfigurasi untuk tahun 2027 (`PEMBAGI_MINIMAL=14`,
`MIN_URUSAN_YANDAS=6` — seluruh 6 urusan yandas wajib terpenuhi, tidak ada
slack). Untuk tahun berikutnya, ubah dua konstanta itu di `app/iga.py` sesuai tabel
prognosis: pembagi 16 pada 2028, 18 pada 2029. Rumus membaca konstanta itu; kolom
`pembagi_minimal` dan `min_urusan_yandas` pada periode (diisi `periode-buat --pembagi
--min-urusan`) hanya mencatat nilai yang berlaku saat periode dibuat.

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
dan jalankan `uv run alembic upgrade head` setiap kali menarik kode baru.

Berkas bukti dukung disimpan di `backend/media/` (atau `MEDIA_ROOT`) bila R2 tidak dipakai. Folder
ini wajib masuk jadwal backup — isinya SK, laporan, dan foto kegiatan yang tidak ada salinannya di
tempat lain. Backup basis data saja tidak cukup. Di luar mode `DEBUG` folder ini tidak dilayani
aplikasi; berkas lokal tidak bisa diunduh lewat `/media` di produksi, jadi pakai R2 bila
bukti dukung harus bisa dibuka dari frontend.

Simpan juga `LogAktivitas` (jejak audit) minimal satu siklus penilaian penuh.

---

## Deploy tanpa server sendiri (Vercel + PostgreSQL terkelola + R2)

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

---

## Perbedaan dengan versi Django

- Semua rute tetap di bawah `/api` dengan kontrak yang sama untuk frontend; galat berbentuk
  `{"detail": ...}`. Dokumentasi interaktif pindah dari `/api/docs` Django Ninja ke `/api/docs`
  FastAPI (OpenAPI di `/api/openapi.json`).
- Django Admin dan `manage.py` diganti perintah CLI (`python -m app.cli`) dan menu Kelola Akun.
- Skema dikelola Alembic (`backend/alembic/`), bukan migrasi Django; SQLite tidak lagi didukung.
- Kata sandi lokal di-hash Argon2 (pwdlib), bukan PBKDF2; hash lama tetap berlaku (lihat di atas).
- Token akses JWT HS256 12 jam, sama seperti sebelumnya; kunci penandatangannya `SECRET_KEY`.
- Deploy ke PythonAnywhere (WSGI + SQLite) tidak lagi berlaku: aplikasi ini ASGI dan butuh PostgreSQL.
