# Smart Face Attendance

Kiosk absensi wajah untuk AI Connect Makassar, dibangun dengan FastAPI, HTML/CSS/JavaScript, YuNet + SFace ONNX, dan integrasi opsional Apilogy BigVision serta Google Sheets.

Halaman `/` adalah kiosk publik untuk scan; `/admin` adalah ruang pengelolaan yang memerlukan password admin. Production: https://smart-face-attendance-sage.vercel.app. Keamanan produksi juga bergantung pada konfigurasi secret, akses kamera, serta izin Google Sheet—lihat [dokumen keamanan](docs/SECURITY.md) dan [deployment](docs/DEPLOYMENT.md).

## Menjalankan lokal

Gunakan Python 3.12 atau lebih baru:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:ADMIN_PASSWORD = "ganti-dengan-password-acak-minimal-10-karakter"
python main.py
```

Buka `http://127.0.0.1:8000`. Admin dinonaktifkan bila `ADMIN_PASSWORD` tidak diatur atau panjangnya kurang dari 10 karakter. Salin `.env.example` ke `.env` untuk mengisi integrasi; jangan commit `.env`.

## Dokumentasi

- [Dokumentasi produk](docs/PRODUCT.md)
- [Design system](DESIGN.md)
- [Arsitektur](docs/ARCHITECTURE.md)
- [Referensi API](docs/API.md)
- [Keamanan dan privasi](docs/SECURITY.md)
- [Setup dan deployment](docs/DEPLOYMENT.md)
- [Panduan pengguna](docs/USER-GUIDE.md)
- [Kontribusi dan pengujian](docs/CONTRIBUTING.md)
- [Asal dan lisensi model](models/README.md)

## Tes

Pasang kebutuhan pengembangan dan Chromium Playwright:

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest -q -p no:cacheprovider
```

Tes memakai foto domain publik sebagai fixture; jangan tambahkan foto karyawan asli, file `.env`, data lokal, spreadsheet privat, atau kredensial ke Git.

## Lisensi

Kode proyek ini berlisensi [MIT](LICENSE). Model YuNet dan SFace di folder `models/` memakai lisensinya masing-masing (`models/YUNET-LICENSE`, `models/SFACE-LICENSE`).
