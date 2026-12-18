# AdobeStock Vector Forge

Aplikasi web lokal ringan ($0 biaya operasional) untuk Lubuntu/Ubuntu Linux yang memproduksi aset vektor AI secara batch terstruktur, unik 3 lapis, dan patuh penuh terhadap aturan teknis & kebijakan konten **Adobe Stock** (termasuk Generative AI compliance).

## Fitur Utama
- **Arsitektur $0 & Ringan**: Python 3 + FastAPI + Uvicorn + SQLite3 + Vanilla HTML/CSS/JS (tanpa build React berat).
- **2 Mode Mesin AI Gratis**:
  - **Mode A (LLM-to-SVG)**: Google AI Studio Free Tier (`google-genai`, default `gemini-2.5-flash`) dilengkapi *Sliding-Window RPM Rate Limiter* & *Exponential Backoff* saat 429.
  - **Mode B (Hybrid Blueprint + Local Procedural Composer)**: Panggil AI 1x untuk cetak biru JSON lalu mesin Python lokal mensintesis banyak vektor berbeda secara struktural tanpa menguras kuota API.
  - Modular: mendukung provider *OpenAI-compatible* gratis lain (Groq, OpenRouter Free, Ollama lokal).
- **Smart Seasonal Lead-Time Engine (+60 s/d +90 hari)**: Otomatis memprioritaskan tema musiman 2–3 bulan sebelum hari H, dicampur dengan tema Evergreen bernilai komersial tinggi (default 70% Evergreen / 30% Musiman).
- **Mesin Anti-Kembar 3 Lapis**:
  1. Matriks Kombinatorial 6 Dimensi (`Kategori x Subjek x Komposisi x Gaya x Palet x Rasio Aspek`).
  2. Ledger SQLite Permanen (`data/history.db`) dengan `permanent_blacklist` yang mengunci konsep & hash aset yang dihapus/ditolak maupun yang sudah diekspor.
  3. Deduplikasi Visual Perceptual Hash (`pHash` & `dHash`, Hamming Distance via Pillow + `imagehash`).
- **Kepatuhan Ketat Adobe Stock**:
  - Blokir merek dagang, brand, karakter, nama artis, mata uang resmi (`data/ip_blacklist.json`).
  - Strict SVG Sanitizer (`lxml` + `scour`/`svgo`): melarang `<text>`, `<tspan>`, `<image>`, `data:image/`, `<script>`, `<foreignObject>`, `<filter>`/`feGaussianBlur`, URL eksternal, CMYK, layer tersembunyi, atau XML rusak.
  - Exporter 2 Opsi: **SVG Murni** atau **EPS (PS Level 2) + JPG Preview ≥ 10 MP** via Inkscape CLI, lengkap dengan `adobe_stock_metadata.csv` (UTF-8 tanpa BOM, header `Filename,Title,Keywords,Category,Releases`), `UPLOAD_COMPLIANCE_NOTE.txt`, dan paket `.zip`.

## Instalasi & Menjalankan (Lubuntu/Ubuntu Linux)
```bash
./install.sh
./start.sh
```
Lalu buka `http://127.0.0.1:8080` dan masukkan API Key gratis Google AI Studio di tab **4. Pengaturan & Blacklist** (atau tulis ke file `.env`).

## Pengujian Otomatis
```bash
.venv/bin/pytest -v
```
