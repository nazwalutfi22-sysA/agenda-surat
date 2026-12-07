-- phpMyAdmin SQL Dump
-- version 5.2.3
-- https://www.phpmyadmin.net/
--
-- Host: localhost:3306
-- Waktu pembuatan: 02 Des 2026 pada 02.40
-- Versi server: 8.0.30
-- Versi PHP: 8.1.10

SET SQL_MODE = "NO_AUTO_VALUE_ON_ZERO";
START TRANSACTION;
SET time_zone = "+00:00";


/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;

--
-- Basis data: `db_surat`
--

-- --------------------------------------------------------

--
-- Struktur dari tabel `disposisi`
--

CREATE TABLE `disposisi` (
  `id_disposisi` bigint UNSIGNED NOT NULL,
  `id_surat` bigint UNSIGNED NOT NULL,
  `dari_user` bigint UNSIGNED NOT NULL,
  `kepada_user` bigint UNSIGNED NOT NULL,
  `tanggal_disposisi` date NOT NULL,
  `instruksi` text NOT NULL,
  `batas_waktu` date DEFAULT NULL,
  `status_disposisi` enum('belum_diproses','diproses','selesai') NOT NULL DEFAULT 'belum_diproses',
  `catatan` text,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

--
-- Dumping data untuk tabel `disposisi`
--

INSERT INTO `disposisi` (`id_disposisi`, `id_surat`, `dari_user`, `kepada_user`, `tanggal_disposisi`, `instruksi`, `batas_waktu`, `status_disposisi`, `catatan`, `created_at`) VALUES
(1, 1, 1, 2, '2026-12-02', 'ini surat dari pengadilan', '2026-12-02', 'selesai', NULL, '2026-12-02 02:17:39');

-- --------------------------------------------------------

--
-- Struktur dari tabel `klasifikasi_surat`
--

CREATE TABLE `klasifikasi_surat` (
  `id_klasifikasi` bigint UNSIGNED NOT NULL,
  `kode_klasifikasi` varchar(30) NOT NULL,
  `nama_klasifikasi` varchar(120) NOT NULL,
  `keterangan` text
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

--
-- Dumping data untuk tabel `klasifikasi_surat`
--

INSERT INTO `klasifikasi_surat` (`id_klasifikasi`, `kode_klasifikasi`, `nama_klasifikasi`, `keterangan`) VALUES
(1, 'UMUM', 'Umum', 'Surat umum'),
(2, 'UND', 'Undangan', 'Surat undangan'),
(3, 'PEM', 'Pemberitahuan', 'Surat pemberitahuan');

-- --------------------------------------------------------

--
-- Struktur dari tabel `pengirim`
--

CREATE TABLE `pengirim` (
  `id_pengirim` bigint UNSIGNED NOT NULL,
  `nama_pengirim` varchar(150) NOT NULL,
  `alamat` text,
  `email` varchar(120) DEFAULT NULL,
  `no_telepon` varchar(30) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

--
-- Dumping data untuk tabel `pengirim`
--

INSERT INTO `pengirim` (`id_pengirim`, `nama_pengirim`, `alamat`, `email`, `no_telepon`, `created_at`) VALUES
(1, 'dupa', 'kantor pengadilan', NULL, NULL, '2026-12-02 02:14:22');

-- --------------------------------------------------------

--
-- Struktur dari tabel `surat_masuk`
--

CREATE TABLE `surat_masuk` (
  `id_surat` bigint UNSIGNED NOT NULL,
  `nomor_agenda` varchar(30) NOT NULL,
  `tanggal_terima` date NOT NULL,
  `tanggal_surat` date DEFAULT NULL,
  `nomor_surat` varchar(100) NOT NULL,
  `id_pengirim` bigint UNSIGNED NOT NULL,
  `id_klasifikasi` bigint UNSIGNED DEFAULT NULL,
  `perihal` text NOT NULL,
  `sifat_surat` enum('biasa','penting','segera','rahasia') NOT NULL DEFAULT 'biasa',
  `jumlah_lampiran` smallint UNSIGNED NOT NULL DEFAULT '0',
  `file_surat` varchar(255) DEFAULT NULL,
  `status_surat` enum('diterima','didisposisikan','selesai') NOT NULL DEFAULT 'diterima',
  `keterangan` text,
  `id_pencatat` bigint UNSIGNED DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

--
-- Dumping data untuk tabel `surat_masuk`
--

INSERT INTO `surat_masuk` (`id_surat`, `nomor_agenda`, `tanggal_terima`, `tanggal_surat`, `nomor_surat`, `id_pengirim`, `id_klasifikasi`, `perihal`, `sifat_surat`, `jumlah_lampiran`, `file_surat`, `status_surat`, `keterangan`, `id_pencatat`, `created_at`, `updated_at`) VALUES
(1, 'SM-20261202-091529-FE51', '2026-12-02', '2026-12-02', '13', 1, 1, 'pengadaan sistem utama', 'biasa', 5, 'fb653e8f282bb6f03ccd42c2f7a661a3.jpeg', 'selesai', NULL, 1, '2026-12-02 02:15:29', '2026-12-02 02:17:51');

-- --------------------------------------------------------

--
-- Struktur dari tabel `users`
--

CREATE TABLE `users` (
  `id_user` bigint UNSIGNED NOT NULL,
  `nama` varchar(100) NOT NULL,
  `username` varchar(50) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `role` enum('admin','pimpinan','staf') NOT NULL DEFAULT 'staf',
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

--
-- Dumping data untuk tabel `users`
--

INSERT INTO `users` (`id_user`, `nama`, `username`, `password_hash`, `role`, `created_at`) VALUES
(1, 'dino', 'dinos', '$2b$12$dWNQzFDxcq7tDzV2Ostc9OwdHkHDtZJh84BcMH.ax.WjOztG4wo0K', 'admin', '2026-12-02 02:11:20'),
(2, 'demo', 'demos', '$2b$12$Si2aS1uKYS/xZMwLhHCgNuRodIv2b2NLbuxEvjY4usqgabSk0V.Oe', 'pimpinan', '2026-12-02 02:17:02');

--
-- Indeks untuk tabel yang dibuang
--

--
-- Indeks untuk tabel `disposisi`
--
ALTER TABLE `disposisi`
  ADD PRIMARY KEY (`id_disposisi`),
  ADD KEY `fk_disposisi_dari` (`dari_user`),
  ADD KEY `idx_disposisi_surat` (`id_surat`),
  ADD KEY `idx_disposisi_penerima_status` (`kepada_user`,`status_disposisi`);

--
-- Indeks untuk tabel `klasifikasi_surat`
--
ALTER TABLE `klasifikasi_surat`
  ADD PRIMARY KEY (`id_klasifikasi`),
  ADD UNIQUE KEY `kode_klasifikasi` (`kode_klasifikasi`);

--
-- Indeks untuk tabel `pengirim`
--
ALTER TABLE `pengirim`
  ADD PRIMARY KEY (`id_pengirim`);

--
-- Indeks untuk tabel `surat_masuk`
--
ALTER TABLE `surat_masuk`
  ADD PRIMARY KEY (`id_surat`),
  ADD UNIQUE KEY `nomor_agenda` (`nomor_agenda`),
  ADD KEY `fk_surat_pengirim` (`id_pengirim`),
  ADD KEY `fk_surat_klasifikasi` (`id_klasifikasi`),
  ADD KEY `fk_surat_pencatat` (`id_pencatat`),
  ADD KEY `idx_surat_tanggal_terima` (`tanggal_terima`),
  ADD KEY `idx_surat_status` (`status_surat`),
  ADD KEY `idx_surat_nomor_surat` (`nomor_surat`);

--
-- Indeks untuk tabel `users`
--
ALTER TABLE `users`
  ADD PRIMARY KEY (`id_user`),
  ADD UNIQUE KEY `username` (`username`);

--
-- AUTO_INCREMENT untuk tabel yang dibuang
--

--
-- AUTO_INCREMENT untuk tabel `disposisi`
--
ALTER TABLE `disposisi`
  MODIFY `id_disposisi` bigint UNSIGNED NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=2;

--
-- AUTO_INCREMENT untuk tabel `klasifikasi_surat`
--
ALTER TABLE `klasifikasi_surat`
  MODIFY `id_klasifikasi` bigint UNSIGNED NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=4;

--
-- AUTO_INCREMENT untuk tabel `pengirim`
--
ALTER TABLE `pengirim`
  MODIFY `id_pengirim` bigint UNSIGNED NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=2;

--
-- AUTO_INCREMENT untuk tabel `surat_masuk`
--
ALTER TABLE `surat_masuk`
  MODIFY `id_surat` bigint UNSIGNED NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=2;

--
-- AUTO_INCREMENT untuk tabel `users`
--
ALTER TABLE `users`
  MODIFY `id_user` bigint UNSIGNED NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=3;

--
-- Ketidakleluasaan untuk tabel pelimpahan (Dumped Tables)
--

--
-- Ketidakleluasaan untuk tabel `disposisi`
--
ALTER TABLE `disposisi`
  ADD CONSTRAINT `fk_disposisi_dari` FOREIGN KEY (`dari_user`) REFERENCES `users` (`id_user`) ON DELETE RESTRICT ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_disposisi_kepada` FOREIGN KEY (`kepada_user`) REFERENCES `users` (`id_user`) ON DELETE RESTRICT ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_disposisi_surat` FOREIGN KEY (`id_surat`) REFERENCES `surat_masuk` (`id_surat`) ON DELETE CASCADE ON UPDATE CASCADE;

--
-- Ketidakleluasaan untuk tabel `surat_masuk`
--
ALTER TABLE `surat_masuk`
  ADD CONSTRAINT `fk_surat_klasifikasi` FOREIGN KEY (`id_klasifikasi`) REFERENCES `klasifikasi_surat` (`id_klasifikasi`) ON DELETE SET NULL ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_surat_pencatat` FOREIGN KEY (`id_pencatat`) REFERENCES `users` (`id_user`) ON DELETE SET NULL ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_surat_pengirim` FOREIGN KEY (`id_pengirim`) REFERENCES `pengirim` (`id_pengirim`) ON DELETE RESTRICT ON UPDATE CASCADE;
COMMIT;

/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
