# Panduan pengembangan GMN

## Pengujian setiap perubahan

1. Pahami masalah, perilaku yang diharapkan dan risiko terhadap data. Baca [indeks](docs/testing/TEST_SCENARIOS.md) dan halaman komponen terkait sebelum mengubah tes. Cakupan saat ini satu tabel, `trans_gadai`.
2. Periksa tes yang sudah ada. Untuk bug, reproduksi dengan tes regresi yang gagal sebelum perbaikan bila memungkinkan. Untuk perubahan perilaku, pilih kasus normal, batas, kegagalan, integritas data dan pemulihan sesuai risiko. Perubahan dokumentasi saja cukup diverifikasi terhadap kode, tautan dan perintah terkait.
3. Letakkan tes di `tests/<komponen>/test_<modul>.py`. Pertahankan ID lama. Gunakan pola `test_RDR_003_deskripsi` dengan nomor baru yang unik dalam prefiks. Parameter memperluas satu skenario. Bedakan kasus dengan perilaku berbeda. Gunakan kembali fixture dan helper, hindari ketergantungan antarurutan tes.
4. Tandai setiap tes dengan satu dari `unit` atau `integration`. Tambahkan `critical` untuk risiko integritas atau pemulihan, `e2e` untuk transfer lintas database dan `performance` untuk benchmark. Gunakan `pytestmark` bila seluruh file sejenis. Jangan menghapus assertion, melemahkan expected result atau melewati kasus hanya agar lulus.
5. Jalankan tes yang terdampak dan regresi yang relevan. Untuk perubahan lintas komponen atau pemindahan file, bandingkan koleksi sebelum dan sesudah lalu jalankan suite lengkap di lingkungan uji terisolasi. Gunakan database uji khusus dan fixture sementara untuk COMMIT nyata. Jangan memodifikasi database produksi atau mengirim notifikasi ke PIC operasional. Jangan sertakan kredensial dalam laporan.
6. Perbarui halaman komponen dan angka indeks jika cakupan berubah. Untuk skenario kompleks, jelaskan kondisi awal, gangguan dan bukti akhir. Tautkan ID audit yang ditutup dengan ID otomatisnya. Pisahkan cakupan implementasi dari hasil eksekusi. Jangan menyatakan tes yang belum dijalankan sebagai lulus.
7. Laporkan perubahan, perintah, hasil lulus/gagal/error/skip, lokasi laporan Markdown serta risiko yang belum diverifikasi. Bila lingkungan tidak tersedia, jalankan bagian independen dan jelaskan kendalanya.
