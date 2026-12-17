# Keamanan dan privasi

Dokumen ini menjelaskan kontrol yang ada dan risiko yang masih harus dikelola. Ini bukan jaminan keamanan, audit independen, penetration test, atau nasihat hukum.

## Kontrol yang diterapkan

- Operasi admin memerlukan password minimal 10 karakter. Login dibatasi 5 percobaan per 5 menit per IP dan menggunakan perbandingan constant-time.
- Sesi adalah token HMAC stateless dengan masa berlaku 8 jam. Cookie bernama `fp_admin` memakai `HttpOnly`, `SameSite=Strict`, path `/`, dan flag `Secure` ketika HTTPS/Vercel terdeteksi. Ganti password untuk mencabut token lama.
- Origin same-host diperiksa pada operasi admin bertulis saat header `Origin` tersedia. Kiosk scan tetap publik dan dibatasi 240 request per menit per IP per proses.
- Body request dibatasi 8 MiB; foto maksimal 6 MiB dan frame scan maksimal 3 MiB. Browser admin mengecilkan foto hingga sisi terpanjang 1280 px dan target 4 MiB sebelum upload.
- Pengaturan menolak URL/provider di luar domain yang diizinkan, path service-account absolut/traversal, ID karyawan tidak aman, label formula spreadsheet, serta nilai di luar batas.
- CSP melarang script/style inline, framing, object embed dan koneksi ke origin selain aplikasi. API memakai `no-store`; foto dan data sensitif mensyaratkan admin.
- Field API key, URL webhook dan token webhook dikosongkan dari respons settings; response hanya membawa indikator terpasang. Secret kosong pada update berarti mempertahankan nilai tersimpan.
- UI admin memakai `textContent`/DOM node untuk data dinamis, bukan `innerHTML`. Data fixture tes berasal dari foto domain publik, bukan foto pegawai.
- Bandit pada backend menemukan tiga temuan tingkat rendah B110 terkait `except Exception: pass` di pemuatan konfigurasi/cache/pembersihan file; CI memblokir temuan medium/high (`bandit -ll`). Penanganan tersebut perlu ditinjau sebelum memperluas fungsi terkait.

## Risiko residual dan kewajiban pemilik

1. **Endpoint scan publik.** Diperlukan agar kiosk bisa digunakan; rate limit berada di memori instance dan tidak menggantikan WAF, kuota provider, atau mitigasi DDoS.
2. **Biometrik.** Foto dan embedding merupakan data sensitif. Dapatkan persetujuan yang sesuai, batasi akses Sheet, minimalkan masa simpan, pantau ekspor, dan hapus data yang tidak lagi diperlukan.
3. **Rahasia integrasi.** Jangan masukkan secret ke repository, issue, screenshot, atau log. Batasi pembaca environment dan service-account. URL Apps Script + shared token harus dirahasiakan dan dirotasi jika terpapar.
4. **Serverless.** Rate limiting, cooldown, cache dan job in-memory terpisah per instance. Persistensi file `/tmp` tidak dijamin setelah restart.
5. **Kualitas identifikasi.** Kamera, pencahayaan, variasi wajah dan false match/false reject tetap membutuhkan proses verifikasi manusia serta ambang yang sesuai. Liveness bukan jaminan anti-spoof sempurna.
6. **Keterbatasan sesi.** Cookie admin stateless tidak menyediakan revocation satu sesi, MFA, audit log perubahan, atau lockout global. Gunakan password acak unik, HTTPS dan kontrol akses infrastruktur.
7. **Kepatuhan.** Pemilik harus menilai dasar pemrosesan, pemberitahuan, persetujuan, retensi dan hak subjek data sesuai peraturan yang berlaku.

### Riwayat insiden dan tindakan untuk deployment baru

Pada deployment demo, kredensial Apilogy dan URL Apps Script pernah muncul di output terminal selama pengerjaan, dan versi sebelum 13 Desember 2026 membuka `/api/settings` serta `/api/employees` tanpa login. Penanganan yang sudah dilakukan: endpoint admin ditutup dengan `ADMIN_PASSWORD` acak (13 Desember 2026), API key Apilogy dirotasi, serta `SHEETS_WEBHOOK_TOKEN` diganti dan Apps Script diperbarui ke versi yang menolak request tanpa token (17 Desember 2026).

Untuk deployment baru: gunakan kredensial milik sendiri, isi Script Property `WEBHOOK_TOKEN` dengan nilai yang sama seperti `SHEETS_WEBHOOK_TOKEN`, lalu pastikan `GET <URL Web App>?action=ping` tanpa token menjawab `unauthorized`.

## Penanganan insiden

- Cabut/ganti kredensial yang terpapar dan cek log akses provider/Sheet.
- Hapus file data lokal dari backup/mesin sesuai kebijakan retensi; jangan memasukkannya ke issue atau Git.
- Jika akses admin dicurigai, ganti `ADMIN_PASSWORD`, cek berbagi Google Sheet/Service Account, dan dokumentasikan waktu serta ruang lingkup insiden.
- Laporkan temuan dengan versi commit, langkah reproduksi non-destruktif, dampak, dan bukti yang telah disamarkan.
