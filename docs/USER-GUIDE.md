# Panduan pengguna

## Karyawan — absensi

1. Buka halaman kiosk `/` pada perangkat yang disetujui.
2. Izinkan kamera. Mendekat sampai wajah mengisi oval di layar (kira-kira satu lengan dari kamera), menghadap kamera, dengan cahaya merata. Bila oval berubah kuning dan muncul "Terlalu jauh", maju sedikit lalu periksa lagi.
3. Pilih **Periksa sekarang** atau aktifkan **Periksa otomatis**.
4. Tunggu status hasil. Bila gagal, ikuti pesan di layar; jangan mencoba mendaftarkan wajah sendiri.
5. Hubungi pengelola bila wajah belum dikenali atau akses kamera ditolak.

## Admin — masuk

1. Buka `/admin` dan masukkan password yang disediakan pengelola.
2. Klik **Keluar** setelah selesai dan jangan tinggalkan perangkat admin dalam keadaan terbuka.
3. Bila login belum aktif, administrator deployment harus mengatur `ADMIN_PASSWORD` minimal 10 karakter.

## Admin — kelola karyawan

- Di **Karyawan**, periksa daftar dan gunakan **Hapus** hanya setelah mengonfirmasi ID yang benar.
- Di **Daftar karyawan**, isi nama, ID (opsional), divisi, lalu pilih foto jelas atau ambil dari kamera. Foto referensi merupakan data biometrik; pastikan persetujuan dan kewenangan sudah ada.
- Browser mengecilkan foto sebelum dikirim. Pesan kesalahan berarti pendaftaran belum tersimpan; periksa kembali data/foto.
- Konfirmasi sukses tampil di notifikasi admin setelah daftar diperbarui.

## Admin — pengaturan

- Ubah hanya nilai yang dipahami dan sesuai kebijakan organisasi.
- Field API key, URL webhook dan token webhook tidak menampilkan nilai tersimpan. Kosong berarti tidak berubah; masukkan nilai baru hanya untuk mengganti credential.
- Jangan menyalin kode Apps Script atau URL webhook ke kanal publik.
- Perubahan UI pada beberapa konfigurasi dapat hanya tersimpan lokal; di Vercel nilai environment menjadi sumber utama dan perubahan environment membutuhkan redeploy.

## Troubleshooting

| Masalah | Tindakan |
|---|---|
| Izin kamera ditolak | Izinkan kamera pada pengaturan browser/site, lalu muat ulang |
| Browser tidak memiliki kamera | Gunakan perangkat/browser modern melalui HTTPS atau localhost |
| Admin nonaktif | Minta operator set `ADMIN_PASSWORD` yang kuat |
| Foto ditolak | Pilih JPG/PNG tajam, satu wajah, tidak terpotong dan tidak terlalu buram |
| Roster Google Sheet tidak muncul | Minta admin cek akses Sheet, ID/GID, Apps Script dan status integrasi |
| API tidak tersedia | Hubungi pengelola; jangan menaruh secret di pesan dukungan |

Jika hasil absensi salah, minta HR memverifikasi langsung. Sistem tidak menggantikan proses koreksi resmi.
