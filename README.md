# ✨ Stiker Studio

Aplikasi web **lokal & open-source** untuk menyiapkan stiker dari awal sampai siap cetak dan preview di laptop — tanpa API berbayar, tanpa upload ke cloud, dan tanpa watermark.

## Fitur Utama

1. **Koleksi & Perbagus Stiker (Upload Sendiri)**
   - **Mode Siap Pakai (Tanpa AI):** Langsung upload gambar PNG transparan / stiker yang sudah jadi dan pakai ke preview laptop atau lembar cetak.
   - **Mode Cepat (OpenCV, Tanpa AI):** Hapus background warna polos/tinta di kertas putih + pertajam / perapi logo datar secara instan.
   - **Mode AI Lokal (ONNX Runtime — opsional):**
     - **Hapus Background AI:** `BiRefNet Lite` (tepi sangat rapi) atau `ISNet General`.
     - **Upscale & Perbagus AI (2× / 4×):**
       - `UltraSharp 4×` — paling tajam untuk ilustrasi, anime, logo, dan teks stiker.
       - `Real-ESRGAN 4× / 2×` — serbaguna untuk foto & menghilangkan artefak kompresi JPEG.
       - `ClearReality 4×` — super ringan (1,7 MB) & cepat.
   - **Outline Putih Die-Cut otomatis** (ketebalan bisa diatur dalam mm) + perbandingan **Sebelum vs Sesudah**.

2. **Preview Stiker di Laptop (Semua Laptop & Foto Asli!)**
   - **Simulasi Laptop (Skala cm Asli):** Preset siap pakai (`HP 14s`, `MacBook Air 13"`, `MacBook Pro 14"/16"`, `ThinkPad 14"`, `ASUS Zenbook 14"`, `Gaming 15.6"`) **atau custom laptop apa saja** — atur lebar × tinggi (cm), warna bodi, tekstur (brushed/matte), dan logo (lingkaran/pojok/polos).
   - **Foto Laptop Asli:** Upload foto laptop aslimu, putar 90° bila perlu, tandai 4 sudut tutup laptop + masukkan lebar tutup asli (cm) agar ukuran stiker **akurat sesuai skala dunia nyata**, serta tandai area logo/stiker lama agar tidak tertimpa saat auto-arrange.
   - **Editor Interaktif:** Seret, putar (scroll / `R` / `E`), ubah ukuran cm, atur urutan lapisan, Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), **Susun Otomatis** (`Rapi` tidak tumpuk & `Tumpuk` gaya sticker-bomb), **Isi Acak**, dan ekspor gambar JPG resolusi tinggi dengan bayangan realistis.

3. **Pembuat Lembar Cetak 300 DPI (A3+ / A3 / A4 / Custom)**
   - Penataan otomatis (*bin-packing* berbasis FFT) agar muat maksimal tanpa saling menimpa.
   - Ekspor lengkap siap kirim ke percetakan:
     - **PDF + Spot Color `CutContour`** (langsung terbaca mesin cutting stiker!)
     - **PNG & JPG 300 DPI**
     - **SVG Garis Potong**
     - Peringatan otomatis jika ada stiker beresolusi rendah (< 240 DPI).

---

## Panduan Instalasi

Kebutuhan: **Python 3.10+**

### 1. Clone Repository

```bash
git clone https://github.com/<username>/stiker-studio.git
cd stiker-studio
```

### 2. Buat Virtual Environment & Install Dependensi Dasar

```bash
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

> **Catatan:** Dengan `requirements.txt` saja, aplikasi sudah **100% bisa dipakai** untuk gambar stiker siap pakai, mode hapus background cepat (OpenCV), preview laptop (simulasi & foto asli), dan cetak lembar A3+ 300 DPI!

### 3. (Opsional) Aktifkan AI Upscale & Hapus Background

Untuk memakai AI **UltraSharp 4×**, **Real-ESRGAN 4×**, **ClearReality 4×**, dan **BiRefNet Lite / ISNet** langsung di web (tanpa perlu install PyTorch 2 GB!):

```bash
# CPU (Windows / macOS / Linux):
pip install -r requirements-ai.txt

# Atau di Windows jika ingin akselerasi GPU (AMD / Intel / NVIDIA DirectML):
pip install onnxruntime-directml
```

Model ONNX (1,7 MB – 214 MB) akan **diunduh otomatis** ke folder `data/models/` saat pertama kali dipilih, atau bisa diunduh lewat tombol **🤖 Model AI** di pojok kanan atas web.

> **Tips pengguna yang sudah punya model ONNX lokal** (misalnya dari SuperTools): set environment variable `STIKER_MODEL_DIRS` ke folder model agar tidak perlu mengunduh ulang:
> ```powershell
> $env:STIKER_MODEL_DIRS = "D:\coding\ai_tools\supertools\data\models;C:\Users\arack\stiker_work\models"
> python app.py --open
> ```

---

## Menjalankan Aplikasi

```bash
python app.py --open
```

Buka browser ke **http://127.0.0.1:8780** (port bisa diganti dengan `--port 9000`).

---

## Struktur Proyek

```text
stiker-studio/
├── app.py                    # Server web & REST API (Python stdlib, tanpa framework berat)
├── stiker_studio/
│   ├── models.py             # Registry model ONNX, auto-downloader & cache sesi
│   ├── enhance.py            # Hapus background (AI & OpenCV), AI upscale tiled, outline die-cut
│   ├── laptop.py             # Simulator laptop custom, kalibrasi foto asli, auto-arrange & render
│   └── sheet.py              # Bin-packing lembar cetak 300 DPI + PDF CutContour + SVG
├── static/                   # Web UI (HTML + CSS + JS murni, tanpa build step)
├── requirements.txt          # Dependensi inti
└── requirements-ai.txt       # Dependensi AI opsional (ONNX Runtime)
```

## Lisensi

MIT License — bebas dipakai, dimodifikasi, dan dibagikan untuk semua orang.
