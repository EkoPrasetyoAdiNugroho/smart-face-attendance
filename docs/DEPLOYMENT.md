# Setup dan deployment

## Membangun dari nol (ringkas)

Urutan untuk yang baru clone/fork repo ini:

1. **Clone** repo dan jalankan lokal dengan `RECOGNITION_MODE=local` dan `SHEETS_MODE=local_only` dulu (bagian [Lokal](#lokal)) untuk memastikan kamera dan pendaftaran wajah berjalan.
2. **Apilogy**: dapatkan API key (bagian [Apilogy](#apilogy)), isi `APILOGY_API_KEY`, lalu ganti ke `RECOGNITION_MODE=hybrid_apilogy`.
3. **Google Sheet + Apps Script**: siapkan Sheet (bagian [Google Sheet](#google-sheet)) dan Web App (bagian [Google Apps Script](#google-apps-script)), isi `SHEETS_WEBHOOK_URL` dan `SHEETS_WEBHOOK_TOKEN`, lalu `SHEETS_MODE=webhook`.
4. **Vercel**: deploy ke project Vercel milikmu sendiri (bagian [Vercel](#vercel)).

Setiap deployment memakai key, Sheet, Apps Script, token dan password admin miliknya sendiri; tidak ada yang dibagi antar-deployment.

## Prasyarat

- Python 3.12+.
- Kamera browser dan akses ke `localhost` atau origin HTTPS.
- Untuk verifikasi hybrid: API key Apilogy yang valid.
- Untuk persistensi absensi terpusat: Google Sheet serta Apps Script atau Google Service Account.

## Lokal

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` dengan secret lokal. Atur `ADMIN_PASSWORD` (minimal 10 karakter), `APILOGY_API_KEY`, `SHEETS_MODE`, dan konfigurasi integrasi yang diperlukan. Jangan commit `.env`, `data/`, atau credential file.

```powershell
python main.py
```

Buka `http://127.0.0.1:8000`; kiosk ada di `/`, admin di `/admin`. Mode pengujian tanpa integrasi eksternal: `RECOGNITION_MODE=local`, `SHEETS_MODE=local_only`, dan `ENABLE_YOLO=false`.

## Apilogy

Verifikasi resmi (liveness + face similarity) memakai Apilogy BigVision FR API.

1. Daftar/masuk di [apilogy.id](https://apilogy.id).
2. Buka **My Account > Applications**. Pakai aplikasi bawaan atau buat aplikasi baru.
3. Lewat **Explore APIs**, cari **BigVision FR API** lalu subscribe ke aplikasi tersebut. Pastikan API itu muncul di tab **Subscriptions** aplikasi; tanpa langganan, key yang benar pun ditolak `401 Unauthorized`.
4. Di aplikasi yang sama, buka **Authentication Key > Key-Auth > Generate Key**. Aplikasi ini mengirim key lewat header `x-api-key`, jadi key dari Basic Auth, JWT atau Bearer Auth tidak akan berfungsi.
5. Salin key segera (Apilogy tidak menampilkannya lagi) dan isi ke `APILOGY_API_KEY` di `.env` atau Environment Variables Vercel. Jangan isi key ke `.env.example`, karena file itu ikut di-commit.

Cek cepat: request ke `.../analytics/fr/face-liveness/v3` dengan key yang benar menjawab `200`, atau `400 image face not detected` bila fotonya tidak berisi wajah yang jelas. `401` berarti key salah, berasal dari tab selain Key-Auth, atau aplikasinya belum berlangganan BigVision FR.

## Google Sheet

1. Buat Google Sheet baru.
2. Buat satu tab rekap. Namai sama dengan divisi karyawan (mis. `IT Support`) atau dengan nilai `SUMMARY_TAB_NAME`.
3. Di tab itu tulis `Daftar Hadir` di sel **I4** dan `Tanggal` di sel **I5**. Script mengisi tanggal di bawah `Tanggal` dan menambah kolom nama karyawan di sebelah kanannya secara otomatis.
4. Tab `Log Absensi` dan `Karyawan` dibuat otomatis oleh Apps Script saat pertama dipakai.
5. Batasi berbagi Sheet hanya untuk admin; tab `Karyawan` berisi foto dan embedding wajah.

## Google Apps Script

1. Buka spreadsheet yang dimaksud dan pilih **Extensions > Apps Script**.
2. Ganti kode dengan `scripts/google_apps_script.gs`, lalu simpan.
3. Buka **Project Settings > Script Properties**, tambah `WEBHOOK_TOKEN` berisi teks acak panjang (min. 24 karakter, mis. dari `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Isi nilai yang sama ke `SHEETS_WEBHOOK_TOKEN` di aplikasi. Tanpa token ini, siapa pun yang tahu URL Web App bisa membaca foto/embedding karyawan dan menulis ke Sheet.
4. **Deploy > New deployment > Web app**, Execute as **Me**, Who has access **Anyone**, lalu Deploy. Akses Anyone diperlukan agar server bisa memanggil webhook; token di langkah 3 yang melindunginya.
5. Simpan URL deployment di environment `SHEETS_WEBHOOK_URL`; jangan letakkan di source.
6. Setelah mengubah kode script: **Deploy > Manage deployments > Edit > Version: New version > Deploy** (URL tetap sama). Bila URL atau token pernah terekspos, buat deployment baru, arsipkan yang lama, dan perbarui nilai aplikasi.

## Vercel

Deploy ke project Vercel milikmu sendiri:

1. Fork repo ini, lalu di Vercel pilih **Add New > Project** dan import fork tersebut. Setiap push ke `main` akan otomatis men-deploy ke production; branch lain menjadi preview.
2. Isi Environment Variables production (daftar di bawah), lalu deploy ulang.

Atau lewat CLI dari folder proyek:

```powershell
npx vercel login
npx vercel link
npx --yes vercel deploy --prod --yes
```

Periksa konfigurasi build/runtime Vercel pada project settings dan [.vercelignore](../.vercelignore). Environment Variables production yang wajib ada: `ADMIN_PASSWORD`, `APILOGY_API_KEY`, `SHEETS_MODE`, `SHEETS_WEBHOOK_URL`, `SHEETS_WEBHOOK_TOKEN`, `EMPLOYEE_STORE=sheets`, `DATA_ROOT=/tmp/attendance`, dan `APP_TIMEZONE=Asia/Makassar`. Tambahkan secret lewat stdin agar nilainya tidak tercetak, mis. `Get-Content nilai.txt | npx vercel env add NAMA --environment production --sensitive`, lalu deploy ulang.

Setelah deploy, uji: `/` dan `/admin` tampil, `/api/settings` tanpa login menjawab 401, login admin berhasil, dan respons settings tidak berisi API key/URL webhook/token.

Sebelum dipakai rutin:

- Rotasi kredensial yang sebelumnya terekspos dan gunakan nilai baru saja.
- Deploy versi Apps Script yang mendukung token dan storage karyawan.
- Batasi akses spreadsheet, atur consent/retensi biometrik, dan uji backup/restore.
- Uji deploy preview menggunakan akun/Sheet uji; pastikan data sementara tidak dianggap durable.
- Jalankan audit konfigurasi dan persetujuan pemilik.
- Aktifkan Script Property `WEBHOOK_TOKEN` di Apps Script dengan nilai yang sama seperti `SHEETS_WEBHOOK_TOKEN`; sampai itu diisi, Apps Script masih menerima request tanpa token.
