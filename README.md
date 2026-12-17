# Smart Face Attendance

[![Tests and security checks](https://github.com/EkoPrasetyoAdiNugroho/smart-face-attendance/actions/workflows/tests.yml/badge.svg)](https://github.com/EkoPrasetyoAdiNugroho/smart-face-attendance/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

Kiosk absensi berbasis pengenalan wajah untuk kantor dan komunitas. Karyawan cukup menghadap kamera; sistem mengenali wajahnya, memastikan wajah itu asli (bukan foto di layar atau kertas), lalu mencatat kehadiran langsung ke Google Sheets.

Dibangun untuk AI Connect Makassar dengan FastAPI, OpenCV (YuNet + SFace) dan Apilogy BigVision FR API dari Telkom.

**Demo:** https://smart-face-attendance-sage.vercel.app

![Kiosk absensi mengenali wajah dan mencatat kehadiran](docs/images/kiosk.png)

## Fitur

- **Absensi tanpa sentuh.** Kamera browser memindai wajah otomatis atau lewat satu tombol; karyawan tidak perlu login.
- **Anti-spoofing.** Apilogy `face-liveness/v3` menolak foto dari layar HP atau foto cetak.
- **Verifikasi 1:1.** Apilogy `face-similarity` mencocokkan wajah di kamera dengan foto terdaftar; absen tercatat hanya bila skor mencapai ambang (default 70%).
- **Hemat kuota API.** Filter lokal YuNet + SFace menyaring lebih dulu, sehingga Apilogy hanya dipanggil untuk wajah yang jelas, stabil 2 frame dan tidak sedang cooldown.
- **Pendaftaran satu foto.** Admin cukup mengunggah atau memotret satu foto per karyawan, tanpa melatih ulang model.
- **Rekap otomatis di Google Sheets.** Tabel `Daftar Hadir` terisi `Hadir HH:mm`, kolom karyawan dan baris tanggal baru dibuat otomatis, dan setiap absen dicatat ke tab `Log Absensi`.
- **Panel admin.** Ringkasan kehadiran, kelola karyawan, dan pengaturan threshold, cooldown serta integrasi, dilindungi password.

| Ringkasan admin | Daftar karyawan |
|---|---|
| ![Ringkasan absensi di panel admin](docs/images/admin-ringkasan.png) | ![Daftar karyawan di panel admin](docs/images/admin-karyawan.png) |

<sub>Wajah pada screenshot adalah foto NASA domain publik (Neil Armstrong dan Sally Ride) yang juga dipakai sebagai fixture tes.</sub>

## Cara kerja

```
Kamera browser
  -> YuNet    : ada wajah, cukup dekat dan tidak buram?          (lokal)
  -> SFace    : cari kandidat karyawan terdekat                  (lokal)
  -> Cooldown : sudah absen kurang dari 60 detik lalu?
  -> Stabil   : kandidat yang sama pada 2 frame berturut-turut?
  -> Apilogy  : liveness v3 (wajah asli?) + face-similarity (orang yang sama?)
  -> Catat "Hadir" ke Google Sheets + log
```

Jika Apilogy gagal atau tidak terjangkau, absen **tidak** dicatat (`ALLOW_LOCAL_FALLBACK=false`). Sistem memilih menolak daripada salah mencatat.

## Teknologi

| Bagian | Teknologi |
|---|---|
| Backend | Python 3.12+, FastAPI, Uvicorn |
| Deteksi & embedding wajah | OpenCV YuNet + SFace (ONNX, berjalan di CPU) |
| Liveness & verifikasi | [Apilogy](https://apilogy.id) BigVision FR API |
| Frontend | HTML, CSS dan JavaScript tanpa framework |
| Penyimpanan | Google Sheets via Apps Script (atau Service Account), file lokal untuk mode offline |
| Hosting | Vercel (Python serverless) |

## Mulai cepat

Prasyarat: Python 3.12 atau lebih baru, dan browser dengan kamera.

```powershell
git clone https://github.com/EkoPrasetyoAdiNugroho/smart-face-attendance.git
cd smart-face-attendance
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Untuk percobaan pertama tanpa layanan eksternal, isi `.env` dengan:

```ini
ADMIN_PASSWORD=ganti-dengan-password-acak-minimal-10-karakter
RECOGNITION_MODE=local
SHEETS_MODE=local_only
```

Jalankan server:

```powershell
python main.py
```

Buka `http://127.0.0.1:8000` untuk kiosk dan `http://127.0.0.1:8000/admin` untuk panel admin. Daftarkan satu karyawan di admin, lalu coba absen di kiosk.

Di macOS/Linux, aktifkan virtualenv dengan `source .venv/bin/activate` dan salin file dengan `cp .env.example .env`.

## Integrasi produksi

Untuk absensi resmi dengan anti-spoofing dan rekap di Google Sheets, siapkan:

1. **API key Apilogy** dari tab **Key-Auth**, pada aplikasi yang sudah subscribe **BigVision FR API**.
2. **Google Sheet + Apps Script** dari `scripts/google_apps_script.gs`, dengan `WEBHOOK_TOKEN` sebagai pengaman.
3. **Deploy ke Vercel** di project milik sendiri.

Langkah lengkapnya ada di [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Variabel lingkungan yang paling penting:

| Variabel | Fungsi |
|---|---|
| `ADMIN_PASSWORD` | Password panel admin (minimal 10 karakter) |
| `RECOGNITION_MODE` | `hybrid_apilogy` (dengan Apilogy) atau `local` (offline) |
| `APILOGY_API_KEY` | Key-Auth Apilogy |
| `SHEETS_MODE` | `webhook`, `service_account`, `local_only` atau `auto` |
| `SHEETS_WEBHOOK_URL` / `SHEETS_WEBHOOK_TOKEN` | URL Web App Apps Script dan token pengamannya |
| `EMPLOYEE_STORE` | `local` atau `sheets` (wajib `sheets` di Vercel) |
| `APP_TIMEZONE` | Zona waktu absen, default `Asia/Makassar` |

Daftar lengkap ada di [docs/PRODUCT.md](docs/PRODUCT.md#6-konfigurasi-environment-variables) dan [.env.example](.env.example).

## Dokumentasi

| Dokumen | Isi |
|---|---|
| [Dokumentasi produk](docs/PRODUCT.md) | Fitur, alur absensi, konfigurasi, troubleshooting |
| [Setup dan deployment](docs/DEPLOYMENT.md) | Membangun dari nol: Apilogy, Google Sheet, Apps Script, Vercel |
| [Panduan pengguna](docs/USER-GUIDE.md) | Cara absen dan cara mengelola admin |
| [Arsitektur](docs/ARCHITECTURE.md) | Komponen dan alur data |
| [Referensi API](docs/API.md) | Endpoint publik dan admin |
| [Keamanan dan privasi](docs/SECURITY.md) | Kontrol keamanan dan risiko yang perlu dikelola |
| [Kontribusi](docs/CONTRIBUTING.md) | Setup pengembangan dan pemeriksaan sebelum pull request |
| [Design system](DESIGN.md) | Warna, tipografi dan komponen UI |

## Pengujian

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest -q -p no:cacheprovider
```

Tes mencakup unit, API dan alur browser end-to-end dengan kamera palsu. CI menjalankan tes yang sama dan pemeriksaan keamanan Bandit pada setiap push.

## Keamanan dan privasi

Foto dan embedding wajah adalah data biometrik. Sebelum dipakai sungguhan, dapatkan persetujuan karyawan, batasi akses Google Sheet, dan jangan pernah meng-commit `.env`, folder `data/`, foto karyawan, atau kredensial. Lihat [docs/SECURITY.md](docs/SECURITY.md) untuk detailnya.

## Lisensi

Kode proyek ini berlisensi [MIT](LICENSE).

- Model YuNet (MIT) dan SFace (Apache 2.0) berasal dari [OpenCV Zoo](https://github.com/opencv/opencv_zoo); lihat [models/README.md](models/README.md).
- Logo AI Connect di `src/static/assets/` adalah milik pemegang mereknya dan tidak termasuk dalam lisensi MIT. Ganti dengan logo sendiri bila memakai proyek ini untuk organisasi lain.
- Foto uji di `tests/fixtures/faces/` adalah karya NASA domain publik.
