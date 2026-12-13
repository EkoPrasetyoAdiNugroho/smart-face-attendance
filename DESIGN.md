# Sistem desain

## Arah desain

Kiosk dan ruang kerja HR adalah alat operasional yang tepercaya untuk AI Connect Makassar, bukan dashboard AI generik. Pertahankan antarmuka terang, hierarki navy, aksi merah yang terukur, dan oval panduan wajah pada kamera. Gunakan kontrol native yang jelas dan jaga fokus pada tugas kehadiran.

## Fondasi

| Token | Nilai | Penggunaan |
|---|---|---|
| `--navy` | `#102b4e` | Judul, navigasi, teks utama |
| `--navy-deep` | `#0a1f39` | Permukaan kamera |
| `--red` | `#d9233f` | Aksi utama |
| `--red-dark` | `#b51c34` | Penekanan hover/error |
| `--ink` | `#1b2b3d` | Teks isi |
| `--muted` | `#586779` | Teks pendukung |
| `--soft` | `#586779` | Label sekunder |
| `--line` | `#dce3ea` | Pemisah dan garis batas |
| `--surface` | `#ffffff` | Kartu dan permukaan formulir |
| `--ground` | `#f3f6f9` | Latar halaman |
| `--success` / `--success-bg` | `#176f4c` / `#e8f4ee` | Kehadiran terkonfirmasi |
| `--warning` / `--warning-bg` | `#8b5a15` / `#fff3df` | Menunggu atau perlu perhatian |
| `--danger-bg` | `#fbecef` | Kondisi error |

Gunakan font sistem `"Segoe UI", "Helvetica Neue", Arial, sans-serif`; jangan memuat font dari jaringan. Radius panel utama 12 px, sedangkan kontrol dan permukaan ringkas memakai radius 6–8 px. Tinggi tombol minimal 42 px dan teks pendukung minimal 12 px.

## Komposisi permukaan

- **Kiosk (`/`)**: header identitas putih; area kamera lebar dengan aksi mulai dan status; panel hasil di dekatnya dengan panduan pemulihan. Di bawah 820 px, susun kamera dan hasil secara vertikal. Pada ponsel, kontrol kamera tetap mudah disentuh dan hasil mudah dibaca.
- **Admin (`/admin`)**: header identitas dan latar terang yang sama; halaman masuk berupa kartu fokus. Setelah autentikasi, tampilkan tanggal/konteks, tombol keluar, navigasi horizontal empat bagian, lalu tampilan ringkasan, karyawan, pendaftaran, dan pengaturan. Lebar ruang kerja maksimal 1120 px. Pada lebar 620 px atau kurang, metrik ditumpuk dan baris karyawan berubah menjadi kartu ringkas.
- **Tabel dan formulir**: gunakan kolom yang sejajar, garis pemisah yang tenang, label eksplisit, serta kondisi kosong/sukses/error yang jelas. Penghapusan berbahaya harus meminta konfirmasi dan memiliki nama aksesibel.

## Interaksi dan aksesibilitas

- Kondisi kamera diam/aktif/error, pemuatan/verifikasi, sukses, dan gagal sinkronisasi harus memakai teks langsung serta penanda selain warna.
- Fokus keyboard terlihat dengan outline bersama setebal 3 px. Tombol, tautan, tipe input, dan label native harus dapat digunakan tanpa pointer.
- Perubahan status dan hasil memakai live region sopan. Nama, ID, log, dan error yang tidak tepercaya dirender sebagai teks.
- Hormati `prefers-reduced-motion`; transisi singkat dan terbatas pada warna/garis batas.
- Oval panduan wajah hanya tampil saat kamera aktif (tinggi 72% frame, rasio 3:4, area luar diredupkan). Ukurannya menandai jarak ideal: wajah mengisi oval, kira-kira satu lengan dari kamera. Warna garis hanya untuk status dan selalu disertai teks petunjuk: putih = siap, kuning = terlalu jauh, hijau = tercatat. Oval statis, bukan animasi pemindaian atau progress bar.

## Hindari

Dashboard neon gelap generik, gradien, efek glow, animasi pemindaian teatrikal, progress bar dekoratif, inline event handler, dan dependensi font jaringan. Atribusikan logo AI Connect; logo bukan milik proyek. Lihat [asal dan lisensi model/aset](models/README.md).

## Sumber acuan

Token dan aturan responsif ada di `src/static/style.css`; struktur kiosk ada di `src/static/index.html`, sedangkan struktur admin terlindungi ada di `src/static/admin.html`. Perbarui dokumen ini saat sistem visual atau perilaku responsif berubah.
