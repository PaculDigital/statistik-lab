"""
Penelitian STATISTIK Lab. — kerangka aplikasi web.

Modul (kerangka, dibangun bertahap):
  📚 BELAJAR   — kamus istilah berslider
  🧪 BUAT DATA — simulator data penelitian
  🩺 DIAGNOSIS DATA — (dulu KLINIK) unggah data SPSS/PLS
  🎓 UJIAN     — (Fase 4)
  🧭 PEMILIH   — (Fase 5)
  ⚙️ PENGATURAN

Aturan induk:
  - Hitungan statistik LOKAL (numpy/scipy) — TANPA AI, gratis, instan.
  - AI hanya untuk interpretasi/soal, WAJIB ada tombol ON/OFF.
  - Jangan tempel teks server ke innerHTML — pakai aman().
"""
from __future__ import annotations

import os
import json
from pathlib import Path

from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import (HTMLResponse, JSONResponse,
                               RedirectResponse, Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

BASE = Path(__file__).resolve().parent
STATIC = BASE / 'static'
_VERSI_ASET = '0'

app = FastAPI(title='Penelitian STATISTIK Lab.', docs_url=None, redoc_url=None)


@app.middleware('http')
async def _pasang_sesi(request: Request, call_next):
    """Sesi ANONIM (keputusan Bos 22Okt26): tiap browser menerima cookie
    sl_sesi berisi kode acak (tanpa login, tanpa data pribadi; 30 hari).
    Dipakai HANYA untuk memisahkan simpanan 'data terakhir' Buat Data
    antar-pengunjung supaya unduhan tidak tertukar saat dipakai banyak
    mahasiswa bersamaan. Sesi tersedia sebagai request.state.sesi."""
    import re
    import uuid
    sesi = request.cookies.get('sl_sesi', '')
    disajikan = bool(re.fullmatch(r'[a-f0-9]{32}', sesi or ''))
    if disajikan:
        request.state.sesi = sesi
        return await call_next(request)
    # ⚠️ BUG-1 (review agen Bos 22Okt26, TERBUKTI): dulu sesi baru hanya
    # dipasang di COOKIE respons, sedangkan request PERTAMA ini sendiri
    # berjalan dengan state.sesi = None → generate pertama masuk slot
    # BERSAMA, unduhan pertama (sudah membawa cookie) mencari berkas sesi
    # yang belum ada → 404 "Belum ada data". Mahasiswa harus generate
    # DUA kali. Sekarang sesi baru langsung dipakai request ini juga.
    # Klien yang tak pernah mengembalikan cookie membuat satu berkas sesi
    # yatim per generate — dibersihkan penyapu berkas sesi (umur dan jumlah).
    sesi = uuid.uuid4().hex
    request.state.sesi = sesi
    response = await call_next(request)
    proto = request.headers.get('x-forwarded-proto', request.url.scheme)
    response.set_cookie(
        'sl_sesi', sesi, max_age=30 * 24 * 3600, path='/',
        httponly=True, samesite='lax', secure=(proto == 'https'))
    return response
app.mount('/static', StaticFiles(directory=str(STATIC)), name='static')

templates = Jinja2Templates(directory=str(BASE / 'templates'))


# ═══════════════════════════════════════════════════════════════════════════
# MAKRO IKON LUCIDE (nama divalidasi — cegah penyisipan markup)
# ═══════════════════════════════════════════════════════════════════════════
def _ikon(nama: str, ukuran: int = 16, kelas: str = '') -> Markup:
    import re
    if not re.fullmatch(r'[a-z0-9-]{1,40}', nama or ''):
        return Markup('')
    kls = ('ik ' + kelas).strip()
    return Markup(
        '<svg class="%s" width="%d" height="%d" aria-hidden="true">'
        '<use href="#ik-%s"></use></svg>' % (kls, int(ukuran), int(ukuran), nama))


def _ikon_sprite() -> Markup:
    p = STATIC / 'ikon' / 'lucide.svg'
    try:
        return Markup(p.read_text(encoding='utf-8'))
    except OSError:
        return Markup('')


templates.env.globals['ikon'] = _ikon
templates.env.globals['ikon_sprite'] = _ikon_sprite

# ── Status AI (tombol ON/OFF) — disimpan di berkas kecil, tanpa DB ───────
STATUS_AI = BASE.parent / 'data' / 'ai_aktif.txt'


def ai_aktif() -> bool:
    try:
        return STATUS_AI.read_text(encoding='utf-8').strip() == '1'
    except OSError:
        return False


def set_ai(nilai: bool) -> bool:
    STATUS_AI.parent.mkdir(parents=True, exist_ok=True)
    STATUS_AI.write_text('1' if nilai else '0', encoding='utf-8')
    return nilai


templates.env.globals['ai_aktif'] = ai_aktif


# ═══════════════════════════════════════════════════════════════════════════
# ROUTE
# ═══════════════════════════════════════════════════════════════════════════
MODUL = [
    {'slug': 'mulai', 'nama': 'MULAI', 'ikon': 'play',
     'warna': '#2E7D6F', 'siap': True,
     'ringkas': 'Pilih jenis penelitianmu dulu — jalurnya bercabang dari sini.'},
    {'slug': 'belajar', 'nama': 'BELAJAR', 'ikon': 'book-open',
     'warna': '#2E7D6F', 'siap': True,
     'ringkas': 'Kamus istilah statistik dengan slider — pahami lewat gambar, bukan hafalan.'},
    {'slug': 'buat-data', 'nama': 'BUAT DATA', 'ikon': 'flask-conical',
     'warna': '#B5762A', 'siap': True,
     'ringkas': 'Rancang datamu, lihat hasilnya sebelum diolah di SPSS atau SmartPLS.'},
    {'slug': 'klinik', 'nama': 'DIAGNOSIS DATA', 'ikon': 'microscope',
     'warna': '#A85A5A', 'siap': True,
     'ringkas': 'Unggah data SPSS/SmartPLS (.sav/.csv/.xlsx) — kami periksa '
                'mana yang sudah benar dan mana yang perlu dibetulkan.'},
    {'slug': 'ujian', 'nama': 'UJIAN', 'ikon': 'graduation-cap',
     'warna': '#5A6FA8', 'siap': False,
     'ringkas': 'Latihan soal statistik, individual atau kelompok.'},
    {'slug': 'pemilih', 'nama': 'PEMILIH ALAT', 'ikon': 'compass',
     'warna': '#7A5AA8', 'siap': False,
     'ringkas': 'Bingung mau pakai SPSS atau SmartPLS? Jawab beberapa pertanyaan, dapat rekomendasi.'},
    {'slug': 'pengaturan', 'nama': 'PENGATURAN', 'ikon': 'settings',
     'warna': '#5F6B70', 'siap': True,
     'ringkas': 'Atur saklar AI, tampilan, dan pilihan unduhan data penelitianmu.'},
    {'slug': 'kualitatif', 'nama': 'KUALITATIF', 'ikon': 'file-text',
     'warna': '#7A5AA8', 'siap': True,
     'ringkas': 'Penelitian kata & cerita — panduan wawancara, koding, '
                'triangulasi, sampai SWOT.'},
]


def _konteks(request: Request, aktif: str, judul: str) -> dict:
    # ⚠️ CAP VERSI ASET (akar, 18Sep26) — lihat penjelasan di dasar.html.
    # Diambil dari CAP WAKTU BERKAS CSS, jadi tidak mungkin basi: begitu
    # berkas berubah, versinya otomatis berubah dan cache dianggap baru.
    global _VERSI_ASET
    try:
        cap = (STATIC / 'gaya.css').stat().st_mtime
    except OSError:
        cap = 0
    _VERSI_ASET = str(int(cap))
    # META DESCRIPTION (Wulan, 20Okt26): ambil 'ringkas' modul yang sedang
    # dibuka, supaya deskripsi halaman benar-benar menjelaskan isinya —
    # bukan kalimat baku yang sama di semua halaman. Halaman yang tidak
    # punya modul (beranda, /kuantitatif) → None → template pakai baku.
    ringkas = next((m.get('ringkas') for m in MODUL if m['slug'] == aktif), None)
    return {'request': request, 'aktif': aktif, 'judul': judul, 'modul': MODUL,
            'ai': ai_aktif(), 'versi_aset': _VERSI_ASET, 'ringkas': ringkas}


@app.get('/', response_class=HTMLResponse)
async def beranda(request: Request):
    return templates.TemplateResponse(request, 'beranda.html',
                                      _konteks(request, 'beranda', 'Beranda'))


@app.get('/belajar', response_class=HTMLResponse)
async def belajar(request: Request):
    return templates.TemplateResponse(request, 'belajar.html',
                                      _konteks(request, 'belajar', 'BELAJAR'))


# ── TAHAP 1: pilih JENIS penelitian (ACC Bos 18Sep26) ────────────────────
# MENGAPA ADA: /buat-data dulu langsung meminta angka β → bagi orang awam
# itu seperti mengisi formulir pajak (dia belum tahu mau model apa).
# Halaman ini cuma mengarahkan; TIDAK ada perhitungan di sini.
@app.get('/mulai', response_class=HTMLResponse)
async def mulai(request: Request):
    return templates.TemplateResponse(request, 'mulai.html',
                                      _konteks(request, 'mulai', 'Mulai'))


# ── TAHAP 2: pilih MODEL kuantitatif (ACC Bos 18Sep26) ───────────────────
# Kartu bergambar + bahasa TUJUAN penelitian (bukan nama teknik), supaya
# orang awam paham tanpa harus tahu istilah "mediasi"/"moderasi" dulu.
@app.get('/kuantitatif', response_class=HTMLResponse)
async def kuantitatif(request: Request):
    return templates.TemplateResponse(request, 'kuantitatif.html',
                                      _konteks(request, 'kuantitatif', 'Kuantitatif'))


# ── PERIKSA SYARAT: grafik uji asumsi (ACC Bos 18Sep26, pilihan A) ───────
# MENGAPA ADA: di SPSS grafik ini tersembunyi di Analyze → Regression →
# Plots; mahasiswa sering lupa / tidak tahu cara membacanya. Halaman ini
# memberi gambar + TAFSIR + cara mengeceknya sendiri. Bos minta keterangan
# didetailkan (ACC #3), dan minta tampil DUA-DUANYA (SPSS + khas PLS).
@app.get('/syarat')
async def syarat():
    """DIALIHKAN ke tab "Baca Grafik" di BELAJAR (ACC Bos 19Sep26 langkah 3A).

    ⚠️ MENGAPA DIALIHKAN, BUKAN DIHAPUS (20Sep26):
      (a) 7 kartu bacaannya sudah PINDAH ke BELAJAR tab ke-3 "Baca Grafik" —
          halaman ini jadi isi kembar;
      (b) BANYAK tautan lama menuju ke sini: /belajar, /kuantitatif, /segera,
          dan bookmark mahasiswa. Menghapus rutenya = tautan PATAH (404);
      (c) aturan Bos: "alihkan, jangan matikan".
    ⇒ 308 (PERMANENT REDIRECT): peramban & mesin pencari ikut memindahkan
      alamatnya, jadi tidak ada yang tersesat dan tidak ada isi kembar.

    template 'syarat.html' SENGAJA dibiarkan ada di disk — kalau Bos mau
    menghidupkan halamannya lagi, cukup kembalikan rutenya.
    """
    return RedirectResponse('/belajar#tab-3', status_code=308)


# ── DIAGNOSIS DATA: ALAT unggah + periksa + cara membetulkan ──────────────
# ACC Bos 19Sep26 (verbatim): "Halaman Syarat, jadikan tool / alat saja.
#   Namanya Diagnosis Data SPSS & PLS. Isinya user upload data dari spss
#   atau pls, untuk di diaknosa dan cara tulisnya. Benar katakan benar
#   salah katakan salah dan beri panduan untuk cara membetulkan data."
# Keputusan Bos: 1B (terima .xlsx/.csv/.sav) · 2A (tunjuk kolom manual) ·
#   3A (7 kartu bacaan /syarat dipindah ke BELAJAR — NANTI, Tahap 2).
# MENGAPA pakai menu 'klinik' (yang sudah ADA) dan bukan menu baru:
# menu 'klinik' sudah terdaftar di MODUL dengan ringkas yang HAMPIR SAMA
# ("Unggah data lapangan (.sav/.csv/.xlsx) — periksa & jelaskan cara
# memperbaikinya"). Kalau dibuat menu baru, dua menu saling menimpa dan
# mahasiswa bingung mana yang dipakai. ⇒ ISI menu yang sudah ada.
@app.get('/klinik', response_class=HTMLResponse)
@app.get('/diagnosis', response_class=HTMLResponse)
async def diagnosis(request: Request):
    """DIAGNOSIS DATA SPSS & PLS — alat unggah + diagnosa + cara membetulkan.

    ⚠️ NAMA MENU (keputusan Bos 19Sep26, VERBATIM): "menu KLINIK diganti nama
    jadi 'DIAGNOSIS DATA' + diisi alat unggah". Jadi MENU-nya bernama
    DIAGNOSIS DATA, tapi SLUG/tautannya tetap `klinik` (tautan lama tidak
    patah, dan `_konteks(request,'klinik',...)` menyalakan menu yang benar).
    `/diagnosis` DIPERTAHANKAN sebagai tautan pendek yang enak diketik.
    """
    return templates.TemplateResponse(request, 'diagnosis.html',
                                      _konteks(request, 'klinik', 'Diagnosis Data'))


@app.get('/kualitatif', response_class=HTMLResponse)
async def kualitatif(request: Request):
    k = _konteks(request, 'kualitatif', 'Kualitatif — Penelitian Kata & Cerita')
    return templates.TemplateResponse(request, 'kualitatif.html', k)


@app.get('/buat-data', response_class=HTMLResponse)
async def buat_data(request: Request):
    k = _konteks(request, 'buat-data', 'BUAT DATA')
    # ⚠️ BATAS TOTAL β untuk cara 'berantai' — SATU SUMBER (ACC Bos 18Sep26,
    #    Opsi C). Dikirim dari server supaya JS tidak menyimpan angka
    #    bisnis sendiri (pelajaran EduAi 15Sep26: batas yang ditulis di dua
    #    tempat bikin gerbang tak pernah tersentuh).
    from app.berkas_kerja import BATAS_BETA_RANTAI
    k['batas_beta_rantai'] = BATAS_BETA_RANTAI
    # ⚠️ BATAS BEDA KELOMPOK (MANOVA) — SATU SUMBER (ACC Bos 21Sep26, Opsi A).
    #    Halaman memakai angka ini supaya JS tidak menyimpan angka bisnis
    #    sendiri (pelajaran EduAi: batas di dua tempat → gerbang tak tersentuh).
    from app.hitung.kelompok import BEDA_MAKS, BEDA_MIN
    k['beda_min'] = BEDA_MIN
    k['beda_maks'] = BEDA_MAKS
    # model dari URL (?model=banding-kelompok) → halaman bisa memilih mode
    k['model'] = request.query_params.get('model') or ''
    return templates.TemplateResponse(request, 'buat_data.html', k)


@app.get('/pengaturan', response_class=HTMLResponse)
async def pengaturan(request: Request):
    return templates.TemplateResponse(request, 'pengaturan.html',
                                      _konteks(request, 'pengaturan', 'PENGATURAN'))


@app.get('/segera/{slug}', response_class=HTMLResponse)
async def segera(request: Request, slug: str):
    m = next((x for x in MODUL if x['slug'] == slug), None)
    k = _konteks(request, slug, m['nama'] if m else 'Modul')
    k['m'] = m
    return templates.TemplateResponse(request, 'segera.html', k)


# ═══════════════════════════════════════════════════════════════════════════
# BERKAS UNTUK MESIN PENCARI (Wulan, 20Okt26)
#
# AKAR: /favicon.ico & /sitemap.xml dulu 404, dan beranda tak punya meta
# description — cuplikan di Google jadi kosong. Bukan kerusakan, tapi
# kelengkapan yang nyata kurang.
#
# ⚠️ /robots.txt dulu 200 TANPA rute di kode (dilayani lapisan luar).
#    Sekarang dilayani app supaya ISI-nya ikut terkendali dan menunjuk
#    sitemap. Kalau nanti ada proxy yang menimpanya, uji SEO akan protes.
# ═══════════════════════════════════════════════════════════════════════════
@app.get('/favicon.ico', include_in_schema=False)
async def favicon_ico():
    """Favicon. Chrome/Firefox modern menerima SVG; ini menyajikan SVG
    dengan jalur .ico supaya peramban lama & pemindai tetap dapat 200."""
    from fastapi.responses import FileResponse
    return FileResponse(STATIC / 'favicon.svg',
                        media_type='image/svg+xml',
                        headers={'Cache-Control': 'public, max-age=604800'})


@app.get('/sitemap.xml', include_in_schema=False)
async def sitemap_xml(request: Request):
    """Sitemap DIHITUNG dari MODUL — modul baru otomatis ikut, tak bisa basi."""
    from fastapi.responses import Response
    dasar = str(request.base_url).rstrip('/')
    # hanya halaman yang benar-benar ADA (siap=True); /segera/* tidak didaftar
    jalur = ['/'] + [f'/{m["slug"]}' for m in MODUL if m.get('siap')]
    jalur += ['/kuantitatif', '/kualitatif', '/diagnosis']
    # buang duplikat sambil menjaga urutan
    terlihat, unik = set(), []
    for j in jalur:
        if j not in terlihat:
            terlihat.add(j)
            unik.append(j)
    baris = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for j in unik:
        baris.append(f'  <url><loc>{dasar}{j}</loc>'
                     f'<changefreq>weekly</changefreq>'
                     f'<priority>{"1.0" if j == "/" else "0.8"}</priority></url>')
    baris.append('</urlset>')
    return Response('\n'.join(baris), media_type='application/xml')


@app.get('/robots.txt', include_in_schema=False)
async def robots_txt(request: Request):
    """Robots menunjuk sitemap — dulu tidak ada di kode sama sekali."""
    from fastapi.responses import PlainTextResponse
    dasar = str(request.base_url).rstrip('/')
    isi = ('User-agent: *\n'
           'Allow: /\n'
           'Disallow: /api/\n'
           '\n'
           f'Sitemap: {dasar}/sitemap.xml\n')
    return PlainTextResponse(isi)


# ═══════════════════════════════════════════════════════════════════════════
# API
# ═══════════════════════════════════════════════════════════════════════════
@app.get('/api/status')
async def api_status():
    return {'app': 'Penelitian STATISTIK Lab.', 'ai_aktif': ai_aktif(),
            'versi': 'fase1'}


# Kartu demografi baku terkunci 20 Des 2026 (tiga keluarga responden).
# Sumber kebenaran: demografi-baku-terkunci.md kategori 3. Ubah di sini
# hanya bila Boss mengubah kuncinya.
KARTU_DEMOGRAFI = {
    'A': {
        'keluarga': 'A',
        'untuk': 'Pemilik atau pengelola UMKM',
        'butir': [
            {'nama': 'Jenis kelamin', 'jenis': 'pilihan',
             'pilihan': ['Laki-laki', 'Perempuan']},
            {'nama': 'Usia', 'jenis': 'pilihan',
             'pilihan': ['Di bawah 25 tahun', '25 sampai 34 tahun',
                         '35 sampai 44 tahun', '45 sampai 54 tahun',
                         '55 tahun ke atas']},
            {'nama': 'Pendidikan terakhir', 'jenis': 'pilihan',
             'pilihan': ['SD atau sederajat', 'SMP atau sederajat',
                         'SMA atau sederajat', 'Diploma', 'Sarjana',
                         'Pascasarjana']},
            {'nama': 'Jenis usaha', 'jenis': 'pilihan',
             'pilihan': ['Kuliner', 'Fesyen', 'Kerajinan', 'Ritel',
                         'Jasa', 'Manufaktur ringan', 'Lainnya']},
            {'nama': 'Lama usaha berjalan', 'jenis': 'pilihan',
             'pilihan': ['Kurang dari 1 tahun', '1 sampai 3 tahun',
                         '4 sampai 6 tahun', '7 sampai 10 tahun',
                         'Lebih dari 10 tahun']},
            {'nama': 'Jumlah karyawan', 'jenis': 'pilihan',
             'pilihan': ['1 sampai 4 orang', '5 sampai 9 orang',
                         '10 sampai 19 orang', '20 sampai 49 orang',
                         '50 orang ke atas']},
            {'nama': 'Omzet per bulan', 'jenis': 'pilihan',
             'pilihan': ['Kurang dari Rp10 juta',
                         'Rp10 juta sampai kurang dari Rp25 juta',
                         'Rp25 juta sampai kurang dari Rp50 juta',
                         'Rp50 juta sampai kurang dari Rp100 juta',
                         'Rp100 juta ke atas']},
            {'nama': 'Kecamatan lokasi usaha', 'jenis': 'isian_singkat',
             'pilihan': []},
            {'nama': 'Kanal digital yang dipakai usaha',
             'jenis': 'pilihan_banyak',
             'pilihan': ['Media sosial', 'Marketplace', 'WhatsApp Business',
                         'Aplikasi pesan antar', 'Situs web',
                         'Belum memakai kanal digital']},
        ],
    },
    'B': {
        'keluarga': 'B',
        'untuk': 'Pelanggan, konsumen, atau pengunjung',
        'butir': [
            {'nama': 'Jenis kelamin', 'jenis': 'pilihan',
             'pilihan': ['Laki-laki', 'Perempuan']},
            {'nama': 'Usia', 'jenis': 'pilihan',
             'pilihan': ['Di bawah 20 tahun', '20 sampai 29 tahun',
                         '30 sampai 39 tahun', '40 sampai 49 tahun',
                         '50 tahun ke atas']},
            {'nama': 'Pendidikan terakhir', 'jenis': 'pilihan',
             'pilihan': ['SD atau sederajat', 'SMP atau sederajat',
                         'SMA atau sederajat', 'Diploma', 'Sarjana',
                         'Pascasarjana']},
            {'nama': 'Pekerjaan', 'jenis': 'pilihan',
             'pilihan': ['Pelajar atau mahasiswa', 'Karyawan swasta',
                         'Pegawai negeri', 'Wirausaha', 'Ibu rumah tangga',
                         'Lainnya']},
            {'nama': 'Penghasilan per bulan', 'jenis': 'pilihan',
             'pilihan': ['Kurang dari Rp3 juta',
                         'Rp3 juta sampai kurang dari Rp5 juta',
                         'Rp5 juta sampai kurang dari Rp10 juta',
                         'Rp10 juta ke atas']},
            {'nama': 'Domisili', 'jenis': 'pilihan',
             'pilihan': ['Kota Bekasi', 'Kabupaten Bekasi', 'Jakarta',
                         'Bogor', 'Depok', 'Tangerang', 'Lainnya']},
            {'nama': 'Frekuensi membeli atau berkunjung dalam 6 bulan '
                     'terakhir', 'jenis': 'pilihan',
             'pilihan': ['1 kali', '2 sampai 3 kali', '4 sampai 6 kali',
                         'Lebih dari 6 kali']},
        ],
    },
    'C': {
        'keluarga': 'C',
        'untuk': 'Karyawan atau guru',
        'butir': [
            {'nama': 'Jenis kelamin', 'jenis': 'pilihan',
             'pilihan': ['Laki-laki', 'Perempuan']},
            {'nama': 'Usia', 'jenis': 'pilihan',
             'pilihan': ['Di bawah 25 tahun', '25 sampai 34 tahun',
                         '35 sampai 44 tahun', '45 sampai 54 tahun',
                         '55 tahun ke atas']},
            {'nama': 'Pendidikan terakhir', 'jenis': 'pilihan',
             'pilihan': ['SMA atau sederajat', 'Diploma', 'Sarjana',
                         'Pascasarjana']},
            {'nama': 'Lama bekerja di tempat sekarang', 'jenis': 'pilihan',
             'pilihan': ['Kurang dari 1 tahun', '1 sampai 3 tahun',
                         '4 sampai 6 tahun', '7 sampai 10 tahun',
                         'Lebih dari 10 tahun']},
            {'nama': 'Jabatan atau peran', 'jenis': 'isian_singkat',
             'pilihan': []},
            {'nama': 'Penghasilan per bulan', 'jenis': 'pilihan',
             'pilihan': ['Kurang dari Rp3 juta',
                         'Rp3 juta sampai kurang dari Rp5 juta',
                         'Rp5 juta sampai kurang dari Rp10 juta',
                         'Rp10 juta ke atas']},
            {'nama': 'Kecamatan lokasi kerja', 'jenis': 'isian_singkat',
             'pilihan': []},
        ],
    },
}

# Model penelitian yang dikenal endpoint butir: peran variabelnya.
MODEL_BUTIR = {
    'klasik': {'nama': 'Klasik (regresi)', 'perantara': 0, 'moderator': 0},
    'mediasi': {'nama': 'Mediasi satu perantara', 'perantara': 1,
                'moderator': 0},
    'mediasi-paralel': {'nama': 'Mediasi dua perantara paralel',
                        'perantara': 2, 'moderator': 0},
    'mediasi-berjenjang': {'nama': 'Mediasi dua perantara berjenjang',
                           'perantara': 2, 'moderator': 0},
    'moderasi': {'nama': 'Moderasi', 'perantara': 0, 'moderator': 1},
    'gabungan': {'nama': 'Mediasi termoderasi (gabungan)', 'perantara': 1,
                 'moderator': 1},
}


@app.get('/api/info')
async def api_info():
    """Daftar endpoint API Statistik Lab untuk agen dan aplikasi lain."""
    return {
        'app': 'Penelitian STATISTIK Lab.',
        'endpoint': [
            {'metode': 'GET', 'jalur': '/api/status',
             'guna': 'Status aplikasi dan AI.'},
            {'metode': 'GET', 'jalur': '/api/info',
             'guna': 'Daftar endpoint ini.'},
            {'metode': 'GET', 'jalur': '/api/demografi/kartu',
             'guna': 'Kartu demografi baku tiga keluarga responden. '
                     'Tambah ?keluarga=A, B, atau C untuk satu keluarga.'},
            {'metode': 'POST', 'jalur': '/api/butir/hitung',
             'guna': 'Hitung jumlah butir pertanyaan dan rekomendasi '
                     'responden dari model dan jumlah X.'},
            {'metode': 'POST', 'jalur': '/api/buat-data',
             'guna': 'Buat data klasik regresi.'},
            {'metode': 'POST', 'jalur': '/api/buat-data/jalur',
             'guna': 'Buat data jalur mediasi, moderasi, gabungan.'},
            {'metode': 'POST', 'jalur': '/api/manova/buat',
             'guna': 'Buat data beda kelompok MANOVA.'},
            {'metode': 'POST', 'jalur': '/api/diagnosis/unggah',
             'guna': 'Unggah data lapangan untuk diperiksa.'},
            {'metode': 'POST', 'jalur': '/api/diagnosis/periksa',
             'guna': 'Periksa data lapangan yang sudah diunggah.'},
            {'metode': 'POST', 'jalur': '/api/pls/artikel',
             'guna': 'Hitung PLS-SEM lengkap dari CSV untuk artikel.'},
            {'metode': 'POST', 'jalur': '/api/kualitatif/saran',
             'guna': 'Saran AI modul kualitatif.'},
            {'metode': 'GET', 'jalur': '/api/unduh',
             'guna': 'Unduh data hasil buat data (CSV atau XLSX).'},
        ],
        'model_butir': sorted(MODEL_BUTIR),
    }


@app.get('/api/demografi/kartu')
async def api_kartu_demografi(keluarga: str = ''):
    """Kartu demografi baku terkunci: A pemilik UMKM, B pelanggan atau
    pengunjung, C karyawan atau guru. Tanpa parameter, semua keluarga."""
    kunci = (keluarga or '').strip().upper()
    if kunci:
        if kunci not in KARTU_DEMOGRAFI:
            return JSONResponse(
                {'detail': 'Keluarga harus A, B, atau C.'}, status_code=400)
        kartu = KARTU_DEMOGRAFI[kunci]
        return {'terkunci': '20 Desember 2026', 'kartu': [kartu],
                'jumlah_butir_demografi': len(kartu['butir'])}
    return {'terkunci': '20 Desember 2026',
            'kartu': [KARTU_DEMOGRAFI[k] for k in ('A', 'B', 'C')],
            'jumlah_butir_demografi': {
                k: len(KARTU_DEMOGRAFI[k]['butir']) for k in ('A', 'B', 'C')}}


@app.post('/api/butir/hitung')
async def api_hitung_butir(payload: dict):
    """Hitung jumlah butir pertanyaan dari model penelitian.

    Badan: {"model": "mediasi", "jumlah_x": 2,
            "butir_per_variabel": {"x": 6, "m": 6, "y": 5},
            "keluarga_demografi": "A"}
    butir_per_variabel boleh kosong, bawaan 5 butir per variabel.
    keluarga_demografi boleh kosong; bila diisi, butir demografi
    keluarga itu ikut dihitung terpisah dari butir pernyataan.
    """
    model = str(payload.get('model') or 'mediasi').strip().lower()
    if model not in MODEL_BUTIR:
        return JSONResponse(
            {'detail': 'Model tidak dikenal. Pilihan: '
                       + ', '.join(sorted(MODEL_BUTIR)) + '.'},
            status_code=400)
    try:
        jumlah_x = int(payload.get('jumlah_x') or 1)
    except (TypeError, ValueError):
        jumlah_x = 0
    if jumlah_x < 1 or jumlah_x > 8:
        return JSONResponse(
            {'detail': 'jumlah_x harus 1 sampai 8.'}, status_code=400)
    bpv = payload.get('butir_per_variabel') or {}
    if not isinstance(bpv, dict):
        return JSONResponse(
            {'detail': 'butir_per_variabel harus objek, misalnya '
                       '{"x": 6, "m": 6, "y": 5}.'}, status_code=400)

    def _butir(kunci):
        try:
            nilai = int(bpv.get(kunci) or 5)
        except (TypeError, ValueError):
            nilai = 5
        return max(2, min(15, nilai))

    info = MODEL_BUTIR[model]
    variabel = []
    for i in range(1, jumlah_x + 1):
        variabel.append({'peran': 'X' + str(i), 'butir': _butir('x')})
    for i in range(1, info['perantara'] + 1):
        nama = 'M' if info['perantara'] == 1 else 'M' + str(i)
        variabel.append({'peran': nama, 'butir': _butir('m')})
    if info['moderator']:
        variabel.append({'peran': 'Z', 'butir': _butir('z')})
    variabel.append({'peran': 'Y', 'butir': _butir('y')})
    total_pernyataan = sum(v['butir'] for v in variabel)

    keluarga = str(payload.get('keluarga_demografi') or '').strip().upper()
    butir_demografi = 0
    if keluarga:
        if keluarga not in KARTU_DEMOGRAFI:
            return JSONResponse(
                {'detail': 'keluarga_demografi harus A, B, atau C.'},
                status_code=400)
        butir_demografi = len(KARTU_DEMOGRAFI[keluarga]['butir'])

    return {
        'model': model,
        'nama_model': info['nama'],
        'jumlah_x': jumlah_x,
        'variabel': variabel,
        'total_butir_pernyataan': total_pernyataan,
        'butir_demografi': butir_demografi,
        'total_butir_kuesioner': total_pernyataan + butir_demografi,
        'rekomendasi_responden': {
            'minimum': max(100, total_pernyataan * 5),
            'ideal': max(150, total_pernyataan * 10),
            'dasar': 'Patokan Boss: minimum 100, ideal 150 responden; '
                     'bila butir banyak, 5 sampai 10 kali jumlah butir '
                     'pernyataan.',
        },
    }


@app.post('/api/ai')
async def api_ai(payload: dict):
    return {'ai_aktif': set_ai(bool(payload.get('aktif')))}


def _teks_dari_balasan(mentah: str) -> str:
    """Ambil isi jawaban dari balasan 9router — TAHAN bentuk aneh.

    ⚠️ KENAPA PERLU (Wulan, 19Okt26 — terukur, bukan tebakan):
      9router membalas satu objek JSON, lalu MENEMPEL `data: [DONE]` di
      ekornya TANPA baris baru:

          {"choices":[{...}]}data: [DONE]

    Parser lama: mentah[find('{'):rfind('}')+1] → karena '}' terakhir ada
    di dalam "[DONE]" hasilnya JSON RUSAK → endpoint balas 200 tapi
    `content` tidak terambil → user melihat kotak KOSONG (bug senyap).
    Bukti: panjang respons 1426 char, jumlah '"content"' = 1, tapi
    teks terambil = 0 char. Jawaban asli memang ada di dalamnya.

    Urutan percobaan:
      1) JSON utuh / objek pertama via raw_decode (paling sering benar)
      2) buang ekor SSE `data: [DONE]` lalu coba lagi
      3) gabungkan delta SSE kalau balasannya memang streaming
    """
    if not mentah or not mentah.strip():
        return ''

    def _dari_objek(o):
        """Tarik teks dari satu objek balasan (utuh, bukan delta)."""
        if not isinstance(o, dict):
            return ''
        for ch in (o.get('choices') or []):
            # bentuk non-stream
            isi = ((ch.get('message') or {}).get('content') or '').strip()
            if isi:
                return isi
        return ''

    def _gabung_delta(teks: str) -> str:
        """Gabungkan delta SSE jadi satu teks utuh."""
        potongan = []
        for baris in teks.splitlines():
            baris = baris.strip()
            if not baris.startswith('data:'):
                continue
            isi_baris = baris[5:].strip()
            if not isi_baris or isi_baris == '[DONE]':
                continue
            try:
                o = json.loads(isi_baris)
            except Exception:
                continue
            for ch in (o.get('choices') or []):
                d = (ch.get('delta') or {}).get('content')
                if d:
                    potongan.append(d)
        return ''.join(potongan).strip()

    # ── (0) STREAMING MURNI: banyak baris "data: {...}" ──────────────────
    # ⚠️ Harus dicek DULU. Kalau tidak, raw_decode berhenti di objek
    #    PERTAMA dan cuma dapat potongan pertama ("Halo", bukan "Halo dunia").
    if mentah.count('data:') >= 2:
        hasil = _gabung_delta(mentah)
        if hasil:
            return hasil

    # ── (1) JSON utuh / (2) objek pertama via raw_decode ─────────────────
    kandidat = [mentah.strip()]
    # buang ekor SSE "data: [DONE]" (bisa nempel tanpa newline)
    bersih = mentah.strip()
    for tanda in ('data:', 'data ', '\ndata'):
        pos = bersih.find(tanda)
        if pos > 0:
            bersih = bersih[:pos].strip()
            break
    if bersih and bersih != kandidat[0]:
        kandidat.append(bersih)

    for teks_uji in kandidat:
        try:
            isi = _dari_objek(json.loads(teks_uji))
            if isi:
                return isi
        except Exception:
            pass
        awal = teks_uji.find('{')
        if awal >= 0:
            try:
                obj, _akhir = json.JSONDecoder().raw_decode(teks_uji[awal:])
                isi = _dari_objek(obj)
                if isi:
                    return isi
            except Exception:
                pass

    # ── (3) sisa: coba gabung delta sekali lagi ──────────────────────────
    return _gabung_delta(mentah)


def _sebab_kosong(mentah: str) -> str:
    """KENAPA jawaban kosong? — dibaca dari balasan, bukan ditebak.

    ⚠️ AKAR "Minta saran AI → HTTP 502" (Wulan, 21Okt26 — terukur):
      Model `cb/deepseek-v4.1-flash` punya `reasoning_content`: dia
      menulis PROSES BERPIKIR dulu, baru `content`. Kalau `max_tokens`
      habis dipakai berpikir, balasannya:

          {"finish_reason":"length","message":{"content":"","reasoning_content":"The user wants..."}}

      Terbukti: max_tokens=200 → content KOSONG; 800/3000 → terisi.
      Balasan tetap HTTP 200, jadi tanpa pemeriksaan ini user hanya
      melihat "AI menjawab tapi isinya kosong" — tanpa tahu sebabnya.

    Kembalian: kalimat SEBAB yang bisa dibaca user (bukan kode galat).
    """
    if not mentah or not mentah.strip():
        return 'AI tidak mengirim apa pun.'
    try:
        awal = mentah.find('{')
        if awal < 0:
            return 'AI mengirim jawaban yang tidak bisa dibaca.'
        obj, _ = json.JSONDecoder().raw_decode(mentah[awal:])
    except Exception:
        return 'AI mengirim jawaban yang tidak bisa dibaca.'

    for ch in (obj.get('choices') or []):
        alasan = str(ch.get('finish_reason') or '')
        pesan = ch.get('message') or {}
        ada_pikir = bool((pesan.get('reasoning_content') or '').strip())
        if alasan == 'length':
            if ada_pikir:
                return ('AI kehabisan jatah token saat menyusun jawaban '
                        '(model ini berpikir dulu sebelum menjawab), jadi '
                        'jawabannya tidak sempat ditulis. Coba lagi — kalau '
                        'terus begini, pakai mode manual.')
            return ('AI kehabisan jatah token sebelum menyelesaikan '
                    'jawaban. Coba lagi dengan permintaan lebih pendek, '
                    'atau pakai mode manual.')
        if alasan == 'content_filter':
            return ('AI menolak menjawab permintaan ini (penyaring isi). '
                    'Ubah sedikit kata kuncinya, atau pakai mode manual.')
    return 'AI menjawab tapi isinya kosong.'


#  BENTUK KELUARAN per jenis permintaan (permintaan Bos 21Okt26).
#  ⚠️ KENAPA PERLU (terukur dari keluhan Bos): hasil "Panduan Wawancara"
#  keluar sebagai Markdown datar — `# Panduan`, `## FOKUS 1:`, `---`,
#  `**INTERNAL**`, `- *Contoh jawaban:*`. Itu terjadi karena system
#  prompt LAMA tidak punya SATU kata pun soal format, jadi AI bebas
#  memakai Markdown. Panduan wawancara juga DIPAKAI DI LAPANGAN, jadi
#  rupanya harus bersih: angka + indentasi + tanda kutip.
#
#  Larangan Markdown GLOBAL (semua bentuk):
LARANGAN_MD = (
    'ATURAN WAJIB: JANGAN pakai Markdown sama sekali. Dilarang menulis '
    'tanda #, ##, ###, **, __, ---, ``` atau bullet dengan - / *. '
    'Jangan menyalin pertanyaan user menjadi judul. Tulis sebagai teks '
    'biasa yang rapi. Untuk penekanan gunakan kata, bukan tanda bintang.'
)

BENTUK = {
    #  Panduan wawancara: dibawa ke lapangan -> angka + indentasi + kutip.
    'panduan': (
        'SUSUNAN WAJIB untuk panduan wawancara (patuhi persis):\n'
        'Baris pertama: "Panduan Wawancara" lalu nama penelitian, satu baris.\n'
        'Baris kedua: satu kalimat pengantar praktis (durasi + suasana).\n'
        'Lalu untuk TIAP fokus penelitian:\n'
        '  "Fokus 1 — <nama fokus>" (tanpa tanda bintang, tanpa pagar)\n'
        '  Untuk informasi tiap kelompok informan, tulis satu baris pembuka '
        'berupa kalimat biasa, contoh: "Untuk informan internal, yang sudah '
        'biasa riset dulu sebelum membeli:"\n'
        '  Lalu pertanyaan bernomor 1, 2, 3 (bukan bullet). Setiap '
        'pertanyaan ditulis sebagai kalimat yang diucapkan apa adanya, '
        'diawali dan diakhiri tanda kutip.\n'
        '  Di bawah pertanyaan, dua baris pendalaman yang diberi indentasi '
        '4 spasi, ditandai "Kalau jawabannya singkat:" dan "Kalau masih '
        'datar:". Pedalaman juga berupa kalimat yang diucapkan, dalam '
        'tanda kutip.\n'
        'Bahasa: bahasa sehari-hari orang ngobrol, bukan bahasa buku. '
        'Sebut "kamu", bukan "Anda". Hindari kata "menggali", "aspek", '
        '"persepsi", "indikator" — ganti dengan kata yang dipakai orang '
        'sebenarnya, misalnya "cari tahu", "yang dilihat", "yang bikin yakin".'
    ),
    #  Koding: user menyalin kode ke kolom -> satu baris satu potongan.
    'koding': (
        'SUSUNAN WAJIB untuk usulan kode (patuhi persis):\n'
        'Satu baris per potongan, bentuknya: "Potongan N: kode"\n'
        'Kode = 2 sampai 4 kata, huruf biasa (bukan huruf besar semua), '
        'menggambarkan ISI potongan, bukan mengulang kalimatnya.\n'
        'JANGAN beri penjelasan, pengantar, atau penutup per potongan. '
        'Setelah daftar kode, boleh satu paragraf pendek (maksimal 3 '
        'kalimat) contoh cara memakai kode itu saat mengisi tabel.'
    ),
    #  Tafsir: contoh paragraf mengalir, bukan butir.
    'tafsir': (
        'SUSUNAN WAJIB untuk contoh tafsir (patuhi persis):\n'
        'Untuk TIAP tema tulis dua bagian: baris pertama "TEMA: <nama '
        'tema PERSIS seperti di pesan mahasiswa>", sesudahnya SATU '
        'paragraf mengalir 3 sampai 4 kalimat berisi tafsir tema itu.\n'
        'Antar tema beri SATU baris kosong. JANGAN beri pengantar, '
        'penutup, penomoran, atau daftar butir.\n'
        'Tafsir HANYA boleh memakai isi kutipan dan kode yang dikirim '
        'mahasiswa — dilarang menambah fakta, nama, angka, atau '
        'kejadian baru. Angka (jumlah kutipan/informan) yang disebut '
        'harus sama persis dengan data yang dikirim.\n'
        'Tema berstatus PERLU DIPERKUAT ditafsir hati-hati: nyatakan '
        'buktinya masih terbatas dan dari siapa saja sumbernya; tema '
        'KUAT boleh dinyatakan dengan yakin.\n'
        'Tiap paragraf mengaitkan tema itu dengan rumusan masalah di '
        'konteks. Bahasa mengalir seperti orang menjelaskan ke teman, '
        'bukan laporan kaku.'
    ),
    #  Triangulasi: bantu mahasiswa MEMBACA hasil hitungan otomatis —
    #  bukan vonis baru; status kuat/lemah tetap dari data.
    'triangulasi': (
        'SUSUNAN WAJIB untuk bantuan membaca hasil triangulasi (patuhi persis):\n'
        'Tulis 1-2 paragraf mengalir, bahasa sederhana. Sebut tema yang '
        'paling lemah buktinya dan kenapa (dari ringkasan yang diberikan), '
        'lalu beri saran konkret cara memperkuatnya: informan, teknik, '
        'atau sisi (internal/eksternal) apa yang perlu dicari.\n'
        'JANGAN mengubah status kuat/perlu diperkuat yang sudah diberikan '
        'data — tugasmu menjelaskan artinya, bukan menilai ulang.'
    ),
    #  SWOT faktor: tepat 4+4+4+4, satu baris satu faktor.
    'swot_faktor': (
        'SUSUNAN WAJIB untuk usulan faktor SWOT (patuhi persis):\n'
        'Empat blok berurutan dengan penanda huruf di awal baris: '
        '"S: <faktor>" lalu "W: <faktor>" lalu "O: <faktor>" lalu '
        '"T: <faktor>".\n'
        'Tepat 4 baris S, 4 baris W, 4 baris O, 4 baris T. Satu faktor '
        'satu baris, panjangnya maksimal 12 kata, SPESIFIK untuk objek di '
        'konteks (jangan yang berlaku umum untuk semua usaha).\n'
        'Jangan beri penjelasan apa pun di antara baris.'
    ),
    #  SWOT strategi: SO/WO/ST/WT masing-masing satu kalimat.
    'swot_strategi': (
        'SUSUNAN WAJIB untuk usulan strategi SWOT (patuhi persis):\n'
        'Empat baris berurutan: "SO: <satu kalimat strategi>" lalu '
        '"WO: ..." lalu "ST: ..." lalu "WT: ...".\n'
        'Tiap strategi SATU kalimat, maksimal 20 kata, menyebut hal konkret '
        'dari faktor yang sudah ada (jangan mengarang faktor baru).\n'
        'Jangan beri pengantar, penutup, atau penjelasan tambahan.'
    ),
    #  Kartu kutipan (Meja Kerja, 21Okt26): balasan DIBACA MESIN, bukan
    #  mata — aplikasi mengambil dua baris itu lalu mengisi kolom kartu.
    #  Kalau ada kata pengantar, tema jadi ikut kotor.
    'kartu': (
        'SUSUNAN WAJIB untuk satu kartu kutipan (patuhi persis):\n'
        'Balas TEPAT DUA BARIS, tanpa baris kosong, tanpa pengantar, '
        'tanpa penutup, tanpa penomoran, tanpa tanda kutip pembungkus:\n'
        'KODE: <2 sampai 4 kata>\n'
        'TEMA: <nama tema>\n'
        'Kode ditulis huruf biasa (bukan huruf besar semua), menggambarkan '
        'ISI kutipan. Tema WAJIB salah satu dari tema yang sudah dipakai '
        'bila ada yang cocok; hanya buat tema baru kalau benar-benar tidak '
        'ada yang pas.\n'
        'JANGAN menulis kalimat penjelasan apa pun sesudah dua baris itu.'
    ),
    #  Bacakan foto (22Okt26): foto dokumen/bukti dibaca model vision
    #  (pool "Vision — Images" 9router — terbukti di EduAi 27Sep26).
    'pertajam': (
        'SUSUNAN WAJIB untuk penilaian rumusan & fokus (patuhi persis):\n'
        'Baris pertama: "PENILAIAN: <1-2 kalimat — rumusan dan fokus '
        'mahasiswa ini sudah tajam atau masih umum, dan kenapa>".\n'
        'Baris kedua: "RUMUSAN: <satu kalimat PERNYATAAN — usulan '
        'rumusan yang dipertajam; BUKAN kalimat tanya>".\n'
        'Lalu baris "FOKUS:" dan 3 sampai 5 baris "- <satu fokus>", '
        'tiap fokus tajam dan bisa digali lewat wawancara, observasi, '
        'atau dokumen.\n'
        'Tanpa pengantar atau penutup lain. Tetap setia pada topik '
        'dan konteks mahasiswa — jangan mengganti objek penelitiannya.'
    ),
    'swot_bobot': (
        'SUSUNAN WAJIB untuk saran bobot & rating (patuhi persis, '
        'balasan ini DIBACA MESIN):\n'
        'Satu baris per faktor, urutan PERSIS seperti daftar yang '
        'dikirim mahasiswa, format:\n'
        '<KELOMPOK><NOMOR>: BOBOT <angka 0-1, desimal TITIK> RATING '
        '<1-4> | <alasan singkat>\n'
        'Contoh: S1: BOBOT 0.30 RATING 4 | paling menentukan bagi '
        'pelanggan\n'
        'Bobot gabungan S+W berjumlah kira-kira 1, begitu juga O+T. '
        'Rating: untuk S dan O, 4 = sangat kuat; untuk W dan T, '
        '1 = sangat parah, 4 = hampir tidak terasa.\n'
        'JANGAN beri pengantar, penutup, atau baris lain apa pun.'
    ),
    'gambaran': (
        'SUSUNAN WAJIB untuk draf gambaran umum & profil informan '
        '(patuhi persis):\n'
        'Tulis 2 sampai 3 paragraf mengalir (bukan butir): paragraf '
        'pertama gambaran umum objek penelitian dari konteks yang '
        'dikirim; paragraf berikutnya profil informan — jumlah, '
        'komposisi jenis (internal/eksternal), teknik pengumpulan '
        'datanya, dan sebaran kutipan per informan.\n'
        'Angka dan nama WAJIB persis seperti data yang dikirim. '
        'DILARANG mengarang fakta tentang objek (tempat, produk, '
        'sejarah) atau latar informan (umur, pekerjaan, pendidikan) '
        'yang tidak ada di data — bila suatu bagian belum ada '
        'datanya, tulis penanda [lengkapi: ...] di tempatnya.\n'
        'Bahasa laporan yang sopan dan mengalir, siap ditempel ke '
        'Bab 4 dan dikembangkan mahasiswa.'
    ),
    'pembahasan': (
        'SUSUNAN WAJIB untuk draf pembahasan (patuhi persis):\n'
        'Untuk TIAP tema tulis dua bagian: baris pertama "TEMA: '
        '<nama tema PERSIS seperti di pesan mahasiswa>", sesudahnya '
        'SATU paragraf mengalir 4 sampai 5 kalimat berisi draf '
        'pembahasan tema itu.\n'
        'Antar tema beri SATU baris kosong. JANGAN beri pengantar, '
        'penutup, penomoran, atau daftar butir.\n'
        'Isi tiap paragraf: nyatakan temuan tema itu (dari tafsir/'
        'data mahasiswa), kaitkan dengan teori yang DITEMPEL '
        'mahasiswa, lalu nilai — temuan ini SESUAI, MENAMBAH, atau '
        'BERBEDA dari teori itu — dan apa artinya.\n'
        'Teori HANYA dari tempelan mahasiswa: DILARANG menyebut nama '
        'ahli, teori, jurnal, atau tahun apa pun di luar tempelan '
        'itu. Bila mahasiswa tidak menempel teori, tulis penanda '
        '[teori di Bab II] di tempat yang membutuhkan teori.\n'
        'Tema berstatus PERLU DIPERKUAT dibahas hati-hati sebagai '
        'temuan awal. Dilarang mengarang fakta di luar data yang '
        'dikirim.'
    ),
    'kembangkan': (
        'SUSUNAN WAJIB untuk saran pengembangan tema (patuhi persis):\n'
        'Tulis 3 arah pengembangan. Tiap arah diawali baris "ARAH: '
        '<judul singkat arahnya>", lalu 2 sampai 3 kalimat isi: makna '
        'yang bisa diperdalam dari data seperti ini, dan contoh '
        'pertanyaan pendalaman (dalam tanda kutip) untuk informan '
        'berikutnya.\n'
        'Antar arah beri SATU baris kosong. JANGAN beri pengantar '
        'atau penutup.\n'
        'Hanya memakai data tema yang dikirim mahasiswa — dilarang '
        'mengarang kutipan, nama, angka, atau fakta baru. Sebut nama '
        'temanya persis seperti di pesan mahasiswa.'
    ),
    'swot_baca': (
        'SUSUNAN WAJIB untuk bacaan hasil SWOT (patuhi persis):\n'
        'Tulis paragraf mengalir (bukan butir-butir): (1) arti posisi '
        'kuadran bagi usaha ini, sebut skor IFAS/EFAS PERSIS seperti '
        'yang dikirim; (2) faktor penentu yang paling berpengaruh — '
        'sebut teks faktornya; (3) penilaian strategi mahasiswa: '
        'sudah cocok dengan kuadrannya atau belum, dan kenapa; '
        '(4) tutup dengan 2 sampai 3 prioritas tindakan paling '
        'penting.\n'
        'DILARANG mengubah atau mengarang angka dan faktor di luar '
        'yang dikirim. Bahasa sederhana untuk mahasiswa.'
    ),
    'foto': (
        'SUSUNAN WAJIB untuk menganalisa foto dokumen/bukti (patuhi persis):\n'
        'Pecah isi foto menjadi poin-poin: satu poin = satu kutipan yang '
        'berdiri sendiri (satu ulasan, satu pernyataan, satu angka/data).\n'
        'Tiap poin TEPAT tiga baris:\n'
        'KUTIPAN: <isi poin persis seperti tertulis di foto; bagian yang '
        'tidak terbaca tulis [tidak terbaca] — JANGAN mengarang isinya>\n'
        'KODE: <2 sampai 4 kata, huruf biasa, menggambarkan isi poin>\n'
        'TEMA: <nama tema poin ini>\n'
        'Antar poin beri SATU baris kosong. JANGAN beri pengantar, '
        'penutup, penomoran, atau penjelasan apa pun.\n'
        'Tema WAJIB salah satu dari tema yang sudah dipakai (daftarnya '
        'ada di pesan mahasiswa) bila ada yang cocok; buat tema baru '
        'hanya bila benar-benar tidak ada yang pas.\n'
        'Kalau foto BUKAN dokumen teks (foto suasana/tempat/kegiatan): '
        'buat CUKUP 1 poin — KUTIPAN berisi penjelasan singkat apa yang '
        'terlihat dan apa artinya untuk penelitian, KODE dan TEMA '
        'usulannya.'
    ),
}

SYS_DASAR = ('Kamu asisten penelitian kualitatif untuk mahasiswa S1 '
             'Manajemen Indonesia. Jawab Bahasa Indonesia sederhana, '
             'kalimat pendek, SELALU sertai contoh konkret yang mudah '
             'diikuti. Jangan bertele-tele.')


def _system_prompt(bentuk: str) -> str:
    """Rakit system prompt: dasar + larangan Markdown + susunan per bentuk."""
    bagian = [SYS_DASAR, LARANGAN_MD]
    susunan = BENTUK.get((bentuk or '').strip().lower())
    if susunan:
        bagian.append(susunan)
    else:
        #  Tanpa bentuk: tetap larang Markdown, minta teks mengalir.
        bagian.append('Tulis jawaban sebagai teks biasa yang mengalir. '
                      'Kalau perlu daftar, pakai nomor 1, 2, 3, bukan bullet.')
    return '\n\n'.join(bagian)


#  Jatah token untuk saran kualitatif. Model reasoning (mis.
#  cb/deepseek-v4.1-flash) memakai token untuk `reasoning_content` DULU;
#  800 terbukti bisa habis sebelum `content` ditulis → jawaban kosong.
#  2000 memberi ruang berpikir + menjawab (terukur 21Okt26: 2,2 dtk).
SARAN_MAX_TOKEN = int(os.environ.get('SARAN_MAX_TOKEN', '2000'))


@app.post('/api/kualitatif/saran')
async def kualitatif_saran(payload: dict):
    """Proksi saran AI untuk modul kualitatif (Wulan, 19Okt26).

    POLA SAMA DENGAN APLIKASI INI (judul.py / jatah.py):
      · saklar AI dihormati  -> kalau `ai_aktif()` mati, jawab 503 jujur
      · kunci API dari ENV   -> ROUTER9_API_KEY, TIDAK PERNAH ke browser
      · tanpa kunci          -> 503 jujur (mode manual tetap jalan)
      · 9router menolak UA Python-urllib -> pakai UA netral
      · respons 9router berekor SSE ("data: [DONE]") -> dibersihkan dulu

    ⚠️ KENAPA PARSER DIPERBAIKI (Wulan, 19Okt26):
      9router membalas SATU objek JSON lalu menempel `data: [DONE]` di
      ekornya — tanpa baris baru. Parser lama memakai rfind('}') yang
      mengenai penutup "[DONE]" sehingga JSON rusak -> SUKSES tapi isi
      KOSONG (bug senyap: user lihat kotak kosong, bukan pesan galat).
      Sekarang: buang ekor SSE dulu, lalu pakai JSONDecoder.raw_decode
      yang berhenti tepat di akhir objek pertama. Teruji 2.9 detik.
    """
    import json as _json
    import urllib.request as _url

    # ── 1. Hormati saklar AI aplikasi (sama seperti jalur judul) ──────────
    if not ai_aktif():
        return JSONResponse(
            {'boleh': False,
             'sebab': 'AI sedang dimatikan di aplikasi. Nyalakan saklar AI '
                      'dulu, atau pakai mode manual — hasilnya sama baiknya.'},
            status_code=503)

    # ── 2. Kunci dari environment (tidak pernah ke browser) ───────────────
    kunci = os.environ.get('ROUTER9_API_KEY', '').strip()
    if not kunci:
        return JSONResponse(
            {'boleh': False,
             'sebab': 'AI belum disambung (kunci API belum diisi di server). '
                      'Pakai mode manual — hasilnya sama baiknya.'},
            status_code=503)
    dasar = os.environ.get('ROUTER9_BASE',
                           'https://9router.bikinaja.id/v1').rstrip('/')
    model = os.environ.get('ROUTER9_MODEL', 'EduAi')

    prompt = str((payload or {}).get('prompt', ''))[:4000]
    if not prompt.strip():
        return JSONResponse({'boleh': False, 'sebab': 'Prompt kosong.'},
                            status_code=400)
    #  Bentuk keluaran diminta LAYAR (panduan/koding/tafsir/swot_*).
    bentuk = str((payload or {}).get('bentuk', '') or '').strip().lower()
    sys_prompt = _system_prompt(bentuk)

    #  Foto opsional (Bacakan Foto, 22Okt26): permintaan bergambar
    #  dialihkan 9router ke model vision. Sah hanya data URL JPG/PNG/WebP
    #  dengan plafon ±3,2 jt karakter base64 (≈2,4MB biner).
    gambar = (payload or {}).get('gambar')
    if gambar is not None:
        sah = (isinstance(gambar, str) and len(gambar) <= 3_200_000 and
               gambar.startswith(('data:image/jpeg;base64,',
                                  'data:image/png;base64,',
                                  'data:image/webp;base64,')))
        if not sah:
            return JSONResponse(
                {'boleh': False,
                 'sebab': 'Foto tidak sah — harus JPG/PNG/WebP dan tidak '
                          'lebih dari 2MB.'},
                status_code=400)
    isi_user = prompt
    if gambar:
        isi_user = [{'type': 'text', 'text': prompt},
                    {'type': 'image_url', 'image_url': {'url': gambar}}]

    tubuh = _json.dumps({
        'model': model, 'max_tokens': SARAN_MAX_TOKEN, 'temperature': 0.7,
        #  MATIKAN BERPIKIR (putusan Bos 21Okt26: "reasoning = false aja").
        #  Model reasoning (cb/deepseek-v4.1-flash) memakai token untuk
        #  `reasoning_content` DULU; kalau habis, `content` keluar KOSONG
        #  dengan finish_reason=length -> itulah akar "HTTP 502".
        #  Terukur 21Okt26: tanpa param jawaban bisa kosong, dengan param
        #  jawaban langsung terisi (~2 dtk).
        'enable_thinking': False,
        'messages': [
            {'role': 'system', 'content': sys_prompt},
            {'role': 'user', 'content': isi_user},
        ]}).encode()

    def _sekali():
        """Satu panggilan ke 9router -> (teks, mentah). Melempar bila gagal."""
        import http.client as _http
        req = _url.Request(dasar + '/chat/completions', data=tubuh, headers={
            'Authorization': 'Bearer ' + kunci,
            'Content-Type': 'application/json',
            # 9router menolak UA Python-urllib (403) — pakai UA netral
            'User-Agent': 'statistik-lab/1.0'})
        try:
            mentah = _url.urlopen(req, timeout=90).read().decode(
                'utf-8', 'replace')
        except _http.IncompleteRead as _ir:
            # 9router menutup stream SSE lebih awal — pakai yang terbaca
            mentah = _ir.partial.decode('utf-8', 'replace')
        return _teks_dari_balasan(mentah), mentah

    #  Percobaan 1. Kalau kosong karena `finish_reason=length` (model
    #  kehabisan token saat BERPIKIR — terukur 21Okt26), ulangi SEKALI
    #  dengan jatah token dua kali lipat sebelum menyerah. Percobaan
    #  ulang hanya untuk sebab ini, supaya galat jaringan tidak disembuhkan
    #  diam-diam (dan tidak menahan user menunggu sia-sia).
    try:
        teks, mentah = _sekali()
        if not teks:
            sebab = _sebab_kosong(mentah)
            if 'jatah token' in sebab:
                tubuh2 = _json.dumps({
                    'model': model, 'max_tokens': SARAN_MAX_TOKEN * 2,
                    'temperature': 0.7,
                    'enable_thinking': False,
                    'messages': _json.loads(tubuh.decode())['messages'],
                }).encode()
                asli, tubuh = tubuh, tubuh2
                try:
                    teks, mentah = _sekali()
                finally:
                    tubuh = asli
                if teks:
                    return {'boleh': True, 'saran': teks, 'model': model}
            return JSONResponse(
                {'boleh': False, 'sebab': sebab + ' Pakai mode manual kalau '
                                                  'masih gagal.'},
                status_code=502)
        return {'boleh': True, 'saran': teks, 'bentuk': bentuk,
                'model': model}
    except Exception as e:
        return JSONResponse(
            {'boleh': False, 'sebab': f'AI tidak menjawab ({e}). Coba lagi '
                                     'atau pakai mode manual.'},
            status_code=502)


# ═══ UNGGAH FOTO BUKTI KUALITATIF (permintaan Bos 22Okt26) ═══════════
#  Aturan Bos: HANYA gambar (JPG/PNG/WebP — SVG DILARANG), maks 2MB,
#  dikompresi, dan DIHAPUS setelah 3 hari. Proteksi berlapis:
#    · plafon ukuran dibaca terbatas (berkas raksasa ditolak di pintu)
#    · magic bytes dicek (bukan dari nama/ekstensi berkas)
#    · gambar WAJIB bisa di-decode Pillow, lalu DI-ENCODE ULANG dari
#      piksel menjadi JPEG bersih → script/macro/polyglot & EXIF musnah
#    · nama berkas acak dari server; folder data/foto BUKAN folder
#      statis & tidak pernah dieksekusi; sajian nosniff
#    · jatah unggah per IP (anti banjir tanpa login)
#  Folder: data/foto — di produksi ini VOLUME host (jalankan.sh me-mount
#  data/ ke /app/data), jadi foto selamat dari ganti kontainer dan hanya
#  gugur oleh umur 3 hari.
import re as _re
import secrets as _secrets
import time as _time

FOTO_DIR = Path(os.environ.get(
    'FOTO_DIR', Path(__file__).resolve().parent.parent / 'data' / 'foto'))
FOTO_MAKS = 2_000_000            # 2MB berkas asal (aturan Bos)
FOTO_UMUR = 3 * 24 * 3600        # detik — hapus setelah 3 hari
_FOTO_NAMA = _re.compile(r'^[A-Za-z0-9_-]{16,64}\.jpg$')
_jatah_unggah: dict = {}         # ip -> [cap waktu]


def _bersih_foto_lama():
    """Buang foto yang umurnya lewat 3 hari (jalan tiap unggahan)."""
    try:
        FOTO_DIR.mkdir(parents=True, exist_ok=True)
        kini = _time.time()
        for f in FOTO_DIR.iterdir():
            if f.is_file() and kini - f.stat().st_mtime > FOTO_UMUR:
                f.unlink(missing_ok=True)
    except Exception:
        pass


def _jatah_unggah_ok(ip: str) -> bool:
    kini = _time.time()
    daftar = [t for t in _jatah_unggah.get(ip, []) if kini - t < 3600]
    if len(daftar) >= 30:
        _jatah_unggah[ip] = daftar
        return False
    daftar.append(kini)
    _jatah_unggah[ip] = daftar
    return True


@app.post('/api/kualitatif/unggah-foto')
async def kualitatif_unggah_foto(request: Request,
                                 berkas: UploadFile = File(...)):
    ip = request.client.host if request.client else '?'
    if not _jatah_unggah_ok(ip):
        return JSONResponse(
            {'boleh': False,
             'sebab': 'Terlalu banyak unggahan dari jaringan ini dalam '
                      '1 jam terakhir. Coba lagi nanti.'},
            status_code=429)
    data = await berkas.read(FOTO_MAKS + 1)
    if len(data) > FOTO_MAKS:
        return JSONResponse(
            {'boleh': False,
             'sebab': 'Foto lebih dari 2MB — kecilkan dulu (screenshot '
                      'ulang atau turunkan kualitas kamera), lalu coba lagi.'},
            status_code=400)
    kepala = data[:12]
    jpg_png_webp = (kepala.startswith(b'\xff\xd8\xff') or
                    kepala.startswith(b'\x89PNG\r\n\x1a\n') or
                    (kepala[:4] == b'RIFF' and kepala[8:12] == b'WEBP'))
    if not jpg_png_webp:
        return JSONResponse(
            {'boleh': False,
             'sebab': 'Berkas ini bukan foto JPG, PNG, atau WebP — hanya '
                      'foto yang diterima.'},
            status_code=400)
    try:
        import io as _io
        from PIL import Image as _Image
        with _Image.open(_io.BytesIO(data)) as im:
            im.verify()
        with _Image.open(_io.BytesIO(data)) as im:
            im = im.convert('RGB')
            im.thumbnail((1600, 1600))
            buf = _io.BytesIO()
            im.save(buf, 'JPEG', quality=80)
        bersih = buf.getvalue()
    except Exception:
        return JSONResponse(
            {'boleh': False,
             'sebab': 'Foto rusak atau tidak bisa dibaca — coba foto lain.'},
            status_code=400)
    _bersih_foto_lama()
    nama = _secrets.token_urlsafe(24) + '.jpg'
    (FOTO_DIR / nama).write_bytes(bersih)
    return {'boleh': True, 'id': nama,
            'url': '/api/kualitatif/foto/' + nama, 'ukuran': len(bersih)}


@app.get('/api/kualitatif/foto/{nama}')
async def kualitatif_foto(nama: str):
    if not _FOTO_NAMA.match(nama):
        return JSONResponse({'boleh': False, 'sebab': 'Nama foto tidak sah.'},
                            status_code=404)
    f = FOTO_DIR / nama
    if not f.is_file():
        return JSONResponse(
            {'boleh': False,
             'sebab': 'Foto tidak ditemukan — mungkin sudah lewat 3 hari.'},
            status_code=404)
    return Response(f.read_bytes(), media_type='image/jpeg',
                    headers={'X-Content-Type-Options': 'nosniff',
                             'Cache-Control': 'private, max-age=3600'})


@app.delete('/api/kualitatif/foto/{nama}')
async def kualitatif_hapus_foto(nama: str):
    if not _FOTO_NAMA.match(nama):
        return JSONResponse({'boleh': False, 'sebab': 'Nama foto tidak sah.'},
                            status_code=404)
    (FOTO_DIR / nama).unlink(missing_ok=True)
    return {'boleh': True}


@app.post('/api/kualitatif/ekspor-qdpx')
async def kualitatif_ekspor_qdpx(payload: dict):
    """Ekspor REFI-QDA Project (.qdpx) — dibuka di NVivo/ATLAS.ti/MAXQDA.

    Data koding dikirim dari browser (localStorage); server merakit
    project.qde yang VALID terhadap XSD resmi REFI-QDA 1.0.
    (Wulan, 19Okt26)"""
    from fastapi.responses import Response
    from app.hitung.refi_qda import bangun_proyek
    payload = payload or {}
    try:
        data = bangun_proyek(payload.get('nama_proyek', 'Proyek statistik-lab'),
                             payload.get('segmen', []),
                             payload.get('informan', []))
    except ValueError as e:
        return JSONResponse({'boleh': False, 'sebab': str(e)}, status_code=400)
    except Exception as e:
        # ⚠️ Wulan 19Okt26: payload dari browser (localStorage) bentuknya tak
        #    dijamin. Dulu AttributeError/TypeError lolos jadi HTTP 500 mentah.
        #    Sekarang ditangkap -> 400 ramah, user tahu harus apa.
        return JSONResponse(
            {'boleh': False,
             'sebab': f'Data koding tidak bisa diekspor ({type(e).__name__}: '
                      f'{e}). Periksa kembali segmen & informanmu.'},
            status_code=400)
    nama = 'koding-statistik-lab.qdpx'
    return Response(data, media_type='application/octet-stream',
                    headers={'Content-Disposition':
                             'attachment; filename="%s"' % nama})


@app.post('/api/kualitatif/ekspor-qdc')
async def kualitatif_ekspor_qdc(payload: dict):
    """Ekspor REFI-QDA Codebook (.qdc) — codebook saja. (Wulan, 19Okt26)"""
    from fastapi.responses import Response
    from app.hitung.refi_qda import bangun_codebook
    payload = payload or {}
    try:
        data = bangun_codebook(payload.get('segmen', []))
    except ValueError as e:
        return JSONResponse({'boleh': False, 'sebab': str(e)}, status_code=400)
    return Response(data, media_type='application/xml',
                    headers={'Content-Disposition':
                             'attachment; filename="codebook-statistik-lab.qdc"'})


@app.post('/api/baca-judul')
async def api_baca_judul(payload: dict):
    """LAPIS 1: baca judul → usul model + ALASAN. TANPA AI (Rp 0, instan).

    ⚠️ MENGAPA TANPA AI DULU (ACC Bos 18Sep26, hybrid 3 lapis):
    Uji 42 judul membuktikan Lapis 1 benar 40/42 (95%), 0 salah tebak.
    Jadi 95% judul TIDAK PERLU memanggil AI sama sekali — ini yang menjaga
    token Bos. AI hanya dipanggil kalau Lapis 1 JUJUR bilang ragu.

    ⚠️ JATAH: dihitung per JUDUL BARU per hari (ACC Bos: 20/hari).
    Judul yang sama TIDAK dipotong (jawabannya disimpan di browser user).
    Kalau jatah habis → tetap dijawab Lapis 1, user TIDAK diblokir.

    ⚠️ TIDAK ADA PESAN GALAT di sini. Jatah penuh bukan kesalahan user.
    """
    from app.judul import baca, nama_awam, kode_model
    from app import jatah

    judul = (payload.get('judul') or '').strip()
    if not judul:
        return JSONResponse({'ok': False,
                             'pesan': 'Judulnya masih kosong.', })

    # ── 1. baca dengan kata kunci (selalu jalan, tidak butuh apa pun) ─────
    hasil = baca(judul)

    # ── 2. catat jatah (judul baru dipotong, judul sama tidak) ────────────
    keadaan = jatah.pakai(judul)

    # ── 3. putuskan apakah perlu AI (Lapis 2) ─────────────────────────────
    # Syarat: Lapis 1 ragu DAN jatah belum penuh DAN saklar AI hidup.
    perlu_ai = bool(hasil['butuh_ai']) and not keadaan['penuh'] and ai_aktif()
    if hasil['butuh_ai'] and keadaan['penuh']:
        hasil['alasan'] = (hasil['alasan'] +
                           ' Kamu bisa pilih sendiri di halaman berikutnya — '
                           'itu sama sahnya.')
    if hasil['butuh_ai'] and not ai_aktif():
        hasil['alasan'] = (hasil['alasan'] +
                           ' Pilih sendiri di halaman berikutnya juga tidak '
                           'masalah.')

    return JSONResponse({
        'ok': True,
        'model': hasil['model'],
        'nama': nama_awam(hasil['model']),
        'kode': kode_model(hasil['model']),
        'yakin': hasil['yakin'],
        'alasan': hasil['alasan'],
        'penanda': hasil['penanda'],
        'variabel': hasil['variabel'],
        'perlu_ai': perlu_ai,          # True = lanjut Lapis 2 (belum aktif)
        'jatah': {'terpakai': keadaan['terpakai'],
                  'batas': keadaan['batas'],
                  'sisa': keadaan['sisa']},
        'judul': judul,
    })


@app.get('/api/jatah-judul')
async def api_jatah_judul():
    """Keadaan jatah hari ini (dipakai halaman untuk menampilkan sisa)."""
    from app import jatah
    return JSONResponse(jatah.cek())


@app.post('/api/buat-data')
async def api_buat_data(payload: dict, request: Request):
    """Bangun data + ukur ulang hasilnya sendiri (lokal, tanpa AI)."""
    from fastapi import HTTPException
    from app.berkas_kerja import buat_data, simpan_terakhir, ke_csv, ke_xlsx
    try:
        d = buat_data(
            n=int(payload.get('n', 150)),
            x=int(payload.get('x', 3)),
            beta=[float(b) for b in payload.get('beta', [0.30, 0.22, 0.15])],
            skala=int(payload.get('skala', 5)),
            alpha=float(payload.get('alpha', 0.85)),
            mode=str(payload.get('mode', 'presisi')),
            nama_x=payload.get('nama_x') or None,
            # cara = cara MENGUJI Y, terpisah dari jumlah X (ACC Bos 18Sep26)
            cara=str(payload.get('cara', 'sederhana')),
            # jumlah butir PER VARIABEL + addon mode penelitian (29Nov26)
            item_per=payload.get('item_per'),
            addon=payload.get('addon'),
        )
    except Exception as e:                       # noqa: BLE001
        raise HTTPException(status_code=400, detail=f'Gagal membuat data: {e}')
    simpan_terakhir(d, sesi=getattr(request.state, 'sesi', None))
    d_kirim = {k: v for k, v in d.items() if k != 'data'}
    return JSONResponse(d_kirim)


@app.post('/api/buat-data/jalur')
async def api_buat_data_jalur(payload: dict, request: Request):
    """Bangun data MODEL JALUR (mediasi/moderasi) + ukur hasilnya sendiri.

    (Wulan, 19Okt26 — temuan audit 16Okt26: halaman ?model=mediasi|moderasi
    dulu hanya menampilkan UI regresi biasa. Sekarang membangun & mengukur
    struktur jalurnya sungguhan: kalibrasi_per_jalur + kaitan.py.)
    """
    from fastapi import HTTPException
    from app.berkas_kerja import buat_data_jalur, simpan_terakhir
    try:
        d = buat_data_jalur(
            model=str(payload.get('model', '')),
            n=int(payload.get('n', 150)),
            params=dict(payload.get('params') or {}),
            nama=dict(payload.get('nama') or {}),
            skala=int(payload.get('skala', 5)),
            alpha=float(payload.get('alpha', 0.85)),
            mode=str(payload.get('mode', 'presisi')),
            # jumlah butir PER KONSTRUK + addon mode penelitian (29Nov26)
            item_per=payload.get('item_per'),
            addon=payload.get('addon'),
        )
    except Exception as e:                       # noqa: BLE001
        raise HTTPException(status_code=400, detail=f'Gagal membuat data: {e}')
    simpan_terakhir(d, sesi=getattr(request.state, 'sesi', None))
    d_kirim = {k: v for k, v in d.items() if k != 'data'}
    return JSONResponse(d_kirim)


# ── MANOVA: BANDING KELOMPOK (ACC Bos 21Sep26: "Ok buka untuk manova") ────
# Pola yang sudah jalan sejak awal — MASUK + KELUAR:
#   /api/manova/buat  → mesin MEMBANGUN data berkelompok (+ kunci jawaban)
#   /api/manova/uji   → mesin MENGUJI & MENJELASKAN (Wilks, Pillai, …)
#
# ⚠️ R4 DIPATUHI: kolom kelompok TIDAK ditempelkan ke format data lama
#    yang dipakai 17 grup gerbang. Kelompok dibawa TERPISAH.
#
# ⚠️ PAGAR (Opsi A, ACC Bos): di luar beda 0,30–1,50 mesin TIDAK akurat
#    (terukur: beda 2,50 hanya 76% akurat) → DITOLAK dengan saran angka.
#    Pesan SELALU ramah (tidak pernah traceback).
@app.post('/api/manova/buat')
async def api_manova_buat(payload: dict):
    """Bangun data berkelompok untuk MANOVA + akui akurasinya sendiri."""
    from fastapi import HTTPException
    from app.hitung.kelompok import buat_data_kelompok, ukur_ulang
    try:
        d = buat_data_kelompok(
            n_per_kelompok=payload.get('n_per_kelompok', 60),
            nama_kelompok=payload.get('nama_kelompok') or None,
            nama_y=payload.get('nama_y') or None,
            beda=payload.get('beda') or None,
            skala=int(payload.get('skala', 5)),
            mode=str(payload.get('mode', 'presisi')),
            seed=payload.get('seed'),
            butir=int(payload.get('butir', 2)),
        )
    except ValueError as e:            # pesan pagar → ramah, bukan traceback
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:             # noqa: BLE001
        raise HTTPException(status_code=400,
                            detail=f'Gagal membuat data berkelompok: {e}')

    hasil = ukur_ulang(d)
    from numpy import asarray as _asarray          # impor lokal (main.py tanpa np)
    kirim = {kk: vv for kk, vv in d.items() if kk != 'Y'}
    kirim['kelompok'] = [str(q) for q in d['kelompok']]
    kirim['Y'] = d['Y'].tolist()
    # ⚠️ ndarray TIDAK bisa di-JSON-kan → ubah ke list (terukur: 500 error).
    kirim['beda_dipasang'] = _asarray(d['beda_dipasang']).tolist()
    kirim['beda_terbaca'] = _asarray(d['beda_terbaca']).tolist()
    for nm in ('skor', 'kolom'):
        kirim[nm] = {kk: (_asarray(vv).tolist()
                          if hasattr(vv, 'tolist') else vv)
                     for kk, vv in d[nm].items()}
    kirim['ukur'] = hasil
    return JSONResponse(kirim)


@app.post('/api/manova/uji')
async def api_manova_uji(payload: dict):
    """Uji MANOVA: Wilks/Pillai/Hotelling/Roy + F&p + ANOVA per-Y + asumsi."""
    from fastapi import HTTPException
    from app.hitung.manova import bisa_manova, hitung_manova
    try:
        Y = payload.get('Y')
        kel = payload.get('kelompok')
        nama_y = payload.get('nama_y') or None
        gate = bisa_manova(kel, nama_y or ['Y1', 'Y2'])
        if not gate['bisa']:
            raise HTTPException(status_code=400, detail=gate['sebab'])
        r = hitung_manova(Y, kel, nama_y)
    except HTTPException:
        raise
    except Exception as e:             # noqa: BLE001
        raise HTTPException(status_code=400, detail=f'Uji MANOVA gagal: {e}')
    if not r.get('boleh'):
        raise HTTPException(status_code=400, detail=r.get('sebab'))
    # matriks SSCP besar → tidak perlu dikirim ke halaman
    r.pop('sscp', None)
    return JSONResponse(r)


@app.get('/api/manova/batas')
async def api_manova_batas():
    """Batas beda yang AMAN — satu sumber, dibaca halaman & uji."""
    from app.hitung.kelompok import BEDA_MAKS, BEDA_MIN
    return JSONResponse({'min': BEDA_MIN, 'maks': BEDA_MAKS,
                         'catatan': ('Mesin akurat pada rentang ini. '
                                     'Di luar itu hasilnya meleset.')})


# ── DIAGNOSIS DATA: unggah → periksa → cara membetulkan (ACC Bos 19Sep26) ──
# Inilah ALAT yang Bos minta: user mengunggah data dari SPSS/SmartPLS,
# alat memeriksa syaratnya, bilang BENAR kalau benar dan SALAH kalau salah,
# lalu memberi panduan cara membetulkan.
#
# Pagar yang dipasang di sini:
#   · Ukuran maksimal 10 MB — DIPERIKSA DI SERVER, bukan cuma di JS
#     (pelajaran EduAi 15Sep26: batas yang hanya ada di JS bisa dilewati).
#   · Format diperiksa dari ISI berkas, bukan dari namanya saja.
#   · Pesan galat SELALU ramah (GagalBaca), tidak pernah traceback.
@app.post('/api/diagnosis/unggah')
async def api_diagnosis_unggah(berkas: UploadFile = File(...)):
    """Terima berkas → kembalikan daftar kolom + pratinjau.

    HANYA membaca. Perhitungan dijalankan di /api/diagnosis/periksa supaya
    user bisa MENUNJUK KOLOM dulu (keputusan Bos 2A), bukan ditebak mesin.
    """
    from fastapi import HTTPException
    from app.diagnosis import baca_berkas, GagalBaca, MAX_BYTE
    import pandas as pd

    isi = await berkas.read()
    if len(isi) > MAX_BYTE:
        raise HTTPException(status_code=413, detail=(
            f'Berkasnya {len(isi)/1_048_576:.1f} MB — melebihi batas '
            f'{MAX_BYTE/1_048_576:.0f} MB. Coba simpan sebagian data dulu ya.'))
    try:
        df, ket = baca_berkas(berkas.filename or 'data.csv', isi)
    except GagalBaca as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Simpan sementara supaya tidak perlu unggah dua kali. Kunci dari nama
    # berkas + ukuran — cukup untuk satu sesi pemakaian, tanpa basis data.
    from app.diagnosis import simpan_sementara
    kunci = simpan_sementara(df)

    kolom = [{'nama': str(c), 'kosong': int(df[c].isna().sum()),
              'jenis': ('angka' if pd.api.types.is_numeric_dtype(df[c])
                        else 'teks')} for c in df.columns]
    return JSONResponse({
        'kunci': kunci,
        'nama_berkas': berkas.filename,
        'n_baris': int(len(df)),
        'n_kolom': int(len(df.columns)),
        'kolom': kolom,
        'keterangan': ket,
        'pratinjau': df.head(5).astype(str).values.tolist(),
    })


@app.post('/api/diagnosis/periksa-peran')
async def api_diagnosis_periksa_peran(payload: dict):
    """PERIKSA PERAN KOLOM sebelum diproses (ACC Bos 21Sep26).

    ARAH BOS: "Sebelum proses tampilkan kondisi yang telah di parsing benar
    atau tidak? Kalau tidak minta beberapa hal untuk mhs verifikasi."

    payload:
      kunci : kunci dari /unggah
      peran : {'nama kolom': 'X1' | 'M1' | 'Z1' | 'Y1' | …}

    Kembalikan hasil periksa_peran() apa adanya — masalah (harus diperbaiki),
    tanya (boleh lanjut tapi dicek dulu), kelompok, ringkas.
    ⚠️ Fungsi ini TIDAK menghitung apa pun. Murni memeriksa.
    """
    from fastapi import HTTPException
    from app.diagnosis import ambil_sementara, periksa_peran

    df = ambil_sementara(payload.get('kunci', ''))
    if df is None:
        raise HTTPException(status_code=400, detail=(
            'Datanya sudah tidak ada di server (mungkin sesi terlalu lama). '
            'Coba unggah ulang ya — sekali klik saja.'))

    peran = payload.get('peran') or {}
    if not isinstance(peran, dict):
        raise HTTPException(status_code=400,
                            detail='Bentuk penandaan peran tidak dikenali.')
    return periksa_peran(list(df.columns), peran)


def _gabung_peran(df, payload: dict):
    """Terapkan PERAN: gabung kolom seperan jadi satu skor (ACC Bos 21Sep26).

    Mahasiswa menandai beberapa kolom sebagai peran SAMA (mis. X1 = 3
    pertanyaan). Kalau kolom itu dihitung satu per satu, mesin melihat
    'X1' sebagai 3 variabel terpisah — SALAH secara statistik.

    Dipakai untuk SPSS (peran X*→kolom_x, M*→kolom_m, Y*→kolom_y) dan PLS
    (peran X1/M1/Y1 → konstruk bernama peran). PLS tetap didahulukan lewat
    `konstruk` kalau halaman sudah mengirimnya — di sini hanya jalur PERAN.

    Kembalikan (df_baru, payload_baru). Kalau tidak ada peran, kembalikan
    apa adanya (halaman lama tetap jalan).
    """
    peran = payload.get('peran') or {}
    if not isinstance(peran, dict) or not peran:
        return df, payload

    from app.diagnosis import skor_konstruk

    tabel, _ = skor_konstruk(df, peran)
    if tabel.shape[1] == 0:
        return df, payload

    baru = dict(payload)
    peta_peran = sorted(tabel.columns)

    if str(payload.get('mode', 'spss')) == 'pls':
        # Nama konstruk = nama PERAN (X1, M1, Y1…), butirnya kolom asli
        # supaya α/AVE/CR tetap dihitung dari butir (bukan dari skor).
        peta_butir: dict[str, list[str]] = {}
        for kolom in df.columns:
            p = peran.get(kolom)
            if p:
                peta_butir.setdefault(p, []).append(kolom)
        baru['konstruk'] = peta_butir
        y_awal = str(payload.get('kolom_y_konstruk') or '')
        if y_awal in peta_butir:
            baru['kolom_y_konstruk'] = y_awal
        else:                       # kalau tidak cocok, ambil Y pertama
            y_peran = [p for p in peta_peran if p.startswith('Y')]
            if y_peran:
                baru['kolom_y_konstruk'] = y_peran[-1]
        return tabel, baru

    baru['kolom_x'] = [p for p in peta_peran if p.startswith('X')]
    baru['kolom_m'] = [p for p in peta_peran if p.startswith('M')]
    # ⚠️ Z (penguat) — DITAMBAHKAN 21Sep26. Sebelumnya baris ini HANYA
    # meneruskan X, M, Y → PERAN Z yang ditandai mahasiswa DIBUANG TOTAL
    # (terukur: halaman kirim Z1, hasil mesin hanya X1). Akibatnya kartu
    # "Moderasi" tidak memberi hasil moderasi apa pun. Ditemukan lewat uji
    # pintu produksi (unggah → Hasil), lihat TEMUAN_MEDIASI_MODERASI_21SEP2026.md.
    baru['kolom_z'] = [p for p in peta_peran if p.startswith('Z')]
    y_peran = [p for p in peta_peran if p.startswith('Y')]
    if y_peran:
        baru['kolom_y'] = y_peran[-1]
    return tabel, baru


def _hias_hasil(r: dict, mode: str) -> dict:
    """Tempelkan nasihat perbaikan + penanda mode ke hasil mesin.

    Dipakai BERSAMA oleh rute lama /api/diagnosis/periksa dan pintu
    jembatan /api/jembatan/hitung — satu sumber, supaya hasil kedua
    pintu untuk data yang sama tidak mungkin berbeda.
    """
    from app import nasihat

    # Tempelkan nasihat "cara membetulkan" untuk tiap masalah yang muncul.
    # WAJIB dari server: kalau ditaruh di JS, teksnya harus dijaga di dua
    # tempat (pelajaran EduAi 15Sep26 — batas/teks yang ditulis dua kali
    # membuat yang satu tak pernah tersentuh).
    kode_masalah = []
    if mode == 'pls':
        # ⚠️ KUNCI yang BENAR (dibaca dari mesin 19Sep26, bukan tebakan):
        #    per konstruk → 'lulus_muat' (bukan lulus_cl) · 'ave' · 'cr'
        #    tidak ada 'vif_inner_maks' → dihitung dari daftar 'vif_inner'
        #    'fornell' BELUM ADA di mesin → tidak bisa dinilai (jujur).
        for h in r.get('konstruk', []):
            if h.get('lulus_muat') is False:  kode_masalah.append('outer_loading')
            if h.get('lulus_ave') is False:   kode_masalah.append('ave')
            if h.get('lulus_cr') is False:    kode_masalah.append('cr')
        vif_i = [float(v['vif']) for v in (r.get('vif_inner') or [])
                 if isinstance(v.get('vif'), (int, float))]
        r['vif_inner_maks'] = max(vif_i) if vif_i else None
        if r['vif_inner_maks'] and r['vif_inner_maks'] > 5:
            kode_masalah.append('vif_inner')
        # Fornell-Larcker + HTMT — DIHITUNG 20Sep26 (dulu sengaja dikosongkan).
        # Mesin sudah mengirim `fornell` & `htmt` dari app/diagnosis.py.
        f_list = r.get('fornell') or []
        r['fornell'] = f_list
        r['fornell_ada_masalah'] = any(x.get('lulus') is False for x in f_list)
        if r['fornell_ada_masalah']:
            kode_masalah.append('fornell')

        h_list = r.get('htmt') or []
        r['htmt'] = h_list
        r['htmt_ada_masalah'] = any(
            x.get('lulus_ketat') is False for x in h_list)
        if r['htmt_ada_masalah']:
            kode_masalah.append('htmt')

        # Jujur: hanya yang BENAR-BENAR belum dihitung yang ditulis di sini.
        r['catatan_belum'] = []
    else:
        if r.get('normalitas', {}).get('lulus') is False:  kode_masalah.append('normalitas')
        if r.get('hetero', {}).get('lulus') is False:      kode_masalah.append('hetero')
        if r.get('vif_maks') and r['vif_maks'] > 10:       kode_masalah.append('vif')
        if r.get('linearitas', {}).get('lulus') is False:  kode_masalah.append('linearitas')
        if r.get('outlier', {}).get('n_y', 0) >= 3:        kode_masalah.append('outlier')
        if r.get('dw') is not None and not (1.5 <= r['dw'] <= 2.5):
            kode_masalah.append('dw')
    r['masalah'] = [{'kode': k, 'nasihat': nasihat.ambil(k, mode)}
                    for k in dict.fromkeys(kode_masalah)]
    r['nasihat_semua'] = {k: nasihat.ambil(k, mode)
                          for k in nasihat.daftar_kode(mode)}
    r['mode'] = mode
    # ── STATUS LAPORAN LAYAK OLAH (Boss 22Okt26) ────────────────────────
    # Laporan hanya terbit bila Zona 1 (uji syarat) bersih. Satu-satunya
    # catatan yang ditoleransi: 'dw' (autokorelasi pada data kuesioner
    # potong-lintang lazim tidak kritis) — tetap TERCETAK sebagai catatan,
    # tidak disembunyikan. Masalah lain apa pun → 'belum'.
    if not kode_masalah:
        r['status_laporan'] = 'layak'
    elif set(kode_masalah) <= {'dw'}:
        r['status_laporan'] = 'layak_catatan'
    else:
        r['status_laporan'] = 'belum'
    return r


@app.post('/api/diagnosis/periksa')
async def api_diagnosis_periksa(payload: dict):
    """Hitung syarat dari data yang sudah diunggah.

    payload:
      kunci     : kunci dari /unggah
      mode      : 'spss' | 'pls'
      kolom_x   : [nama kolom X…]     (SPSS)
      kolom_y   : nama kolom Y        (SPSS)
      kolom_m   : [nama kolom M…]     (SPSS, opsional)
      konstruk  : {nama: [butir…]}    (PLS)
      kolom_y_konstruk : nama konstruk endogen (PLS)
      missing   : 'buang' | 'rata'    cara menangani sel kosong
    """
    from fastapi import HTTPException
    from app.diagnosis import ambil_sementara, periksa_spss, periksa_pls, GagalBaca
    from app import nasihat

    df = ambil_sementara(payload.get('kunci', ''))
    if df is None:
        raise HTTPException(status_code=400, detail=(
            'Datanya sudah tidak ada di server (mungkin sesi terlalu lama). '
            'Coba unggah ulang ya — sekali klik saja.'))

    mode = str(payload.get('mode', 'spss'))

    # ── PERAN → SKOR KONSTRUK (ACC Bos 21Sep26) ──────────────────────────
    # Beberapa kolom bisa satu peran (X1 = 3 pertanyaan). Digabung jadi SATU
    # skor sebelum dihitung — kalau tidak, mesin melihat 3 variabel, padahal
    # statistiknya satu. Aturan jawaban kosong = Opsi B (rata-rata terjawab
    # × jumlah item) — lihat app/diagnosis.py skor_konstruk().
    df, payload = _gabung_peran(df, payload)

    # ⚠️ AKAR 19Sep26: `buang_kosong` menerima 'baris'/'rata', BUKAN
    # 'buang'/'rata'. Wulan mula-mula MENEBAK nama parameter dan nilainya
    # tanpa membaca tanda tangan fungsinya → HTTP 500 (TypeError). Penerjemahan
    # dari bahasa tampilan → bahasa mesin dilakukan DI SINI, satu tempat.
    # ATURAN: sebelum memanggil fungsi, BACA tanda tangannya (grep "^def").
    missing = str(payload.get('missing', 'buang'))
    buang_kosong = 'rata' if missing == 'rata' else 'baris'

    # ── PENGECUALIAN OUTLIER (Boss 22Okt26) ─────────────────────────────
    # Mahasiswa boleh menandai baris menyimpang untuk dikeluarkan dari
    # pemeriksaan (dengan alasan tertulis di halaman). Nomor baris =
    # nomor urut baris di berkas yang diunggah (baris data, tanpa kepala).
    # Baris dikeluarkan SEBELUM mesin berjalan, dan nomor-nomor yang mesin
    # kembalikan (outlier, bedah) diterjemahkan kembali ke nomor berkas —
    # jadi nomor yang dilihat mahasiswa TIDAK bergeser antar-pemeriksaan.
    peta_sisa = None          # posisi mesin -> nomor baris berkas
    dikeluarkan: list[int] = []
    pakai2: list[str] = []
    if mode != 'pls':
        try:
            import pandas as _pd
            pakai2 = ((payload.get('kolom_x') or [])
                      + (payload.get('kolom_m') or [])
                      + [str(payload.get('kolom_y') or '')])
            ang = df[pakai2].apply(_pd.to_numeric, errors='coerce')
            if buang_kosong == 'baris':
                selamat = [i + 1 for i in range(len(df))
                           if not ang.iloc[i].isna().any()]
            else:
                selamat = list(range(1, len(df) + 1))
            mau = set()
            for b in (payload.get('buang_baris') or []):
                try:
                    mau.add(int(b))
                except (TypeError, ValueError):
                    pass
            dikeluarkan = sorted(b for b in mau if b in selamat)
            if dikeluarkan:
                df = df.drop(index=[df.index[b - 1] for b in dikeluarkan])
            peta_sisa = [b for b in selamat if b not in dikeluarkan]
        except Exception:                                        # noqa: BLE001
            peta_sisa = None
    try:
        if mode == 'pls':
            # ⚠️ periksa_pls TIDAK punya parameter buang_kosong — jangan kirim.
            r = periksa_pls(df, payload.get('konstruk') or {},
                            str(payload.get('kolom_y_konstruk') or ''))
        else:
            r = periksa_spss(df, payload.get('kolom_x') or [],
                             str(payload.get('kolom_y') or ''),
                             kolom_m=payload.get('kolom_m') or [],
                             kolom_z=payload.get('kolom_z') or [],
                             bentuk_mediasi=payload.get('bentuk_mediasi'),
                             buang_kosong=buang_kosong)
    except GagalBaca as e:
        raise HTTPException(status_code=400, detail=str(e))

    r = _hias_hasil(r, mode)

    # ── TERJEMAHAN NOMOR + SIDIK JARI (Boss 22Okt26) ────────────────────
    import hashlib

    def _sidik(kolom, bingkai):
        mentah = ','.join(kolom) + '\n' + '\n'.join(
            ';'.join('%.10g' % v for v in baris)
            for baris in bingkai.to_numpy(dtype=float))
        return hashlib.sha256(mentah.encode()).hexdigest()[:16]

    if mode != 'pls':
        if peta_sisa:
            def _petakan(daftar):
                return [peta_sisa[j - 1] for j in (daftar or [])
                        if isinstance(j, int) and 1 <= j <= len(peta_sisa)]
            if isinstance(r.get('outlier'), dict):
                r['outlier']['sisa'] = _petakan(r['outlier'].get('sisa'))
                r['outlier']['y'] = _petakan(r['outlier'].get('y'))
            _bo = (r.get('bedah') or {}).get('outlier')
            if isinstance(_bo, dict):
                _bo['baris'] = _petakan(_bo.get('baris'))
        r['pengecualian'] = {'baris': dikeluarkan, 'jumlah': len(dikeluarkan)}
        try:
            import pandas as _pd
            ang2 = df[pakai2].apply(_pd.to_numeric, errors='coerce')
            ang2 = (ang2.dropna() if buang_kosong == 'baris'
                    else ang2.fillna(ang2.mean(numeric_only=True)))
            r['sidik_jari'] = _sidik(pakai2, ang2) if len(ang2) else None
        except Exception:                                        # noqa: BLE001
            r['sidik_jari'] = None
    else:
        r['pengecualian'] = {'baris': [], 'jumlah': 0}
        try:
            import pandas as _pd
            kolom_pls = [c for dftar in (payload.get('konstruk') or {}).values()
                         for c in dftar if c in df.columns]
            angp = df[kolom_pls].apply(_pd.to_numeric, errors='coerce').dropna()
            r['sidik_jari'] = _sidik(kolom_pls, angp) if len(angp) else None
        except Exception:                                        # noqa: BLE001
            r['sidik_jari'] = None

    return JSONResponse(r)


# ── PLS-SEM ARTIKEL (X → M → Y) — backend produksi artikel (Boss 30Nov26) ──
# Satu endpoint untuk ketiga artikel Boss (modelnya sama: X 6 butir →
# M 6 butir → Y 5 butir, H1-H4, bootstrap 5000). Mesinnya di
# app/diagnosis.py periksa_pls_artikel() — porting setia skrip Artikel 3.
# Yang GENERIK hanya nama kolom (blocks); modelnya tetap X → M → Y.
@app.post('/api/pls/artikel')
async def api_pls_artikel(berkas: UploadFile = File(...),
                          blocks: str = Form(...),
                          seed: str | None = Form(None)):
    """Hitung PLS-SEM artikel dari berkas CSV + blocks JSON.

    blocks: {"X": ["KD1", ...], "M": ["BO1", ...], "Y": ["IO1", ...]}
    seed  : opsional, bawaan 20261126 (sama dengan skrip Artikel 3).
    """
    from fastapi import HTTPException
    from app.diagnosis import baca_berkas, periksa_pls_artikel, GagalBaca, MAX_BYTE
    import json as _json

    isi = await berkas.read()
    if len(isi) > MAX_BYTE:
        raise HTTPException(status_code=413, detail=(
            f'Berkasnya {len(isi)/1_048_576:.1f} MB — melebihi batas '
            f'{MAX_BYTE/1_048_576:.0f} MB. Coba simpan sebagian data dulu ya.'))
    try:
        blok = _json.loads(blocks)
    except Exception:                                          # noqa: BLE001
        raise HTTPException(status_code=400, detail=(
            'Isi blocks tidak bisa dibaca sebagai JSON. Contoh yang benar: '
            '{"X": ["KD1", "KD2"], "M": ["BO1", "BO2"], '
            '"Y": ["IO1", "IO2"]}.'))
    try:
        benih = int(seed) if seed not in (None, '') else 20261126
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=(
            'Seed harus angka. Kosongkan saja kalau tidak yakin — '
            'bawaannya 20261126.'))
    try:
        df, _ket = baca_berkas(berkas.filename or 'data.csv', isi)
        hasil = periksa_pls_artikel(df, blok, seed=benih)
    except GagalBaca as e:
        raise HTTPException(status_code=400, detail=str(e))
    return JSONResponse(hasil)


@app.get('/api/unduh')
async def api_unduh(request: Request, bentuk: str = 'csv',
                    untuk: str = 'spss', pemisah: str = ','):
    """Unduh data siap impor.

    untuk   : 'spss' → nama PANJANG ('Kualitas_Produk_1')  ← bawaan, aman
              'pls'  → kode PENDEK  ('KP1')                ← konvensi SmartPLS
    pemisah : ',' atau ';' (Excel Indonesia sering perlu ';')

    ⚠️ BAWAAN 'spss' SENGAJA dipilih supaya tautan lama tidak berubah
    perilaku — mahasiswa yang sudah menyimpan tautan tidak kaget.
    """
    from fastapi import HTTPException
    from fastapi.responses import Response
    from app.berkas_kerja import ambil_terakhir, ke_csv, ke_xlsx
    d = ambil_terakhir(sesi=getattr(request.state, 'sesi', None))
    if not d:
        raise HTTPException(status_code=404, detail='Belum ada data. Buat dulu.')

    # Pagar nilai — jangan percaya masukan dari alamat URL.
    untuk = untuk if untuk in ('spss', 'pls') else 'spss'
    pemisah = pemisah if pemisah in (',', ';') else ','
    tanda = 'pls' if untuk == 'pls' else 'spss'

    if bentuk == 'xlsx':
        isi = ke_xlsx(d, untuk=untuk)
        return Response(
            isi, media_type=(
                'application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.sheet'),
            headers={'Content-Disposition':
                     f'attachment; filename="data_{tanda}.xlsx"'})
    isi = ke_csv(d, untuk=untuk, pemisah=pemisah)
    return Response(isi, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition':
                             f'attachment; filename="data_{tanda}.csv"'})


# ── JEMBATAN EduAi (pintu tanpa sesi, Opsi B) — app/jembatan.py ──
from app.jembatan import buat_router as _buat_router_jembatan
app.include_router(_buat_router_jembatan(_gabung_peran, _hias_hasil))


@app.get('/health')
async def health():
    return {'status': 'ok', 'ai_aktif': ai_aktif()}
