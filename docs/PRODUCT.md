# Smart Face Attendance (FacePass): Dokumentasi Produk

Versi dokumen: Desember 2026
Production: https://smart-face-attendance-sage.vercel.app

## 1. Ringkasan

Smart Face Attendance adalah aplikasi web absensi karyawan memakai wajah. Karyawan cukup berdiri di depan kamera (laptop/HP/tablet). Sistem mengenali wajahnya, memastikan wajah itu asli (bukan foto di layar atau kertas), lalu menulis status **Hadir** ke Google Sheets.

Masalah yang diselesaikan:

- Absensi manual (tanda tangan, isi sheet) lambat dan mudah dititipkan.
- Absensi wajah biasa bisa ditipu foto dari HP.
- Rekap kehadiran tersebar; HR ingin satu Google Sheet yang langsung terisi.

Pengguna:

| Peran | Yang dilakukan |
|---|---|
| Karyawan | Menghadap kamera di halaman absensi. Tidak perlu login. |
| Admin / HR | Mendaftarkan karyawan (1 foto), mengatur threshold, membaca rekap di Google Sheet. |

## 2. Fitur

1. **Absensi wajah live**: kamera browser memindai otomatis tiap ~1,5 detik atau lewat tombol scan.
2. **Pendaftaran 1 foto**: upload foto atau ambil dari kamera. Tidak perlu melatih ulang model.
3. **Anti-spoofing**: Apilogy BigVision `face-liveness/v3` menolak foto layar HP atau foto cetak.
4. **Verifikasi resmi 1:1**: Apilogy `face-similarity` membandingkan wajah kamera dengan foto terdaftar. Standarnya, absen hanya tercatat bila skor ≥ 70%.
5. **Hemat kuota API**: filter lokal (YuNet + SFace) menyaring dulu. Apilogy hanya dipanggil untuk wajah yang jelas, sudah stabil 2 frame, dan tidak sedang cooldown.
6. **Auto-update Google Sheets**: sel karyawan pada tanggal hari ini di tabel `Daftar Hadir` diisi `Hadir HH:mm`, mis. `Hadir 08:15`. Jam yang dipakai adalah jam absen pertama dalam zona `APP_TIMEZONE`; scan berikutnya tidak menimpanya. Kolom karyawan baru dan baris tanggal baru dibuat otomatis. Tabel juga dirapikan otomatis: header nama mengikuti gaya header `Tanggal`, tanggal rata tengah dengan format `M/d/yyyy`, `Hadir` berlatar hijau, dan `Belum Hadir` berlatar merah muda.
7. **Log Absensi dengan timestamp lengkap**: setiap absen pertama per hari ditambahkan ke tab `Log Absensi` (Timestamp, Tanggal, Jam, ID, Nama, Divisi, Status, Similarity, Provider, sel Daftar Hadir).
8. **Data karyawan di Google Sheets** (mode `EMPLOYEE_STORE=sheets`): nama, divisi, foto, dan embedding wajah disimpan di tab `Karyawan`.
9. **Riwayat absensi & roster live**: panel riwayat terakhir dan status hari ini yang dibaca langsung dari Sheet.
10. **Pengaturan dari UI**: mode pengenalan, threshold, cooldown, URL webhook, ID Sheet. Halaman ini juga menampilkan kode Apps Script siap salin.

## 3. Alur absensi

```
Kamera browser
  -> Gate 1  YuNet: ada wajah? cukup dekat (MIN_FACE_RATIO) & tidak buram?  (lokal, gratis)
  -> Gate 1b SFace: cari 2 kandidat karyawan terdekat (cosine)   (lokal, gratis)
  -> Gate 2  Cooldown: sudah absen < 60 detik lalu? -> tampilkan "sudah Hadir"
  -> Gate 3  Stabilisasi: kandidat sama 2 frame berturut-turut?
  -> Gate 4  Apilogy: liveness v3 (asli?) + face-similarity (orang yang sama?)
  -> Tulis "Hadir" ke Google Sheet + log
```

Bila Apilogy error atau tidak terjangkau, absen **tidak** dicatat (`ALLOW_LOCAL_FALLBACK=false`). Sistem lebih baik menolak daripada salah mencatat.

## 4. Cara pakai

### Karyawan

1. Buka URL aplikasi, izinkan akses kamera.
2. Hadapkan wajah ke kamera sampai muncul **HADIR** dengan nama Anda.
3. Bila muncul "tahan posisi wajah", diam sebentar (verifikasi frame ke-2).

### Admin: masuk dan mendaftarkan karyawan

1. Buka `/admin` dan masuk menggunakan `ADMIN_PASSWORD` yang diatur pengelola.
2. Buka menu **Daftar karyawan**.
3. Isi **Nama lengkap**, opsional **ID karyawan** (kosong = dibuat otomatis), dan **Divisi / tab Sheet**.
4. Pilih foto JPG/PNG atau ambil dari kamera. Browser mengecilkan foto sebelum mengirim; foto ditolak bila tidak valid, tidak berisi wajah, atau terlalu buram.
5. Klik **Daftarkan karyawan**. Hapus karyawan dari menu daftar; tindakan ini tidak dapat dibatalkan.

Pengaturan sensitif ada di menu **Pengaturan**. Input secret sengaja kosong; isi hanya untuk mengganti nilai. URL webhook dan API key tidak dibaca balik oleh UI.

Divisi menentukan tab Sheet tujuan. Bila nama divisi sama dengan nama tab (`IT Support`, `GA`, `Marcom`, `BCLS`), absen ditulis ke tab tersebut.

### Admin: membaca rekap

Buka Google Sheet. Tabel `Daftar Hadir` berisi kolom `Tanggal` lalu satu kolom per karyawan. Isi selnya `Hadir` atau `Belum Hadir`.

## 5. Arsitektur

| Komponen | Teknologi | File |
|---|---|---|
| Web UI | HTML/CSS/JS tanpa framework | `src/static/` |
| API | FastAPI (Python 3.12+) | `src/app.py` |
| Logika absensi | gate, cooldown, stabilisasi | `src/service.py` |
| Deteksi & embedding wajah | OpenCV YuNet + SFace (ONNX) | `src/vision.py`, `models/` |
| Verifikasi resmi | Apilogy BigVision FR API | `src/apilogy_client.py` |
| Google Sheets | Apps Script Webhook / Service Account | `src/sheets_client.py`, `scripts/google_apps_script.gs` |
| Hosting | Vercel (Python serverless, Fluid compute) | `.vercelignore`, `requirements.txt` |

### API

| Method | Path | Fungsi |
|---|---|---|
| GET | `/` | Halaman aplikasi |
| GET | `/admin` | UI admin; tindakan admin tetap memerlukan autentikasi API |
| GET | `/api/admin/session` | Status konfigurasi dan sesi (tidak membocorkan password) |
| POST | `/api/admin/login` | Login dan cookie sesi |
| POST | `/api/admin/logout` | Menghapus cookie sesi |
| POST | `/api/scan` | Kirim 1 frame kamera (`frame`, opsional `async_verify`) |
| GET | `/api/scan/status/{job_id}` | Status verifikasi async (hanya server lokal) |
| GET / POST | `/api/employees` | **Admin:** daftar / daftarkan karyawan (`name`, `employee_id`, `department`, `photo`) |
| DELETE | `/api/employees/{id}` | **Admin:** hapus karyawan |
| GET | `/api/employees/{id}/photo` | **Admin:** foto referensi |
| GET / POST | `/api/settings` | **Admin:** baca / ubah pengaturan; secret tidak pernah dikirim balik |
| GET | `/api/logs` | **Admin:** 50 absensi terakhir |
| GET | `/api/sheet-roster` | **Admin:** status hari ini dari Google Sheet |
| GET | `/api/apps-script` | **Admin:** kode Apps Script |
| GET | `/api/health` | Status hidup aplikasi |

Semua endpoint admin selain login/session/logout memerlukan cookie sesi atau token Bearer. Rincian status, field, batas akses, dan respons ada di [API.md](API.md).

### Penyimpanan data

| Data | Server lokal | Vercel |
|---|---|---|
| Karyawan + foto + embedding | `data/employees/` (atau tab `Karyawan` bila `EMPLOYEE_STORE=sheets`) | Tab `Karyawan` di Google Sheet. `/tmp` hanya cache. |
| Status kehadiran | Tabel `Daftar Hadir` di Google Sheet (`Hadir HH:mm`) | Sama |
| Riwayat absen + timestamp | Tab `Log Absensi` di Google Sheet | Sama |
| Log CSV | `data/attendance/attendance_log.csv` | `/tmp`, **hilang** saat instance restart |
| Pengaturan | `.env` + `data/settings.json` | Environment Variables Vercel. Perubahan dari UI hanya sementara. |

## 6. Konfigurasi (environment variables)

| Variabel | Default | Keterangan |
|---|---|---|
| `APILOGY_API_KEY` | - | Wajib untuk mode `hybrid_apilogy`. Rahasia. |
| `ADMIN_PASSWORD` | - | Minimal 10 karakter; tanpa nilai yang kuat, semua fungsi admin nonaktif. |
| `APILOGY_BASE_URL` | `https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0` | |
| `RECOGNITION_MODE` | `hybrid_apilogy` | `local` = hanya YuNet/SFace, tanpa anti-spoofing |
| `SIMILARITY_THRESHOLD` | `70` | Skor minimal Apilogy (%) |
| `ENABLE_LIVENESS` | `true` | Cek anti-spoofing |
| `ALLOW_LOCAL_FALLBACK` | `false` | `true` = absen tetap dicatat dari skor lokal bila Apilogy error |
| `FACE_COSINE_THRESHOLD` | `0.45` | Ambang pre-filter lokal |
| `CONFIRM_FRAMES` | `2` | Jumlah frame stabil sebelum memanggil Apilogy |
| `COOLDOWN_SECONDS` | `60` | Jeda sebelum karyawan yang sama dicek ulang |
| `MIN_FACE_SIZE` / `MIN_BLUR_SCORE` | `48` / `18.0` | Syarat minimum ukuran dan ketajaman wajah lokal |
| `MIN_FACE_RATIO` | `0.2` | Tinggi wajah minimal terhadap sisi pendek frame scan. Di bawahnya scan ditolak sebagai "terlalu jauh" sebelum memanggil Apilogy, dan oval di kiosk berubah kuning |
| `ENABLE_YOLO` | `false` | Aktifkan detektor YOLO tambahan; tidak diperlukan untuk jalur YuNet/SFace |
| `YOLO_MODEL_PATH` | `yolov8n.pt` | Lokasi model YOLO bila diaktifkan; model `.pt` tidak disertakan dalam repo |
| `YUNET_MODEL_PATH` | `models/face_detection_yunet_2023mar.onnx` | Path model YuNet |
| `SFACE_MODEL_PATH` | `models/face_recognition_sface_2021dec.onnx` | Path model SFace |
| `SHEETS_MODE` | `auto` | `webhook`, `service_account`, atau `local_only` |
| `SHEETS_WEBHOOK_URL` | - | URL Web App Apps Script. Rahasia: siapa pun yang punya URL ini bisa menulis ke Sheet. |
| `SHEETS_WEBHOOK_TOKEN` | - | Rahasia bersama dengan Script Property `WEBHOOK_TOKEN`; lindungi dan rotasi bersama URL. |
| `GOOGLE_SHEET_ID` / `GOOGLE_SHEET_GID` | - | Sheet yang dibaca untuk roster live |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | `service_account.json` | Path relatif credential Service Account; file credential jangan commit |
| `SUMMARY_TAB_NAME` | `IT Support` | Tab default |
| `LOG_TAB_NAME` | `Log Absensi` | Tab log |
| `EMPLOYEE_STORE` | `local` | `sheets` = data karyawan di tab `Karyawan`. Wajib di Vercel. |
| `DATA_ROOT` | folder project | Folder tulis. Di Vercel: `/tmp/attendance`. |
| `APP_TIMEZONE` | `Asia/Makassar` (WITA) | Zona waktu tanggal dan jam absen. Server Vercel memakai UTC, jadi variabel ini wajib benar. |

## 7. Setup Google Sheets (Apps Script)

1. Buka Google Sheet, lalu **Extensions > Apps Script**. Format tab rekap ("Daftar Hadir" di I4, "Tanggal" di I5) dijelaskan di [DEPLOYMENT.md](DEPLOYMENT.md#google-sheet).
2. Ganti seluruh kode dengan isi `scripts/google_apps_script.gs`, lalu Save.
3. **Project Settings > Script Properties**: tambah `WEBHOOK_TOKEN` berisi teks acak panjang, lalu isi nilai yang sama ke `SHEETS_WEBHOOK_TOKEN`. Tanpa token, siapa pun yang tahu URL bisa membaca foto karyawan dan menulis ke Sheet.
4. Pemasangan pertama: **Deploy > New deployment > Web app**, Execute as **Me**, Who has access **Anyone**, lalu Deploy dan salin URL ke `SHEETS_WEBHOOK_URL`.
5. Update kode: **Deploy > Manage deployments > Edit > Version: New version > Deploy**. URL tetap sama.

Aplikasi mengecek versi script (`GET ?action=ping`) sebelum menyimpan karyawan ke Sheet. Script lama akan ditolak dengan pesan "Apps Script belum diperbarui", bukan menulis data yang salah.

API key Apilogy (Key-Auth, dengan langganan BigVision FR API) dijelaskan langkah demi langkah di [DEPLOYMENT.md](DEPLOYMENT.md#apilogy).

## 8. Menjalankan & deploy

Lokal:

```powershell
pip install -r requirements.txt
python main.py          # http://127.0.0.1:8000
python -m pytest -q
```

Vercel (project milikmu sendiri):

```powershell
npx vercel login
npx vercel link
npx vercel env add EMPLOYEE_STORE production    # isi: sheets (ulangi untuk variabel lain di bagian 6)
npx vercel deploy --prod
```

`.vercelignore` mengecualikan `data/` (berisi API key di `settings.json`), `tests/`, `docs/`, dan `yolov8n.pt`.

## 9. Perilaku di Vercel (serverless)

- Verifikasi Apilogy dan penulisan ke Sheet berjalan **sinkron** dalam satu request. Respons scan lebih lambat (sekitar 1 sampai 3 detik), tetapi tidak ada job yang hilang saat instance dibekukan.
- Tiap instance mengambil ulang daftar karyawan dari Sheet paling lambat setiap 60 detik. Karyawan yang baru didaftarkan di satu perangkat bisa butuh hingga 1 menit untuk dikenali di perangkat lain.
- Cooldown dan stabilisasi 2 frame disimpan di memori instance. Bila request berpindah instance, scan bisa butuh 1 frame tambahan.
- Ukuran bundle sekitar 435 MB, mendekati batas Vercel 500 MB. Jangan tambah dependency besar, seperti `ultralytics`/`torch`.

## 10. Keamanan & privasi

- Admin dilindungi login password dan cookie sesi; scan kiosk tetap publik agar karyawan dapat absen.
- Foto wajah dan embedding adalah data biometrik sensitif. Dapatkan persetujuan, batasi akses Sheet, atur retensi, dan hapus data yang tak lagi diperlukan.
- `/api/settings` tidak mengembalikan API key, URL webhook, atau token webhook; hanya memberi penanda bahwa secret tersimpan. Field secret kosong saat disimpan berarti pertahankan.
- URL Apps Script dan token webhook adalah kredensial. Rotasi keduanya jika pernah terungkap.
- Baca [SECURITY.md](SECURITY.md) untuk kontrol, keterbatasan, serta tindakan yang wajib sebelum produksi. Tes otomatis bukan penetration test atau sertifikasi keamanan.

## 11. Troubleshooting

| Gejala | Penyebab & solusi |
|---|---|
| "Apps Script belum diperbarui" saat daftar karyawan | Deploy versi baru Apps Script (bagian 7 langkah 5). |
| Daftar karyawan kosong di Vercel | Tab `Karyawan` kosong, atau Apps Script versi lama. |
| "API Key Apilogy belum diisi" | Isi `APILOGY_API_KEY` di Vercel, lalu redeploy. |
| Apilogy menjawab `401 Unauthorized` | Key bukan dari tab **Key-Auth**, sudah dicabut, atau aplikasinya belum subscribe **BigVision FR API**. Lihat [DEPLOYMENT.md](DEPLOYMENT.md#apilogy). |
| "image face not detected" dari Apilogy | Wajah terlalu kecil atau terpotong. Mundur sedikit, pastikan cahaya cukup. |
| Selalu "DITOLAK" (spoof) | Pencahayaan terlalu gelap atau backlight. Jangan memakai foto/layar. |
| Sheet tidak terisi | Cek `SHEETS_WEBHOOK_URL`, akses Web App = Anyone, dan nama karyawan di header `Daftar Hadir`. |
| Kamera tidak muncul | Browser butuh HTTPS (Vercel sudah) dan izin kamera. |
| Oval kuning, "Wajah terlalu jauh" | Karyawan berdiri terlalu jauh. Maju sampai wajah mengisi oval (sekitar satu lengan dari kamera). |

## 12. Batasan

- Kiosk dan endpoint scan memang publik; pembatas laju berada di memori tiap instance dan bukan proteksi DDoS.
- Vercel memakai storage `/tmp` sementara. Gunakan tab `Karyawan` dan Google Sheet sebagai penyimpanan persisten, serta verifikasi `EMPLOYEE_STORE=sheets`.
- Cookie admin bersifat stateless, berlaku 8 jam; batas percobaan login dan scan juga lokal per instance.
- Integrasi pihak ketiga, kualitas model, pencahayaan, variasi kamera, dan pengaturan Sheet memengaruhi hasil.
- Satu wajah per frame; bila ada beberapa wajah, detektor memilih wajah dengan skor area × confidence tertinggi.
- Demo production di URL di atas otomatis diperbarui setiap push ke branch `main` repo ini. Fork milikmu men-deploy ke project Vercel milikmu sendiri.
