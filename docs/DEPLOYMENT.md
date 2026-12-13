# Setup dan deployment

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

## Google Apps Script

1. Buka spreadsheet yang dimaksud dan pilih **Extensions > Apps Script**.
2. Ganti kode dengan `scripts/google_apps_script.gs`, simpan, lalu set Script Property `WEBHOOK_TOKEN` ke nilai secret yang sama dengan `SHEETS_WEBHOOK_TOKEN`.
3. Deploy sebagai Web App. Batasi akses sesuai kebutuhan organisasi; script dapat membutuhkan akses publik agar server bisa mengirim webhook, jadi token wajib dan file Sheet tetap harus dibatasi.
4. Simpan URL deployment di environment `SHEETS_WEBHOOK_URL`; jangan letakkan di source.
5. Setelah mengubah script/token, deploy versi baru dan perbarui nilai aplikasi. Uji operasi non-produksi terlebih dahulu.

## Vercel

Production aktif di `https://smart-face-attendance-sage.vercel.app` (project Vercel `smart-face-attendance`). Project Vercel terhubung ke repo GitHub privat, jadi setiap push ke `main` otomatis men-deploy ke production; branch lain menjadi preview. Deploy manual tetap bisa dari folder proyek:

```powershell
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
