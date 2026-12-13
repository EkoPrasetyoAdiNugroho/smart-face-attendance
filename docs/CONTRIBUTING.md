# Kontribusi

## Setup pengembangan

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
```

Gunakan `.env.example` sebagai template; isi kredensial hanya di `.env` lokal atau secret store. Jangan gunakan foto karyawan atau data Sheet produksi dalam fixture maupun test.

## Pemeriksaan sebelum pull request

```powershell
git diff --check
git diff --cached --check
python -m pytest -q -p no:cacheprovider
python -m bandit -q -ll -r src
python -m pip_audit -r requirements.txt
node --check src/static/kiosk.js
node --check src/static/admin.js
```

Tes browser menjalankan FastAPI pada port lokal acak, memakai data sementara dan Chromium headless. Jangan ubah test agar menghubungi API Apilogy/Google nyata.

## Pedoman perubahan

- Ikuti pola Python/FastAPI dan vanilla JS/HTML/CSS yang sudah dipakai.
- Admin API harus tetap terlindungi; data tidak tepercaya harus dirender sebagai teks.
- Secret tidak boleh dikirim balik dari settings endpoint atau dicatat di log.
- Tambahkan tes regresi untuk perilaku/security yang berubah.
- Perbarui dokumen route, konfigurasi, privasi dan batasan bila kontrak berubah.
- Jaga foto fixture domain publik dan jangan menyertakan `data/`, `.env*`, file spreadsheet, file Service Account atau dump crash.
- Tidak ada deployment produksi otomatis dari pull request.
