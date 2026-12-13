# Referensi API

Base URL adalah origin aplikasi. Format upload berupa `multipart/form-data`; endpoint JSON menerima `application/json`. Dokumentasi OpenAPI sengaja dinonaktifkan di server.

## Akses publik

| Method dan path | Autentikasi | Perilaku |
|---|---|---|
| `GET /` | Tidak | Halaman kiosk |
| `GET /admin` | Tidak untuk memuat HTML | Mengirim UI login; data admin tetap dilindungi API |
| `GET /api/health` | Tidak | `{"ok": true}` |
| `GET /api/admin/session` | Tidak | Mengembalikan boolean `configured` dan `authenticated` |
| `POST /api/admin/login` | Tidak | JSON `{"password":"..."}`; sukses memberi cookie `fp_admin` |
| `POST /api/admin/logout` | Tidak | Menghapus cookie `fp_admin` |
| `POST /api/scan` | Tidak | Multipart `frame` wajib; `async_verify` opsional. Hasil scan publik hanya memuat ID/nama/divisi/status, bukan foto, embedding atau path lokal |
| `GET /api/scan/status/{job_id}` | Tidak | Status job lokal bila proses memakai verifikasi asinkron; ID job harus diperlakukan sebagai data sementara |

## Endpoint admin

Login melalui `/api/admin/login`, lalu browser memakai cookie same-origin secara otomatis. Klien non-browser boleh memakai `Authorization: Bearer <token>`; token dikeluarkan oleh proses login dan berlaku maksimal 8 jam.

| Method dan path | Input | Perilaku |
|---|---|---|
| `GET /api/employees` | — | Daftar karyawan tanpa embedding; respons admin dapat memuat path foto relatif dan `photo_url` |
| `POST /api/employees` | `name`, `employee_id` opsional, `department` opsional, `photo` | Daftar satu wajah dari foto |
| `DELETE /api/employees/{employee_id}` | — | Hapus catatan karyawan dan foto lokal |
| `GET /api/employees/{employee_id}/photo` | — | Mengirim foto referensi |
| `GET /api/settings` | — | Pengaturan non-secret, penanda secret terpasang, serta hostname webhook |
| `POST /api/settings` | Field `SettingsUpdatePayload` | Perbarui konfigurasi. Field secret kosong/tidak disertakan berarti tidak mengubah secret tersimpan |
| `GET /api/logs` | — | Maksimal 50 catatan absensi terbaru |
| `GET /api/sheet-roster` | — | Roster hari ini dari Sheet; respons dapat `ok: false` bila tidak dikonfigurasi/terjangkau |
| `GET /api/apps-script` | — | Kode sumber Apps Script untuk dipasang oleh admin |

Field pengaturan yang dapat diubah mencakup mode pengenalan, threshold, liveness/fallback, cooldown, frame konfirmasi, URL Apilogy, mode Google Sheets, tab, ID/GID, path relatif Service Account, URL webhook, token webhook dan API key Apilogy. Batas nilai dan allowlist diterapkan backend; lihat model `SettingsUpdatePayload` di `src/app.py`.

## Status error umum

| Status | Makna |
|---|---|
| `400` | Input/upload tidak valid atau konfigurasi URL/path ditolak |
| `401` | Belum login admin atau password salah |
| `403` | Origin lintas-host ditolak pada operasi admin |
| `413` | Request terlalu besar |
| `422` | Field JSON/form gagal validasi |
| `429` | Batas percobaan login atau scan tercapai |
| `503` | Admin nonaktif karena `ADMIN_PASSWORD` tidak diatur atau terlalu pendek |

Semua respons API memakai `Cache-Control: no-store`; seluruh respons mendapat header keamanan CSP, `X-Frame-Options`, `X-Content-Type-Options`, Referrer-Policy dan Permissions-Policy.
