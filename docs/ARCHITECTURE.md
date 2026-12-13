# Arsitektur FacePass

## Komponen

```text
Browser kiosk (/)
  -> POST /api/scan
  -> AttendanceService
     -> VisionEngine (YuNet detection + SFace embedding)
     -> Apilogy BigVision (mode hybrid, opsional sesuai konfigurasi)
     -> GoogleSheetsClient (Apps Script webhook / Service Account)
     -> data lokal sebagai cache/log

Browser admin (/admin)
  -> login cookie fp_admin
  -> endpoint admin yang dilindungi require_admin
```

| Lapisan | Tanggung jawab |
|---|---|
| `src/static/index.html`, `kiosk.js`, `style.css` | Kiosk kamera publik, feedback status dan pemindaian |
| `src/static/admin.html`, `admin.js` | Login, daftar/hapus karyawan, pendaftaran foto, ringkasan, pengaturan |
| `src/app.py` | Route FastAPI, validasi request, autentikasi admin, header dan batas body |
| `src/security.py` | Token HMAC, rate limiter, validasi label/path/URL dan middleware body |
| `src/service.py` | Alur absensi, data karyawan, deduplikasi/cooldown dan orkestrasi provider |
| `src/vision.py` | Decode gambar, YuNet, SFace, kualitas wajah dan embedding |
| `src/apilogy_client.py` | Integrasi verifikasi wajah dan liveness Apilogy |
| `src/sheets_client.py` | Mode webhook/service-account, roster, log dan penulisan Sheet |
| `scripts/google_apps_script.gs` | Endpoint Apps Script untuk operasi webhook dan penyimpanan karyawan |

## Alur kiosk

1. Browser meminta izin kamera; frame hanya dikirim saat scan dipicu manual atau otomatis.
2. `POST /api/scan` menerima multipart `frame`, memeriksa batas byte, dan meneruskan gambar ke `AttendanceService.scan_frame`.
3. YuNet mendeteksi wajah dan SFace membandingkan embedding dengan data karyawan. Cooldown dan jumlah frame konfirmasi mengurangi panggilan verifikasi berulang.
4. Dalam mode hybrid, Apilogy menjalankan pemeriksaan liveness dan similarity. Jika API gagal, fallback lokal hanya dapat mencatat bila `ALLOW_LOCAL_FALLBACK=true`.
5. Hasil dikirim ke browser dan, bila tersedia, dicatat ke CSV lokal dan Google Sheets.

## Alur admin

1. `/api/admin/session` memberi tahu browser apakah password disetel dan apakah cookie saat ini valid.
2. `/api/admin/login` membandingkan password secara constant-time lalu mengeluarkan cookie bertanda tangan HMAC. Tidak ada sesi server yang disimpan.
3. `require_admin` melindungi pengaturan, karyawan, foto, log, roster, dan Apps Script. Form tulis memerlukan origin same-host bila header `Origin` tersedia.
4. Logout menghapus cookie. Token stateless berlaku sampai 8 jam; mengganti password mencabut token yang diterbitkan oleh password lama.
5. UI membangun baris dan kartu dari node DOM serta `textContent`; input secret tidak diisi kembali dari API.

## Penyimpanan dan deployment

- Lokal: karyawan/foto di `data/employees/`, konfigurasi UI di `data/settings.json`, log CSV di `data/attendance/`.
- Dengan `EMPLOYEE_STORE=sheets`: tab `Karyawan` menjadi sumber persisten dan file lokal berfungsi sebagai cache.
- Vercel: gunakan `DATA_ROOT=/tmp/attendance` untuk file sementara. `/tmp` tidak persisten setelah instance berhenti; tab Sheet harus menjadi sumber persistensi.
- Rate limit, cooldown, cache dan job verifikasi berada di memori proses/instance; jangan menganggapnya global di serverless.

Lihat [API.md](API.md), [DEPLOYMENT.md](DEPLOYMENT.md), dan [SECURITY.md](SECURITY.md) untuk detail operasional.
