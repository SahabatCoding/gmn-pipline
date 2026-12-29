# Mengukur kecepatan transfer (PERFORMANCE)

[← Panduan utama](TEST_SCENARIOS.md)

**Belum ada tes otomatis untuk beban besar.** Durasi menjalankan semua tes mencakup waktu membuat database uji. Angka itu tidak menunjukkan berapa lama GMN memindahkan transaksi.

Misalnya, jika 10.000 baris selesai dalam 20 detik, kecepatan rata-rata adalah 500 baris per detik. Ini contoh perhitungan. Saat membandingkan dua ukuran kelompok, gunakan mesin dan data yang sama agar hasilnya bisa dibandingkan.

## Apa yang masih perlu diuji?

**PRF-01 · P2 · Baru diuji sebagian**

Uji 10 ribu, 100 ribu, dan 1 juta baris. Ubah jumlah baris per kelompok. Catat lama proses, jumlah baris per detik, dan penggunaan RAM tertinggi. Tentukan dulu batas yang dianggap cukup cepat.
