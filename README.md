# ASCII Eye

Satu mata ASCII yang hidup di terminal: mengikuti mouse, berkedip, dan bisa
bangkit jadi Sharingan. Semuanya huruf ASCII berwarna yang dihitung langsung
tiap frame dengan Python dan numpy.

![Pratinjau](preview.png)

## Menjalankan

Butuh Linux, macOS, atau WSL, Python 3.10+, dan terminal dengan truecolor
serta dukungan mouse.

```sh
./mata
```

Saat pertama kali dijalankan, numpy dipasang ke `.venv` di folder ini. Makin
besar jendela terminalnya, makin detail gambarnya.

## Kontrol

| Tombol | Efek |
|---|---|
| Gerak mouse | Mata mengikuti kursor; diam 3 detik = autopilot |
| `M` | Ganti mode Distorsi / Sharingan |
| `Spasi` | Berkedip |
| `P` | Ganti warna |
| `H` | Tampilkan atau sembunyikan info |
| `Q` | Keluar |

**Mode Distorsi:** tahan klik kiri untuk distorsi, tahan klik kanan untuk hipnotis.
Di mode ini mata punya perasaan: kaget, risih, curiga, dan mengantuk, tergantung
gerak kursor. Mata-mata kecil juga sesekali terbuka di latar.

**Mode Sharingan:** klik kiri mengganti mata: 3 tomoe, Mangekyou Kakashi,
Mangekyou Madara, lalu mata biasa.

| Mata | Aksi | Jurus |
|---|---|---|
| Kakashi | Tahan klik kiri | Kamui: layar tersedot ke kursor |
| Madara | Tahan klik kiri | Susanoo |
| Madara | Klik kanan | Mugen Tsukuyomi, klik lagi untuk membubarkan |
| Selain Madara | Tahan klik kanan | Rinne Sharingan, lama-lama menangis darah |

## Catatan

Karya penggemar tidak resmi. Naruto dan semua nama di dalamnya milik Masashi
Kishimoto dan pemegang haknya.
