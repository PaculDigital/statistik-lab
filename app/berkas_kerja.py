"""
Jembatan web → mesin hitung.

Aturan:
  - Hitungan LOKAL (numpy/scipy) — tanpa AI, gratis, instan.
  - Ukur ulang hasilnya sendiri, laporkan selisihnya JUJUR.
  - Nilai LULUS/GAGAL dari EXIT CODE / angka, bukan dari tebakan.
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

import numpy as np
from scipy import stats

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent))
sys.path.insert(0, str(BASE))

from app.hitung.kalibrasi_jalur import kalibrasi_per_jalur  # noqa: E402
from app.hitung.berurutan import bangun_dari_spek  # noqa: E402

# ── ambang signifikansi (dua sisi) ──────────────────────────────────────
AMBANG = [(0.001, 'pita-hijau', 'Sangat signifikan'),
          (0.05,  'pita-hijau', 'Signifikan'),
          (0.10,  'pita-amber', 'Marginal')]

# ── BATAS TOTAL β untuk S3 BERGANDA-BERANTAI (ACC Bos 18Sep26, Opsi C) ──
# 🚨 SATU SUMBER. Batas yang sama dipakai di tiga tempat dan WAJIB sinkron:
#    (1) pagar di buat_data()  — menolak setelan di luar batas,
#    (2) keterangan di halaman /buat-data — memberi tahu user SEBELUM kena,
#    (3) gerbang_s3.py — menguji batas ini.
# ⚠️ PELAJARAN EduAi 15Sep26 (batas MAXMB ditulis di JS & server): kalau
#    angka bisnis ditulis di dua tempat, tempat pertama memblokir → tempat
#    kedua TAK PERNAH tersentuh → gerbang mustahil kejadian. Karena itu
#    halaman mengambil angka ini DARI SERVER (main.py), bukan hardcode di JS.
#
# DASAR ANGKA (terukur 18Sep26, rantai 0,55, n=400, toleransi 0,03):
#   total β ≤ 1,20 → LULUS di semua jumlah X 2..8
#   total β ≥ 1,30 → PECAH (galat 0,03 → 0,10)
# Diambil 1,20 karena itu batas TERKETAT (kasus 3 X & 4 X); 8 X masih
# selamat sampai 1,50 tapi sengaja tidak dipakai supaya aman semua bentuk.
BATAS_BETA_RANTAI = 1.20


def kelas_p(p: float) -> tuple[str, str]:
    for batas, kelas, label in AMBANG:
        if p < batas:
            return kelas, label
    return 'pita-merah', 'Tidak signifikan'


def _angka_id(v, d=3):
    """Angka tampil gaya Indonesia: koma desimal (30Nov26).

    HANYA untuk kalimat/ket siap-tampil di hasil. Nilai kosong/NaN
    tampil '-' (tanda hubung). Jangan dipakai untuk angka yang dihitung
    lagi di Python (payload JSON tetap angka biasa).
    """
    try:
        n = float(v)
    except (TypeError, ValueError):
        return '-'
    if n != n:
        return '-'
    return f'{n:.{d}f}'.replace('.', ',')


def _vonis_r2(r2):
    """Vonis kekuatan R², ambang Chin (1998) untuk PLS-SEM (1Des26,
    langkah 5). Satu tempat saja, supaya mudah diganti (mis. ambang
    Hair 0,25/0,50/0,75) bila Boss minta. Dipakai di kalimat/ket
    siap-tampil saja; payload JSON tetap angka biasa. R² hilang/
    tidak berhingga/negatif -> '' (tanpa vonis).
    """
    try:
        n = float(r2)
    except (TypeError, ValueError):
        return ''
    if n != n or n < 0:
        return ''
    if n < 0.33:
        return 'lemah'
    if n < 0.67:
        return 'sedang'
    return 'kuat'


def _p_id(p):
    """Nilai p tampil beserta pembandingnya: '< 0,001' atau '= 0,0001'.

    Dipakai sebagai `p {_p_id(p)}` sehingga kalimatnya terbaca
    "p < 0,001" atau "p = 0,0001". Nilai p tidak pernah persis nol,
    jadi "p = 0,0000" tidak pernah tampil.
    """
    try:
        n = float(p)
    except (TypeError, ValueError):
        return '= -'
    if n != n:
        return '= -'
    if n < 0.001:
        return '< 0,001'
    return '= ' + _angka_id(n, 4)


def _rapikan_kalimat_hasil(d):
    """Rapikan kalimat/ket TAMPIL di hasil jalur ke koma Indonesia (30Nov26).

    Kalimat dari app/hitung/kaitan.py (TERKUNCI, tidak boleh diubah)
    masih memakai titik desimal dan bisa menulis "p = 0.0000". Fungsi
    ini TIDAK menyentuh kaitan.py: ia hanya merapikan salinan kalimat
    yang sudah diterima berkas_kerja.py, di tempat, sebelum dikirim ke
    halaman. Angka di payload (b, p, CI) tetap angka biasa, tidak diubah.
    """
    import re as _re
    if isinstance(d, dict):
        for k, v in d.items():
            if k in ('kalimat', 'ket') and isinstance(v, str):
                t = _re.sub(r'(\d+)\.(\d+)', r'\1,\2', v)
                t = t.replace('p = 0,0000', 'p < 0,001').replace('p=0,0000', 'p < 0,001')
                d[k] = t
            else:
                _rapikan_kalimat_hasil(v)
    elif isinstance(d, list):
        for v in d:
            _rapikan_kalimat_hasil(v)


def _skor_item(data: dict, nama: str) -> np.ndarray:
    """Skor konstruk = rata-rata item VALID (-1 = sel kosong, diabaikan).

    (Wulan, 19Okt26 — bug uji Boss) VERSI LAMA menjumlah MENTAH termasuk
    -1: satu sel kosong menurunkan skor seenaknya (FATAL untuk produk
    X×Z). Versi ini SAMA dengan skor_item() di kalibrasi_jalur.py —
    satu cara mengukur di hulu (kalibrasi) dan hilir (tampilan).
    Catatan: rata-rata vs jumlah tidak mengubah apa pun setelah
    standardisasi (cara SPSS/PLS membaca beta)."""
    it = np.asarray(data['item'][nama], dtype=float)
    it = np.where(it < 0, np.nan, it)
    with np.errstate(invalid='ignore'):
        return np.nanmean(it, axis=1)


def _regresi_terstandar(X, y):
    """Regresi terstandardisasi cara SPSS: baku dulu, lalu OLS."""
    Xz = (X - X.mean(0)) / X.std(0, ddof=1)
    yz = (y - y.mean()) / y.std(ddof=1)
    A = np.column_stack([Xz, np.ones(len(yz))])
    b = np.linalg.lstsq(A, yz, rcond=None)[0]
    resid = yz - A @ b
    dof = len(yz) - A.shape[1]
    s2 = float(np.sum(resid ** 2) / max(1, dof))
    se = np.sqrt(np.diag(s2 * np.linalg.inv(A.T @ A)))
    t = b / np.where(se > 0, se, np.nan)
    p = 2 * (1 - stats.t.cdf(np.abs(t), dof))
    r2 = 1 - float(np.sum(resid ** 2) / np.sum((yz - yz.mean()) ** 2))
    return b[:X.shape[1]], t[:X.shape[1]], p[:X.shape[1]], r2


def uji_f(X, y) -> dict:
    """UJI F + TABEL ANOVA — pengaruh SEMUA X secara BERSAMA-SAMA (simultan).

    ── KENAPA FUNGSI INI ADA (ACC Bos 21Sep26, Langkah 2) ──────────────────
    Statistik baku: SATU regresi berganda menghasilkan DUA uji.
      · uji t  → PARSIAL  (tiap X sendiri-sendiri)   ← SUDAH ADA
      · uji F  → SIMULTAN (semua X bersama-sama)     ← INI YANG DITAMBAH
    Sebelum ini mesin hanya punya R² — bisa bilang "45% keragaman dijelaskan"
    tapi TIDAK BISA bilang "semua X secara simultan berpengaruh" (p-value).
    Mahasiswa melihat tabel ANOVA di SPSS tapi tidak ada padanannya di sini.

    ── ANGKA YANG DIKEMBALIKAN (sama seperti tabel ANOVA SPSS) ─────────────
      sumber · ss (Sum of Squares) · df · ms (Mean Square) · F · p · r2
    Baris: 'Regresi' (SSR) · 'Residu' (SSE) · 'Total' (SST).

    ── BUKTI RUMUS (terukur 21Sep26, /tmp/ukur_uji_f.py) ───────────────────
    F = (R²/k) ÷ ((1−R²)/(n−k−1))  COCOK PERSIS dengan F dari SSR/MS_residu
    (beda 0,0000000000 pada 3 kasus: berganda 3X, sederhana 1X, berantai 3X).
    ⇒ Dua jalan menghitung (dari R² vs dari tabel ANOVA) menghasilkan angka
      yang SAMA — jadi tidak ada rumus yang dikarang.

    X = matriks skor prediktor (2D), y = skor Y (1D).
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float).ravel()
    if X.ndim == 1:
        X = X.reshape(-1, 1)
    n, k = X.shape

    # dof habis → uji F tidak bisa dihitung (jujur, bukan angka palsu)
    if n <= k + 1:
        return {'bisa': False, 'sebab': f'n={n} terlalu kecil untuk k={k}',
                'n': int(n), 'k': int(k), 'tabel': []}

    Xz = (X - X.mean(0)) / X.std(0, ddof=1)
    yz = (y - y.mean()) / y.std(ddof=1)
    A = np.column_stack([Xz, np.ones(n)])
    b = np.linalg.lstsq(A, yz, rcond=None)[0]
    resid = yz - A @ b

    sst = float(np.sum((yz - yz.mean()) ** 2))
    sse = float(np.sum(resid ** 2))
    ssr = sst - sse
    df_reg, df_res, df_tot = k, n - k - 1, n - 1

    ms_reg = ssr / df_reg if df_reg else float('nan')
    ms_res = sse / df_res if df_res else float('nan')
    F = ms_reg / ms_res if ms_res and ms_res > 0 else float('nan')
    p = float(1 - stats.f.cdf(F, df_reg, df_res)) if np.isfinite(F) else float('nan')
    r2 = ssr / sst if sst > 0 else 0.0

    kelas, label = kelas_p(p)

    tabel = [
        {'sumber': 'Regresi', 'ss': ssr, 'df': df_reg, 'ms': ms_reg,
         'F': F, 'p': p},
        {'sumber': 'Residu', 'ss': sse, 'df': df_res, 'ms': ms_res,
         'F': None, 'p': None},
        {'sumber': 'Total', 'ss': sst, 'df': df_tot, 'ms': None,
         'F': None, 'p': None},
    ]

    v_r2 = _vonis_r2(r2)
    return {'bisa': True, 'n': int(n), 'k': int(k),
            'ss_regresi': ssr, 'ss_residu': sse, 'ss_total': sst,
            'df_regresi': df_reg, 'df_residu': df_res, 'df_total': df_tot,
            'ms_regresi': ms_reg, 'ms_residu': ms_res,
            'F': float(F), 'p': p, 'r2': float(r2),
            'kelas': kelas, 'label': label,
            # kalimat siap-pakai untuk mahasiswa — HANGAT, tidak menakutkan
            'kalimat': (
                f'Secara bersama-sama, {k} variabel ini {"berpengaruh" if p < 0.05 else "tidak berpengaruh"} '
                f'terhadap Y (F={_angka_id(F)}; p {_p_id(p)}; R²={_angka_id(r2)}).'
                + (f' Kekuatan R² {v_r2} (menurut Chin, 1998).' if v_r2 else '')),
            'tabel': tabel}


def _uji_f_persamaan(df, persamaan):
    """Uji F simultan TIAP persamaan jalur (1Des26, langkah 4).

    Dipakai _hasil_umum (8 varian) + jalur Tunggal/berjenjang-1X yang
    hasilnya TIDAK punya 'persamaan' (kaitan.mediasi(_berjenjang)
    TERKUNCI, jadi entrinya dirakit di pemanggil, bukan di sana).

    df = skor konstruk TERSTANDARDISASI (cara SPSS); persamaan =
    [{'target': 'M1', 'pred': ['X'],
      'interaksi': [{'x': 'X', 'z': 'Z'}]}, ...].
    Baris dibersihkan atas GABUNGAN semua kolom yang dipakai (cara
    jalur_umum._siapkan) supaya n tiap persamaan SAMA dengan n yang
    dipakai R²-nya. F dihitung ulang dari matriks lewat uji_f(),
    bukan dari R², supaya F dan R² berasal dari hitungan yang sama.
    Kembalikan {target: {'f': F, 'p': p, 'r2': R², 'n': n, 'k': k,
    'bisa': True}} (atau {'bisa': False, 'sebab': ...} bila tak bisa).
    """
    import pandas as pd
    butuh = set()
    for p in persamaan or []:
        butuh.add(p['target'])
        butuh.update(p.get('pred', []))
        for it in p.get('interaksi', []) or []:
            butuh.update([it['x'], it['z']])
    kol_butuh = [c for c in sorted(butuh) if c in df.columns]
    d = df[kol_butuh].apply(pd.to_numeric, errors='coerce').dropna()
    n_bersih = len(d)
    keluar = {}
    for p in persamaan or []:
        t = p['target']
        kolom = [c for c in p.get('pred', [])]
        interaksi = list(p.get('interaksi', []) or [])
        if t not in d.columns or any(c not in d.columns for c in kolom) \
                or any(it['x'] not in d.columns or it['z'] not in d.columns
                       for it in interaksi):
            keluar[t] = {'bisa': False,
                         'sebab': 'kolom persamaan tidak lengkap',
                         'n': int(n_bersih), 'k': 0}
            continue
        mat = [d[c].to_numpy(float) for c in kolom]
        for it in interaksi:
            mat.append(d[it['x']].to_numpy(float)
                       * d[it['z']].to_numpy(float))
        X = np.column_stack(mat) if mat else np.zeros((n_bersih, 0))
        r = uji_f(X, d[t].to_numpy(float))
        if r.get('bisa'):
            keluar[t] = {'f': float(r['F']), 'p': float(r['p']),
                         'r2': float(r['r2']), 'n': int(r['n']),
                         'k': int(r['k']), 'bisa': True}
        else:
            keluar[t] = {'bisa': False, 'sebab': r.get('sebab', ''),
                         'n': int(r.get('n', n_bersih)),
                         'k': int(r.get('k', 0))}
    return keluar


# ═══════════════════════════════════════════════════════════════════════
# JUMLAH BUTIR PER VARIABEL + MODE PENELITIAN / ADDON (29Nov26)
#
# REKONSTRUKSI dari perilaku produksi yang terukur lewat probe curl
# (kode server produksi TIDAK ADA di repo mana pun — agen Bos dulu deploy
# tanpa push; yang ada hanya HTML live + respons API-nya):
#   • item_per DIHORMATI server: jalur mediasi {x:6, m:6, y:5} → 17 kolom
#     X1–X6, M1–M6, Y1–Y5; klasik {X1:6, Y:5} → 11 kolom. Kosong = 3.
#   • addon {mode, demografi, reverse_pct, outlier_pct, quality_gate}:
#     demografi HANYA menerima nilai checkbox halaman — 'usia', 'gender',
#     'pendidikan', 'pekerjaan' (huruf kecil); 'Usia'/'Jenis Kelamin' DITOLAK
#     → _addon_demografi [] (misteri probe 29Nov26: TERJAWAB — nilainya
#     salah, bukan servernya rusak). Balasan memakai LABEL kapital.
#   • reverse = skala+1−nilai pada butir terpilih (terukur dari CSV unduhan:
#     2→4, 4→2, 3→3 pada skala 5); outlier = baris diganti jawaban acak.
#   • YANG DITAMPILKAN (koefisien + pratinjau) dihitung dari data BERSIH —
#     terukur: reverse 30% maupun outlier 100% TIDAK mengubah 'bersama'
#     (0,5002745121207308 sama persis) maupun pratinjau. Yang KOTOR hanya
#     data unduhan + quality gate (α X −19,139 pada probe jalur).
#   • Quality gate = α Cronbach tiap konstruk (batas ≥ 0,70) + Shapiro-Wilk
#     butir pertama konstruk pertama (batas p > 0,05). TIDAK ADA gate VIF
#     walau panel halaman menyebutnya — yang direplikasi hanya gate nyata.
#   • PERBAIKAN atas produksi: unduhan produksi 500 saat demografi aktif
#     (kolom string masuk ke _baris yang memaksa int). Di sini demografi
#     disimpan TERPISAH (data['demografi']) dan _baris menanganinya —
#     unduhan tetap jalan. Pratinjau juga dibuat SEJAJAR dengan kolom
#     (produksi: kolom 13 vs pratinjau 11 — tidak sejajar).
# ═══════════════════════════════════════════════════════════════════════

# Kolom demografi baku (19Des26, perintah Bos): dipilih dari dropdown,
# bisa ditambah/dikurangi, kategori rentang realistis, sebaran berbobot
# (tidak rata). Kunci lama 'gender' tetap diterima sebagai alias.
# format: kunci -> (label tampil, [kategori], [bobot sebaran])
_DEMO_BAKU = {
    'jenis_kelamin': ('Jenis Kelamin',
                      ['Laki-laki', 'Perempuan'], [0.52, 0.48]),
    'usia': ('Usia',
             ['Di bawah 25 tahun', '25-34 tahun', '35-44 tahun',
              '45-54 tahun', '55 tahun ke atas'],
             [0.12, 0.34, 0.30, 0.16, 0.08]),
    'pendidikan': ('Pendidikan Terakhir',
                   ['SD atau sederajat', 'SMP atau sederajat',
                    'SMA atau sederajat', 'Diploma', 'Sarjana',
                    'Pascasarjana'],
                   [0.06, 0.14, 0.38, 0.12, 0.24, 0.06]),
    'pekerjaan': ('Pekerjaan',
                  ['Pelajar/Mahasiswa', 'Karyawan Swasta', 'Pegawai Negeri',
                   'Wiraswasta', 'Ibu Rumah Tangga', 'Lainnya'],
                  [0.18, 0.34, 0.10, 0.22, 0.10, 0.06]),
    'jenis_usaha': ('Jenis Usaha',
                    ['Kuliner', 'Fesyen', 'Kerajinan', 'Ritel', 'Jasa',
                     'Manufaktur Ringan', 'Lainnya'],
                    [0.34, 0.16, 0.08, 0.18, 0.14, 0.04, 0.06]),
    'lama_usaha': ('Lama Usaha',
                   ['Kurang dari 1 tahun', '1-3 tahun', '4-6 tahun',
                    '7-10 tahun', 'Lebih dari 10 tahun'],
                   [0.14, 0.34, 0.26, 0.15, 0.11]),
    'jumlah_karyawan': ('Jumlah Karyawan',
                        ['1-4 orang', '5-9 orang', '10-19 orang',
                         '20-49 orang', '50 orang ke atas'],
                        [0.46, 0.28, 0.15, 0.08, 0.03]),
    'omzet': ('Omzet per Bulan',
              ['Kurang dari Rp10 juta', 'Rp10-25 juta', 'Rp25-50 juta',
               'Rp50-100 juta', 'Rp100 juta ke atas'],
              [0.45, 0.30, 0.15, 0.07, 0.03]),
    'kecamatan': ('Kecamatan',
                  ['Bekasi Utara', 'Bekasi Timur', 'Bekasi Selatan',
                   'Bekasi Barat', 'Pondok Gede', 'Jatiasih',
                   'Bantargebang', 'Mustikajaya', 'Rawalumbu',
                   'Pondok Melati', 'Medansatria', 'Jatisampurna'],
                  [0.14, 0.12, 0.11, 0.11, 0.09, 0.08,
                   0.05, 0.07, 0.08, 0.05, 0.06, 0.04]),
    'kanal_digital': ('Kanal Digital',
                      ['Media Sosial', 'Marketplace', 'WhatsApp Business',
                       'Aplikasi Pesan Antar', 'Situs Web',
                       'Belum Memakai Kanal Digital'],
                      [0.34, 0.20, 0.22, 0.10, 0.05, 0.09]),
}
_DEMO_ALIAS = {'gender': 'jenis_kelamin'}
_DEMO_LABEL = {k: v[0] for k, v in _DEMO_BAKU.items()}
_DEMO_LABEL['gender'] = _DEMO_BAKU['jenis_kelamin'][0]
_DEMO_MAKS_KOLOM = 15
_DEMO_MAKS_KHUSUS = 5


def _demo_bersih_teks(v, maks):
    """Teks nama/kategori kolom khusus: rapikan, batasi, buang penanda
    berbahaya untuk berkas unduhan (koma, titik koma, baris baru, kutip)."""
    t = ' '.join(str(v or '').split())
    for c in ',;\n\r"\'=<>{}':
        t = t.replace(c, ' ')
    t = ' '.join(t.split())
    return t[:maks].strip()


def _demo_khusus(addon):
    """Kolom demografi khusus tema dari klien -> [(label, [kategori])].

    Bentuk kiriman: addon['demografi_khusus'] =
    [{'nama': 'Lama Mengajar', 'kategori': ['Kurang 1 tahun', ...]}].
    Nama wajib unik dan tidak menabrak label baku/kolom data, kategori
    minimal 2, dibatasi jumlah dan panjangnya."""
    mentah = addon.get('demografi_khusus') or []
    if not isinstance(mentah, list):
        return []
    label_baku = {v[0].lower() for v in _DEMO_BAKU.values()}
    hasil, terlihat = [], set()
    for entri in mentah[:_DEMO_MAKS_KHUSUS]:
        if not isinstance(entri, dict):
            continue
        nama = _demo_bersih_teks(entri.get('nama'), 40)
        if not nama or nama.lower() in label_baku or nama.lower() in terlihat:
            continue
        kat_mentah = entri.get('kategori') or []
        if isinstance(kat_mentah, str):
            kat_mentah = kat_mentah.split(',')
        if not isinstance(kat_mentah, list):
            continue
        kategori, kat_terlihat = [], set()
        for k in kat_mentah[:12]:
            kk = _demo_bersih_teks(k, 60)
            if kk and kk.lower() not in kat_terlihat:
                kategori.append(kk)
                kat_terlihat.add(kk.lower())
        if len(kategori) < 2:
            continue
        hasil.append((nama, kategori))
        terlihat.add(nama.lower())
    return hasil
# kunci jalur dari klien (huruf kecil) -> kode konstruk mesin
_KUNCI_JALUR = {'x': 'X', 'm': 'M', 'm1': 'M1', 'm2': 'M2',
                'z': 'Z', 'z1': 'Z1', 'z2': 'Z2', 'y': 'Y'}
_BUTIR_BAKU = 3


def _normalisasi_item_per(item_per, kunci, baku=_BUTIR_BAKU):
    """item_per mentah (dari JSON) -> {kode_konstruk: jumlah_butir}.

    0 / kosong / bukan angka / di luar 2–15 = pakai baku (3). Kunci
    dicocokkan tanpa peduli huruf besar-kecil ('x' == 'X').
    """
    src = item_per if isinstance(item_per, dict) else {}
    peta = {str(k).lower(): v for k, v in src.items()}
    hasil = {}
    for k in kunci:
        try:
            v = int(peta.get(str(k).lower()))
        except (TypeError, ValueError):
            v = 0
        hasil[k] = v if 2 <= v <= 15 else baku
    return hasil


def _x_jalur(item_per):
    """Daftar X AKTIF + jumlah butirnya untuk model jalur mediasi (30Nov26).

    Klien LAMA kirim {'x': n} -> satu X, kode 'X' (perilaku lama persis).
    Klien BARU kirim {'x1': n1, 'x2': n2, ...} -> X yang nilainya != 0.
    0 = tidak dipakai; kosong (None) = default 3; bukan angka = default 3.
    Satu X saja -> kodenya 'X' (kolom X1..Xn seperti dulu); >1 X -> kode
    'X1'..'X8' SESUAI NOMORNYA (tidak dinomori ulang: X2=0 lalu X3 aktif
    -> X3 tetap 'X3', X2 tidak muncul).

    Kembali: (daftar_kode, {kode: jumlah_mentah_atau_None}).
    Jumlah mentah None diserahkan ke _normalisasi_item_per (jadi baku 3).
    """
    mentah = item_per if isinstance(item_per, dict) else {}
    kunci_baru = [f'x{i}' for i in range(1, 9)]
    if any(k in mentah for k in kunci_baru):
        aktif = []
        for i in range(1, 9):
            k = f'x{i}'
            if k not in mentah:
                continue
            v = mentah[k]
            if v is None:
                aktif.append((f'X{i}', None))
                continue
            try:
                v = int(v)
            except (TypeError, ValueError):
                aktif.append((f'X{i}', None))
                continue
            if v == 0:
                continue
            aktif.append((f'X{i}', v))
        if not aktif:
            raise ValueError('X wajib punya pertanyaan '
                             '(isi 2–15, atau kosongkan untuk default 3).')
        if len(aktif) == 1 and aktif[0][0] == 'X1':
            return ['X'], {'X': aktif[0][1]}
        return [k for k, _ in aktif], dict(aktif)
    v = mentah.get('x')
    try:
        v = int(v) if v is not None else None
    except (TypeError, ValueError):
        v = None
    return ['X'], {'X': v}


def _angka_jalur(v, baku=0.0):
    """float(v) dijepit -0,90..0,90; bukan angka/NaN -> baku."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return baku
    if v != v:  # NaN
        return baku
    return max(-0.90, min(0.90, v))


def _target_per_x(params, kunci, baku, xs):
    """Target koefisien PER X (30Nov26): kunci+'1'..kunci+'k' bila ada,
    jatuh ke kunci bersama bila tidak — klien lama (satu nilai untuk
    semua X) tetap jalan. xs = kode X (['X'] atau ['X1', 'X2', ...]).
    Kembali: {kode_X: nilai}."""
    bersama = _angka_jalur(params.get(kunci), baku)
    return {k: _angka_jalur(params.get(f'{kunci}{i}'), bersama)
            for i, k in enumerate(xs, start=1)}


def _cronbach_alpha(mat) -> float:
    """Alpha Cronbach dari matriks item (baris=responden, kolom=butir)."""
    mat = np.asarray(mat, dtype=float)
    if mat.ndim != 2 or mat.shape[1] < 2 or mat.shape[0] < 3:
        return 0.0
    k = mat.shape[1]
    var_total = float(np.var(mat.sum(axis=1), ddof=1))
    if var_total <= 0:
        return 0.0
    var_item = float(np.sum(np.var(mat, axis=0, ddof=1)))
    return float(k / (k - 1) * (1 - var_item / var_total))


def _terapkan_addon(d, addon, skala, seed):
    """Terapkan addon mode penelitian ke hasil yang SUDAH jadi (in-place).

    Dipanggil SETELAH koefisien + pratinjau dihitung dari data bersih —
    jadi yang tampil di layar tetap angka target yang diminta user,
    sedangkan data yang DIUNDUH (d['data']) menjadi realistis: ada kolom
    demografi, sebagian butir di-reverse-code, sebagian responden outlier.
    Quality gate dihitung dari data KOTOR itu (sesuai probe produksi).
    """
    if not isinstance(addon, dict):
        return
    mode = str(addon.get('mode') or '').strip() or 'disertasi'
    n = int(d.get('n') or 0)
    data = d.get('data') or {}
    item = data.get('item') or {}
    if n <= 0 or not item:
        return
    rng = np.random.default_rng((seed or 7) + 777)

    # ── 1. kolom demografi baku (dropdown) + khusus tema (19Des26) ────
    # Satu baris demografi per responden, jumlah persis n, sebaran
    # berbobot realistis. Berlaku semua mode termasuk Skripsi/Tesis.
    diminta = addon.get('demografi') or []
    if not isinstance(diminta, list):
        diminta = []
    terpilih = []  # (label, kategori, bobot)
    for v in diminta:
        kunci = _DEMO_ALIAS.get(v, v) if isinstance(v, str) else None
        baku = _DEMO_BAKU.get(kunci) if kunci else None
        if baku and baku[0] not in [t[0] for t in terpilih]:
            terpilih.append(baku)
    for nama, kategori in _demo_khusus(addon):
        if nama in [t[0] for t in terpilih]:
            continue
        # Sebaran khusus tema: menurun landai, tidak rata semua.
        bobot = [0.82 ** i for i in range(len(kategori))]
        terpilih.append((nama, kategori, bobot))
    terpilih = terpilih[:_DEMO_MAKS_KOLOM]
    label_demo = [t[0] for t in terpilih]
    profil_demo = {}
    if label_demo:
        demo_kolom = {}
        for label, kategori, bobot in terpilih:
            p = np.asarray(bobot, dtype=float)
            p = p / p.sum()
            nilai = rng.choice(kategori, size=n, p=p).tolist()
            demo_kolom[label] = nilai
            profil_demo[label] = [
                {'kategori': kat,
                 'jumlah': int(nilai.count(kat)),
                 'persen': round(100.0 * nilai.count(kat) / n, 1)}
                for kat in kategori]
        data['demografi'] = demo_kolom
        d['kolom'] = label_demo + list(d.get('kolom') or [])
        d['pratinjau'] = [[demo_kolom[lb][i] for lb in label_demo] + baris
                          for i, baris in enumerate(d.get('pratinjau') or [])]
        d['kolom_pls'] = _header_pls({'kolom': d['kolom'],
                                      'nama_x': d.get('nama_x') or [],
                                      'kode_x': d.get('kode_x') or []})
    d['_addon_demografi_profil'] = profil_demo

    # ── 2. reverse-code: sebagian butir dibalik (skala+1−nilai) ────────
    try:
        pct_rev = int(addon.get('reverse_pct') or 0)
    except (TypeError, ValueError):
        pct_rev = 0
    pct_rev = max(0, min(100, pct_rev))
    semua_kolom = [(nm, j, f'{nm}{j + 1}')
                   for nm, mat in item.items()
                   for j in range(mat.shape[1])]
    rev_cols = None
    if pct_rev > 0 and semua_kolom:
        k = int(round(pct_rev / 100 * len(semua_kolom)))
        k = max(1, min(len(semua_kolom), k))
        rev_cols = []
        for idx in rng.choice(len(semua_kolom), size=k, replace=False):
            nm, j, nama = semua_kolom[int(idx)]
            item[nm][:, j] = (int(skala) + 1) - item[nm][:, j]
            rev_cols.append(nama)
    d['_reverse_cols'] = rev_cols

    # ── 3. outlier: sebagian responden diganti jawaban acak ───────────
    try:
        pct_out = int(addon.get('outlier_pct') or 0)
    except (TypeError, ValueError):
        pct_out = 0
    pct_out = max(0, min(100, pct_out))
    out_idx = None
    if pct_out > 0:
        k = max(1, min(n, int(round(pct_out / 100 * n))))
        out_idx = sorted(int(i) for i in
                         rng.choice(n, size=k, replace=False))
        for i in out_idx:
            for mat in item.values():
                mat[i, :] = rng.integers(1, int(skala) + 1,
                                         size=mat.shape[1])
    d['_outlier_idx'] = out_idx

    # ── 4. penanda addon (persis nama kunci produksi) ─────────────────
    d['_addon_mode'] = mode
    d['_addon_demografi'] = label_demo
    if addon.get('quality_gate'):
        gates = []
        for nm, mat in item.items():
            a = _cronbach_alpha(mat)
            ok = a >= 0.70
            gates.append({'test': f'Cronbach α ({nm})',
                          'nilai': round(float(a), 4), 'batas': '≥ 0.70',
                          'lulus': bool(ok), 'status': '✅' if ok else '❌'})
        nama_awal, mat_awal = next(iter(item.items()))
        try:
            p = float(stats.shapiro(mat_awal[:, 0]).pvalue)
        except Exception:                              # noqa: BLE001
            p = 1.0
        ok = p > 0.05
        gates.append({'test': f'Shapiro-Wilk ({nama_awal}1)',
                      'nilai': round(p, 4), 'batas': 'p > 0.05',
                      'lulus': bool(ok), 'status': '✅' if ok else '❌'})
        d['_quality_gate'] = {'gates': gates,
                              'semua_lulus': bool(all(g['lulus']
                                                      for g in gates))}
    else:
        d['_quality_gate'] = None


def buat_data(n: int, x: int, beta: list[float], skala: int = 5,
              alpha: float = 0.85, mode: str = 'presisi',
              seed: int | None = None,
              nama_x: list[str] | None = None,
              cara: str = 'sederhana',
              item_per=None, addon=None) -> dict:
    """Bangun data + ukur ulang HASILNYA SENDIRI (jujur).

    nama_x = nama variabel dari user (mis. ['Tingkat Edukasi', 'Motivasi']).
             Dipakai untuk label hasil & nama kolom berkas unduhan.
             Kalau kosong → kembali ke X1, X2, ...

    cara = CARA MENGUJI Y — ini TERPISAH dari jumlah X (ACC Bos 18Sep26):
      'sederhana' → tiap X diuji SENDIRI-SENDIRI ke Y. 3 X = 3 uji terpisah.
                    Contoh: X1→Y, lalu X2→Y, lalu X3→Y.
      'berganda'  → semua X diuji BERSAMA-SAMA ke Y. 3 X = 1 uji.
                    Contoh: X1+X2+X3→Y (satu tabel, tiga baris).
      'keduanya'  → hitung dua-duanya supaya murid bisa MEMBANDINGKAN.

    ⚠️ JEBAKAN YANG DITUTUP (18Sep26): dulu LABEL halaman mengunci
       "1 X = sederhana, banyak X = berganda". Itu SALAH — jumlah X tidak
       menentukan cara menguji. Datanya SAMA, yang beda cara menghitungnya.
    """
    n = max(30, min(2000, int(n)))
    x = max(1, min(8, int(x)))
    # Pagar mode hasil (29Nov26): nilai di luar ketiganya dulu KeyError di
    # mode_label -> 400 tanpa penjelasan (kejadian: kartu mode penelitian
    # sempat mengirim 'disertasi' sebagai mode hasil).
    mode = mode if mode in ('presisi', 'natural', 'presisi_variasi') else 'presisi'
    cara = cara if cara in ('sederhana', 'berganda', 'keduanya',
                            'berantai') else 'sederhana'
    if x == 1:
        # 1 prediktor: sederhana & berganda menghasilkan angka yang SAMA
        # (rumusnya identik), jadi jangan bingungkan user dengan dua pilihan.
        # 'berantai' pun tak mungkin: tidak ada X lain untuk dirantai.
        cara = 'sederhana'
    beta = [float(b) for b in beta[:x]]
    while len(beta) < x:
        beta.append(0.15)

    # ── PAGAR KELAYAKAN (18Sep26) ────────────────────────────────────────
    # 🚨 AKAR CACAT YANG DITUTUP: pagar ini SUDAH ADA (app/hitung/kelayakan.py,
    # ditulis 17Sep26) tapi TIDAK PERNAH DIPANGGIL dari sini. Akibatnya
    # setelan mustahil tetap diproses → kalibrasi BERAYUN, berhenti di
    # putaran terakhir → koefisien MELESET JAUH tanpa penjelasan.
    #
    # ⚠️ PAGAR INI TIDAK DIPAKAI untuk cara='berantai'. Sebab TERUKUR
    #   18Sep26: pagar menghitung R² dengan asumsi X saling BEBAS. Pada
    #   model berantai, X TERHUBUNG (X1→X2→X3) sehingga rumusnya tidak
    #   berlaku. Terukur: 8 X β=0,20 → pagar bilang R²=1,55 (menolak),
    #   padahal mesin NYATA berhasil (galat 0,0080). Pagar yang menolak
    #   hal yang nyatanya bisa = pagar SALAH, bukan mesin yang salah.
    #
    # ── BATAS RANTAI (ACC Bos 18Sep26, Opsi C) ──────────────────────────
    # Untuk cara='berantai', batasnya BUKAN jumlah X, melainkan TOTAL β.
    # PETA TERUKUR (rantai 0,55, n=400, toleransi 0,03):
    #   total β  0,6  0,8  1,0  1,2 | 1,3  1,4  1,5  1,6
    #   3 X      ok   ok   ok   X  | X
    #   4 X      ok   ok   ok   ok | X    X    X    X
    #   5 X      ok   ok   ok   ok | X    X    X    X
    #   6 X      ok   ok   ok   ok | X    X    X    X
    #   7 X      ok   ok   ok   ok | ok   ok   X    X
    #   8 X      ok   ok   ok   ok | ok   ok   ok   X
    # Batas AMAN: total β ≤ 1,20 (semua jumlah X 2..8 LULUS).
    # Di ≥1,30 pecah; di 8 X masih selamat sampai 1,5 — jadi batas 1,2
    # SENGAJA diambil dari kasus TERKETAT (3 X & 4 X) supaya aman semua.
    _BATAS_TOTAL_BETA = BATAS_BETA_RANTAI
    if cara == 'berantai' and sum(abs(b) for b in beta) > _BATAS_TOTAL_BETA:
        raise ValueError(
            f'Total pengaruh yang diminta {sum(abs(b) for b in beta):.2f} '
            f'melebihi batas aman {_BATAS_TOTAL_BETA:.2f} untuk model '
            f'berganda-berantai. Mohon kecilkan koefisien tiap X '
            f'(mis. {_BATAS_TOTAL_BETA / x:.2f} per variabel).')

    try:
        from app.hitung.kelayakan import periksa_setelan
        _beta_map = {f'X{i+1}': beta[i] for i in range(x)}
        _layak = periksa_setelan(_beta_map, korelasi_x=0.2, n_resp=n)
    except Exception:                              # noqa: BLE001
        _layak = {'layak': True, 'pesan': [], 'tingkat': 'aman'}
    if not _layak.get('layak', True) and cara != 'berantai':
        raise ValueError(
            'Setelan koefisien ini tidak bisa dicapai — ' +
            ' '.join(_layak.get('pesan', [])[:2]))

    # kolom internal HARUS tetap X1..X8 (mesin mengenali nama itu);
    # nama ramah-user disimpan terpisah untuk TAMPILAN dan BERKAS.
    kode_x = [f'X{i+1}' for i in range(x)]
    label_x = []
    for i in range(x):
        nm = (nama_x[i].strip() if nama_x and i < len(nama_x) and nama_x[i] else '')
        label_x.append(nm or kode_x[i])

    # jumlah butir PER VARIABEL (29Nov26): kunci yang tak disebut = 3.
    ip_butir = _normalisasi_item_per(item_per, kode_x + ['Y'])

    # ═══════════════════════════════════════════════════════════════════════
    # CATATAN: 'jalur' dibangun di dalam _bangun() karena bisa dibangun DUA
    # KALI (sekali normal + sekali dengan target terkoreksi).
    #
    # MASALAH TERUKUR (18Sep26): kalau cara='sederhana', mesin tetap
    # mengkalibrasi agar koefisien BERSAMA persis setelan. Akibatnya koefisien
    # TERPISAH meleset 0,083 (diminta 0,35 → terbaca 0,414), padahal itu yang
    # dilihat user pada cara sederhana.
    #
    # SEBAB: kalibrasi menyetel bobot pada jalur X→Y BERSAMA. Karena antar-X
    # saling berkorelasi, koefisien sederhana SELALU lebih besar dari koefisien
    # berganda (b_sederhana = b_berganda + bagian yang tumpang tindih).
    #
    # SOLUSI PALING SEDERHANA (tanpa mesin baru): KOREKSI TARGET.
    #   1. Bangun sekali dengan target β (cara lama).
    #   2. UKUR koefisien sederhana & berganda yang benar-benar keluar.
    #   3. Hitung RATIO sederhana/berganda yang terjadi.
    #   4. Bangun ULANG dengan target β÷ratio → hasil sederhana jadi pas.
    # Satu putaran ulang saja; tidak mengubah mesin kalibrasi yang terbukti.
    # ═══════════════════════════════════════════════════════════════════════

    # toleransi mengikuti mode
    if mode == 'natural':
        tol, putaran = 0.40, 1
    elif mode == 'presisi_variasi':
        tol, putaran = 0.02, 40
    else:
        tol, putaran = 0.02, 40

    seed_pakai = seed if seed is not None else 7

    # ── KEKUATAN RANTAI antar-X (S3, ACC Bos 18Sep26) ───────────────────
    # 0,55 dipilih karena: (a) cukup kuat supaya hubungan antar-X TERLIHAT
    # di data (korelasi nyata, bukan kebetulan), (b) tidak terlalu kuat
    # sehingga masih di bawah ambang multikolinearitas yang bikin VIF
    # bermasalah (VIF bawaan ~1,4 → jauh di bawah batas 10).
    # Angka ini BUKAN tarif bisnis, hanya derajat hubungan antar-X.
    ranta = [0.55] * max(0, x - 1)

    def _bangun(target_beta, seed_ini):
        """Bangun data sekali, kembalikan (keluaran, S, terpisah, bersama).

        ── S3 BERGANDA-BERANTAI (ACC Bos 18Sep26) ──────────────────────
        Kalau cara='berantai', jalur yang dikirim ke mesin BUKAN sekadar
        semua-X→Y. Ada DUA proses:
          (1) BERANTAI : X1→X2, X2→X3, … (X saling berhubungan)
          (2) BERGANDA : semua X bersama-sama → Y
        Terukur 18Sep26 (uji_mesin_s3_kalibrasi.py): galat maks 0,024 —
        di bawah toleransi 0,03, selesai 2–3 putaran. JADI MESIN SUDAH
        SANGGUP; tidak perlu mesin baru.
        """
        jap = [{'target': 'Y',
                'dari': {nm: b for nm, b in zip(kode_x, target_beta)}}]
        if cara == 'berantai':
            # rantai disisipkan DI DEPAN supaya X dibangun berurutan
            # (X2 lahir dari X1, X3 dari X2, …) baru Y dari semuanya.
            jap = [{'target': kode_x[i + 1], 'dari': {kode_x[i]: ranta[i]}}
                   for i in range(x - 1)] + jap
        kel = kalibrasi_per_jalur(
            jap, n_resp=n, toleransi=tol, maks_putaran=putaran,
            item_per=ip_butir, skala=int(skala),
            alpha_rentang=(alpha, alpha), seed=seed_ini)
        dat = kel['data']
        Sk = np.column_stack([_skor_item(dat, nm) for nm in kode_x] +
                             [_skor_item(dat, 'Y')])
        return kel, Sk

    def _ukur(Sk):
        """Hitung koefisien KEDUA cara dari satu matriks skor."""
        yy = Sk[:, -1]
        tp = np.array([_regresi_terstandar(Sk[:, [i]], yy)[0][0]
                       for i in range(x)])
        bb, tt, pp, rr = _regresi_terstandar(Sk[:, :x], yy)
        return tp, bb, tt, pp, rr

    keluaran, S = _bangun(beta, seed_pakai)
    tp, bb, tt, pp, rr = _ukur(S)

    # ── Koreksi supaya CARA yang dipilih user yang PERSIS (18Sep26) ─────
    # Kalau user memilih 'sederhana', yang harus pas adalah koefisien
    # TERPISAH — bukan bersama. Terukur: tanpa koreksi, diminta 0,35 keluar
    # 0,414 (meleset 0,083). Dengan koreksi target ÷ ratio → pas.
    #
    # ⚠️ PAGAR PENTING (temuan gerbang uji 18Sep26): koreksi target bisa
    # MELEWATI batas matematika saat prediktornya banyak (5–8 X). Terukur:
    # tanpa pagar, 5–8 X galat MALAH membesar jadi 0,083–0,120. Karena itu
    # koreksi hanya dipakai kalau:
    #   (a) jumlah X sedikit (<= 4), dan
    #   (b) hasilnya BENAR-BENAR lebih baik (galat_baru < galat_lama).
    if cara == 'sederhana' and 1 < x <= 4 and mode != 'natural':
        ratio = np.where(np.abs(bb) > 1e-6, tp / bb, 1.0)
        ratio = np.clip(ratio, 0.7, 1.4)      # pagar: jangan liar
        if np.any(np.abs(ratio - 1.0) > 0.02):   # hanya kalau memang meleset
            target2 = [float(np.clip(beta[i] / ratio[i], 0.01, 0.80))
                       for i in range(x)]
            kel2, S2 = _bangun(target2, seed_pakai + 1000)
            tp2, bb2, tt2, pp2, rr2 = _ukur(S2)
            galat_lama = max(abs(tp[i] - beta[i]) for i in range(x))
            galat_baru = max(abs(tp2[i] - beta[i]) for i in range(x))
            if galat_baru < galat_lama:      # pakai HANYA kalau lebih baik
                keluaran, S = kel2, S2
                tp, bb, tt, pp, rr = tp2, bb2, tt2, pp2, rr2

    data = keluaran['data']
    y = S[:, -1]

    # ── Cara 1: TIAP X DIUJI SENDIRI-SENDIRI (regresi sederhana) ────────
    # 3 X → 3 uji terpisah. Tiap uji: satu X saja sebagai prediktor.
    terpisah = []
    for i in range(x):
        bi, ti, pi, r2i = _regresi_terstandar(S[:, [i]], y)
        kelas, label = kelas_p(float(pi[0]))
        terpisah.append({'nama': label_x[i], 'kode': kode_x[i],
                         'diminta': beta[i],
                         'terbaca': float(bi[0]), 't': float(ti[0]),
                         'p': float(pi[0]), 'r2': float(r2i),
                         'kelas': kelas, 'label': label})

    # ── Cara 2: SEMUA X DIUJI BERSAMA-SAMA (regresi berganda) ───────────
    # 3 X → 1 uji dengan 3 prediktor sekaligus. Koefisien tiap X = pengaruh
    # SETELAH memperhitungkan X lain (inilah bedanya dengan cara 1).
    b, t, p, r2 = _regresi_terstandar(S[:, :x], y)
    bersama = []
    for i in range(x):
        kelas, label = kelas_p(float(p[i]))
        bersama.append({'nama': label_x[i], 'kode': kode_x[i],
                        'diminta': beta[i],
                        'terbaca': float(b[i]), 't': float(t[i]),
                        'p': float(p[i]), 'r2': float(r2),
                        'kelas': kelas, 'label': label})

    # ── Cara 3: RANTAI antar-X (S3 BERGANDA-BERANTAI, ACC Bos 18Sep26) ──
    # Setiap X diuji ke X berikutnya: X1→X2, X2→X3, … Ini BAGIAN KEDUA
    # dari S3. Diukur terstandardisasi (cara SPSS), sama seperti cara lain.
    rantai = []
    if cara == 'berantai':
        for i in range(x - 1):
            # S[:, [i+1]] bentuknya 2D -> _regresi_terstandar balikin array;
            # ambil skalar supaya float() tidak error (catatan 18Sep26).
            bi, ti, pi, r2i = _regresi_terstandar(S[:, [i]], S[:, [i + 1]])
            kelas, label = kelas_p(float(np.ravel(pi)[0]))
            rantai.append({'dari': label_x[i], 'ke': label_x[i + 1],
                           'kode_dari': kode_x[i], 'kode_ke': kode_x[i + 1],
                           'terbaca': float(np.ravel(bi)[0]),
                           't': float(np.ravel(ti)[0]),
                           'p': float(np.ravel(pi)[0]),
                           'r2': float(np.ravel(r2i)[0]),
                           'kelas': kelas, 'label': label})

    # ── Cara 4: UJI F + TABEL ANOVA (ACC Bos 21Sep26, Langkah 2) ────────
    # SIMULTAN — semua X bersama-sama. Bahan uji F sudah ada di mesin (R², n,
    # jumlah X); fungsi `uji_f()` merapikannya jadi tabel ANOVA seperti SPSS.
    # ⚠️ Murni MENAMBAH: tidak mengubah satu pun angka di terpisah/bersama.
    # 'F' = simultan (semua X) · 'F_terpisah' = per-X (padanan SPSS baris ANOVA
    # tiap regresi sederhana) supaya kartu ① (parsial) juga punya p-value F.
    f_semua = uji_f(S[:, :x], y)
    f_per_x = [uji_f(S[:, [i]], y) for i in range(x)]

    # mode presisi_variasi: koefisien tetap, p digeser sedikit oleh derau
    if mode == 'presisi_variasi' and seed is None:
        rng2 = np.random.default_rng(99)
        for blok in (terpisah, bersama):
            for baris_ in blok:
                baris_['p'] = float(np.clip(baris_['p'] * rng2.uniform(0.55, 1.0),
                                            1e-6, 1.0))
                baris_['kelas'], baris_['label'] = kelas_p(baris_['p'])

    # 'daftar' = hasil yang dipakai untuk pagar & pemeriksaan galat.
    # Pakai hasil cara yang DIPILIH user (keduanya → pakai bersama, yang
    # paling ketat karena antar-X saling memperhitungkan).
    daftar = terpisah if cara == 'sederhana' else bersama

    galat = max(abs(j['terbaca'] - j['diminta']) for j in daftar)

    # label cara menguji (bahasa awam — ACC Bos 21Sep26, keputusan N1)
    if cara == 'berganda':
        cara_label = (f'Regresi BERGANDA (parsial + simultan) — {x} X diuji '
                      f'bersama-sama ke Y. Ada uji t (parsial) DAN uji F '
                      f'(simultan) dari satu regresi yang sama.')
    elif cara == 'berantai':
        cara_label = (f'Regresi berganda-berantai (DIARSIPKAN 21Sep26) — '
                      f'{x} X diuji BERSAMA-SAMA ke Y, sekaligus saling '
                      f'berhubungan berantai (X1→X2→…→X{x}→Y)')
    elif cara == 'keduanya':
        cara_label = (f'Dua-duanya ditampilkan — {x} uji sendiri-sendiri '
                      f'(parsial) DAN {x} X bersama-sama (simultan)')
    else:
        cara_label = (f'Regresi PARSIAL (sederhana) — tiap X diuji '
                      f'SENDIRI-SENDIRI ke Y ({x} uji terpisah, '
                      f'X lain tidak ikut dihitung)' if x > 1
                      else 'Regresi sederhana — 1 prediktor (parsial)')

    # label mode
    mode_label = {'presisi': '🎯 Mode Presisi — koefisien persis setelan',
                  'natural': '🌿 Mode Natural — bervariasi seperti data lapangan',
                  'presisi_variasi': '⚖️ Presisi, p bervariasi'}[mode]

    kolom = []
    for nm in data['item']:
        for i in range(data['item'][nm].shape[1]):
            kolom.append(f'{nm}{i+1}')
    pratinjau = [[int(data['item'][nm][i, j])
                  for nm in data['item']
                  for j in range(data['item'][nm].shape[1])]
                 for i in range(min(6, n))]

    # Kode kolom versi SmartPLS (KP1, H1, Y1) — dikirim supaya halaman hasil
    # bisa MENAMPILKAN bedanya dengan versi SPSS sebelum user mengunduh.
    # Bos: "Unduh untuk SPSS (nama panjang) / Unduh untuk PLS (kode pendek)".
    from app.berkas_kerja import _header_pls
    kolom_pls = _header_pls({'kolom': kolom, 'nama_x': label_x, 'kode_x': kode_x})

    hasil = {'n': n, 'jumlah_item': len(kolom), 'kolom': kolom,
             'kolom_pls': kolom_pls,
             'pratinjau': pratinjau, 'jalur': daftar, 'r2': r2,
            'galat_maks': galat, 'mode': mode, 'mode_label': mode_label,
            'nama_x': label_x, 'kode_x': kode_x,
            # hasil DUA CARA (ACC Bos 18Sep26) — halaman hasil menampilkan
            # keduanya supaya murid bisa MEMBANDINGKAN (opsi 1+3 digabung).
            'cara': cara, 'cara_label': cara_label,
            'terpisah': terpisah, 'bersama': bersama,
            # rantai antar-X (S3 berganda-berantai) — kosong kalau bukan S3
            'rantai': rantai,
            # ── UJI F + TABEL ANOVA (ACC Bos 21Sep26, Langkah 2) ──────────
            # 'f'       = SIMULTAN (semua X bersama-sama)  → kartu ②
            # 'f_terpisah' = per-X (parsial, padanan SPSS) → kartu ①
            # ⚠️ Murni MENAMBAH: angka terpisah/bersama TIDAK berubah.
            'f': f_semua,
            'f_terpisah': f_per_x,
            'ranta_setel': (ranta[0] if ranta else None),
            'r2_terpisah': (max((j['r2'] for j in terpisah), default=0.0)
                            if terpisah else 0.0),
            'data': data}
    # addon mode penelitian (29Nov26): hanya mengotori data UNDUHAN +
    # quality gate; koefisien & pratinjau di atas tetap dari data bersih.
    if addon:
        _terapkan_addon(hasil, addon, skala, seed_pakai)
    return hasil


# ═══════════════════════════════════════════════════════════════════════
# MODEL JALUR — MEDIASI & MODERASI (Wulan, 19Okt26 — temuan audit 16Okt26)
#
# MASALAH: halaman /buat-data?model=mediasi|moderasi dulu hanya menampilkan
# UI REGRESI biasa — tidak ada variabel mediator (M), tidak ada jalur a/b,
# tidak ada efek tak langsung, tidak ada suku interaksi X×Z. Fitur mediasi/
# moderasi di sisi PEMBANGUNAN DATA tidak berfungsi sama sekali.
#
# PERBAIKAN (memakai yang SUDAH TERUJI, bukan mesin baru):
#   bangun : kalibrasi_per_jalur() + spek sk_mediasi()/sk_moderasi()
#            (kalibrasi iteratif — koefisien terukur = yang diminta,
#             toleransi mengikuti mode, sama seperti buat_data())
#   ukur   : app/hitung/kaitan.py — analis yang SAMA dengan /klinik
#            (mediasi bootstrap + simpulan; moderasi MRA + ΔR²).
#            SATU SUMBER kebenaran: angka di sini = angka di klinik.
# ═══════════════════════════════════════════════════════════════════════
"""Spesifikasi 9 varian jalur lanjutan untuk buat_data_jalur() (Wulan, 19Okt26).

Boss 19Okt26: "sambungkan semua". Sebelumnya ke-9 varian ini kartunya ADA
tapi mesinnya TIDAK DISAMBUNG (hanya preset regresi yang menyesatkan +
penanda jujur "segera disiapkan"). Sekarang semuanya membangun & mengukur
struktur jalurnya sungguhan via kalibrasi_per_jalur + analis.

Mesin yang dipakai (SEMUA sudah teruji):
  - DGP + kalibrasi : kalibrasi_per_jalur() — generik untuk sembarang
    jalur + interaksi (termasuk _ukur_interaksi_mra, 19Okt26).
  - Analis          : kaitan.mediasi_berjenjang (ada, teruji) untuk
    berjenjang; app/hitung/jalur_umum.py (analisis_jalur_umum) untuk
    8 varian lainnya.
"""

# ── kesimpulan per varian (Bahasa Indonesia, gaya mengajar) ──────────────
def _simpul_paralel(p, h, nm):
    t = h['tak_langsung']
    s1, s2 = t[0]['signifikan'], t[1]['signifikan']
    cp_sig = _p_sig(_cari_p(h, 'Y', 'X'))
    if s1 and s2:
        jenis = 'mediasi paralel penuh' if not cp_sig else 'mediasi paralel parsial'
    elif s1:
        jenis = f'mediasi hanya via {nm["m1"]}'
    elif s2:
        jenis = f'mediasi hanya via {nm["m2"]}'
    else:
        jenis = 'tidak ada mediasi'
    kalimat = (f'Pengaruh tak langsung via {nm["m1"]}: {_angka_id(t[0]["b"])} '
               f'{"(signifikan)" if s1 else "(tidak signifikan)"}; '
               f'via {nm["m2"]}: {_angka_id(t[1]["b"])} '
               f'{"(signifikan)" if s2 else "(tidak signifikan)"}. '
               f'Total tak langsung: {_angka_id(t[0]["b"]+t[1]["b"])}.')
    return jenis, kalimat


def _simpul_paralel_banyak_x(p, h, nm):
    """Simpulan mediasi paralel untuk X lebih dari satu (30Nov26).

    h['tak_langsung'] berurutan per X: [X1 via M1, X1 via M2, X2 via M1,
    X2 via M2, ...] — nama X-nya sudah diganti label ramah di _hasil_umum.
    Gaya kalimat mengikuti _simpul_campuran (hitung jalur signifikan).
    """
    t = h['tak_langsung']
    k = len(t) // 2
    bagian = []
    n_sig = 0
    for i in range(k):
        s1, s2 = t[2 * i], t[2 * i + 1]
        n_sig += int(bool(s1['signifikan'])) + int(bool(s2['signifikan']))
        x_nama = s1['nama'].split('→')[0]
        bagian.append(
            f"{x_nama}: via {nm['m1']} {_angka_id(s1['b'])} "
            f"({'signifikan' if s1['signifikan'] else 'tidak signifikan'}); "
            f"via {nm['m2']} {_angka_id(s2['b'])} "
            f"({'signifikan' if s2['signifikan'] else 'tidak signifikan'})")
    jenis = ('tidak ada mediasi' if n_sig == 0
             else f'mediasi paralel ({n_sig} dari {len(t)} jalur signifikan)')
    return jenis, '; '.join(bagian) + '.'


def _simpul_berjenjang_banyak_x(p, h, nm):
    """Simpulan mediasi berjenjang untuk X lebih dari satu (30Nov26).

    h['tak_langsung'] berurutan per X: [X1 via M1, X1 via M1→M2, ...].
    """
    t = h['tak_langsung']
    k = len(t) // 2
    bagian = []
    n_sig = 0
    for i in range(k):
        s1, s2 = t[2 * i], t[2 * i + 1]
        n_sig += int(bool(s1['signifikan'])) + int(bool(s2['signifikan']))
        x_nama = s1['nama'].split('→')[0]
        bagian.append(
            f"{x_nama}: via {nm['m1']} {_angka_id(s1['b'])} "
            f"({'signifikan' if s1['signifikan'] else 'tidak signifikan'}); "
            f"via rantai {nm['m1']}→{nm['m2']} {_angka_id(s2['b'])} "
            f"({'signifikan' if s2['signifikan'] else 'tidak signifikan'})")
    jenis = ('tidak ada mediasi' if n_sig == 0
             else f'mediasi berjenjang ({n_sig} dari {len(t)} jalur '
                  f'signifikan)')
    return jenis, '; '.join(bagian) + '.'


def _peran_x_banyak(xs):
    """Peran X untuk spek sintetis: X pertama pakai kunci 'x' (supaya
    _label menemukan nama['x'] dari klien), X berikut 'x2'..'x8'."""
    return [('x', xs[0])] + [(f'x{i + 1}', xs[i])
                             for i in range(1, len(xs))]


def _spek_paralel_banyak_x(spec_asli, xs):
    """Salinan spek mediasi-paralel untuk X lebih dari satu (30Nov26).

    Tiap X memakai targetnya SENDIRI (a1_i/a2_i/langsung_i dari slider
    per X; kunci bersama a1/a2/langsung dipakai bila kunci per X tidak
    ada — klien lama tetap jalan), tapi jalurnya sendiri-sendiri:
    Xi -> M1 -> Y dan Xi -> M2 -> Y. Persamaan OLS-nya memuat SEMUA X
    sekaligus, jadi koefisien tiap X adalah parsial (X lain
    dikendalikan) — sama seperti mediasi_banyak_x.
    """
    peran_x = _peran_x_banyak(xs)
    nama_def = dict(spec_asli['nama_def'])
    for i in range(1, len(xs)):
        nama_def[f'x{i + 1}'] = xs[i]

    def spek(p):
        jalur = [{'target': 'M1',
                  'dari': {k: p.get(f'a1_{i}', p['a1'])
                           for i, k in enumerate(xs, start=1)}},
                 {'target': 'M2',
                  'dari': {k: p.get(f'a2_{i}', p['a2'])
                           for i, k in enumerate(xs, start=1)}},
                 {'target': 'Y',
                  'dari': {**{k: p.get(f'langsung{i}', p['langsung'])
                              for i, k in enumerate(xs, start=1)},
                           'M1': p['b1'], 'M2': p['b2']}}]
        return jalur, []

    rantai = []
    for k in xs:
        rantai.append({'nama': f'{k}→M1→Y', 'jalur': [k, 'M1', 'Y']})
        rantai.append({'nama': f'{k}→M2→Y', 'jalur': [k, 'M2', 'Y']})
    diminta = {}
    for i, k in enumerate(xs, start=1):
        diminta[('M1', k)] = f'a1_{i}'
        diminta[('M2', k)] = f'a2_{i}'
        diminta[('Y', k)] = f'langsung{i}'
    diminta[('Y', 'M1')] = 'b1'
    diminta[('Y', 'M2')] = 'b2'
    baru = dict(spec_asli)
    baru.update({'roles': peran_x + [('m1', 'M1'), ('m2', 'M2'),
                                     ('y', 'Y')],
                 'nama_def': nama_def, 'spek': spek,
                 'xs': list(xs),
                 'persamaan': [{'target': 'M1', 'pred': list(xs)},
                               {'target': 'M2', 'pred': list(xs)},
                               {'target': 'Y',
                                'pred': list(xs) + ['M1', 'M2']}],
                 'rantai': rantai, 'kondisional': [],
                 'diminta': diminta,
                 'simpulan': _simpul_paralel_banyak_x})
    return baru


def _spek_berjenjang_banyak_x(spec_asli, xs):
    """Spek analisis mediasi berjenjang untuk X lebih dari satu (30Nov26).

    DGP-nya: M1 dari SEMUA X, M2 hanya dari M1, Y dari SEMUA X + M2
    (sama seperti 1 X, hanya X-nya jamak). Analisis lewat
    analisis_jalur_umum supaya koefisien tiap X parsial (X lain
    dikendalikan di tiap persamaan), bukan marginal.
    """
    peran_x = _peran_x_banyak(xs)
    nama_def = dict(spec_asli['nama_def'])
    for i in range(1, len(xs)):
        nama_def[f'x{i + 1}'] = xs[i]
    rantai = []
    for k in xs:
        rantai.append({'nama': f'{k}→M1→Y', 'jalur': [k, 'M1', 'Y']})
        rantai.append({'nama': f'{k}→M1→M2→Y',
                       'jalur': [k, 'M1', 'M2', 'Y']})
    diminta = {}
    for i, k in enumerate(xs, start=1):
        diminta[('M1', k)] = f'a1_{i}'
        diminta[('Y', k)] = f'langsung{i}'
    diminta[('M2', 'M1')] = 'd'
    diminta[('Y', 'M2')] = 'b2'
    return {'roles': peran_x + [('m1', 'M1'), ('m2', 'M2'), ('y', 'Y')],
            'nama_def': nama_def,
            'xs': list(xs),
            'persamaan': [{'target': 'M1', 'pred': list(xs)},
                          {'target': 'M2', 'pred': list(xs) + ['M1']},
                          {'target': 'Y',
                           'pred': list(xs) + ['M1', 'M2']}],
            'rantai': rantai, 'kondisional': [],
            'diminta': diminta,
            'simpulan': _simpul_berjenjang_banyak_x}


def _simpul_campuran(p, h, nm):
    t = h['tak_langsung']
    sig = [x['signifikan'] for x in t]
    n_sig = sum(sig)
    jenis = ('tidak ada mediasi' if n_sig == 0
             else f'mediasi campuran ({n_sig} dari 3 jalur signifikan)')
    kalimat = '; '.join(
        f"{x['nama']}: {_angka_id(x['b'])} "
        f"({'signifikan' if x['signifikan'] else 'tidak signifikan'})"
        for x in t)
    return jenis, kalimat + '.'


def _simpul_dual(p, h, nm):
    ks = [k for e in h['persamaan'] if e['target'] == 'Y'
          for k in e['koef'] if k['interaksi']]
    s = [k['p'] < 0.05 for k in ks]
    z1 = s[0] if len(s) > 0 else False
    z2 = s[1] if len(s) > 1 else False
    if z1 and z2:
        jenis = 'kedua penguat memoderasi'
    elif z1:
        jenis = f'hanya {nm["z1"]} yang memoderasi'
    elif z2:
        jenis = f'hanya {nm["z2"]} yang memoderasi'
    else:
        jenis = 'tidak ada yang memoderasi'
    d = next(e['delta_r2'] for e in h['persamaan'] if e['target'] == 'Y')
    kalimat = (f'Interaksi X×{nm["z1"]}: b={_angka_id(ks[0]["b"])} (p {_p_id(ks[0]["p"])}); '
               f'X×{nm["z2"]}: b={_angka_id(ks[1]["b"])} (p {_p_id(ks[1]["p"])}). '
               f'Kenaikan R² setelah kedua interaksi masuk: {_angka_id(d, 4)}.')
    return jenis, kalimat


def _simpul_jalur_a(p, h, nm):
    k = next(k for e in h['persamaan'] if e['target'] == 'M'
             for k in e['koef'] if k['interaksi'])
    sig = k['p'] < 0.05
    arah = 'memperkuat' if k['b'] > 0 else 'melemahkan'
    jenis = (f'{nm["z"]} memoderasi jalur X→M ({arah})'
             if sig else f'{nm["z"]} tidak memoderasi jalur X→M')
    d = next(e['delta_r2'] for e in h['persamaan'] if e['target'] == 'M')
    kon = '; '.join(f"{c['nama']}: {_angka_id(c['b'])}" for c in h['kondisional'])
    kalimat = (f'Interaksi X×{nm["z"]} → {nm["m"]}: b={_angka_id(k["b"])} '
               f'(p {_p_id(k["p"])}, ΔR²={_angka_id(d, 4)}). '
               f'Pengaruh tak langsung X→{nm["m"]}→{nm["y"]} '
               f'pada tiga tingkat {nm["z"]} — {kon}.')
    return jenis, kalimat


def _simpul_jalur_b(p, h, nm):
    k = next(k for e in h['persamaan'] if e['target'] == 'Y'
             for k in e['koef'] if k['interaksi'])
    sig = k['p'] < 0.05
    arah = 'memperkuat' if k['b'] > 0 else 'melemahkan'
    jenis = (f'{nm["z"]} memoderasi jalur M→Y ({arah})'
             if sig else f'{nm["z"]} tidak memoderasi jalur M→Y')
    d = next(e['delta_r2'] for e in h['persamaan'] if e['target'] == 'Y')
    kon = '; '.join(f"{c['nama']}: {_angka_id(c['b'])}" for c in h['kondisional'])
    kalimat = (f'Interaksi {nm["m"]}×{nm["z"]} → {nm["y"]}: b={_angka_id(k["b"])} '
               f'(p {_p_id(k["p"])}, ΔR²={_angka_id(d, 4)}). '
               f'Pengaruh tak langsung pada tiga tingkat {nm["z"]} — {kon}.')
    return jenis, kalimat


def _simpul_keduanya(p, h, nm):
    ka = next(k for e in h['persamaan'] if e['target'] == 'M'
              for k in e['koef'] if k['interaksi'])
    kb = next(k for e in h['persamaan'] if e['target'] == 'Y'
              for k in e['koef'] if k['interaksi'])
    sa, sb = ka['p'] < 0.05, kb['p'] < 0.05
    if sa and sb:
        jenis = f'{nm["z"]} memoderasi kedua jalur'
    elif sa:
        jenis = f'{nm["z"]} hanya memoderasi jalur X→M'
    elif sb:
        jenis = f'{nm["z"]} hanya memoderasi jalur M→Y'
    else:
        jenis = f'{nm["z"]} tidak memoderasi jalur mana pun'
    kon = '; '.join(f"{c['nama']}: {_angka_id(c['b'])}" for c in h['kondisional'])
    kalimat = (f'Jalur X→{nm["m"]}: interaksi b={_angka_id(ka["b"])} (p {_p_id(ka["p"])}); '
               f'jalur {nm["m"]}→{nm["y"]}: interaksi b={_angka_id(kb["b"])} '
               f'(p {_p_id(kb["p"])}). Pengaruh tak langsung pada tiga '
               f'tingkat {nm["z"]} — {kon}.')
    return jenis, kalimat


def _simpul_3jalur(p, h, nm):
    ka = next(k for e in h['persamaan'] if e['target'] == 'M'
              for k in e['koef'] if k['interaksi'])
    kb = next(k for e in h['persamaan'] if e['target'] == 'Y'
              for k in e['koef'] if k['interaksi'])
    sa, sb = ka['p'] < 0.05, kb['p'] < 0.05
    if sa and sb:
        jenis = f'{nm["z1"]} dan {nm["z2"]} masing-masing memoderasi'
    elif sa:
        jenis = f'hanya {nm["z1"]} yang memoderasi (jalur X→M)'
    elif sb:
        jenis = f'hanya {nm["z2"]} yang memoderasi (jalur M→Y)'
    else:
        jenis = 'tidak ada yang memoderasi'
    kon = '; '.join(f"{c['nama']}: {_angka_id(c['b'])}" for c in h['kondisional'])
    kalimat = (f'X×{nm["z1"]} → {nm["m"]}: b={_angka_id(ka["b"])} (p {_p_id(ka["p"])}); '
               f'{nm["m"]}×{nm["z2"]} → {nm["y"]}: b={_angka_id(kb["b"])} '
               f'(p {_p_id(kb["p"])}). Pengaruh tak langsung — {kon}.')
    return jenis, kalimat


def _simpul_gabungan(p, h, nm):
    t = h['tak_langsung'][0]
    kb = next(k for e in h['persamaan'] if e['target'] == 'Y'
              for k in e['koef'] if k['interaksi'])
    sb = kb['p'] < 0.05
    arah = 'memperkuat' if kb['b'] > 0 else 'melemahkan'
    if t['signifikan'] and sb:
        jenis = f'rentetan berjenjang signifikan + {nm["z"]} memoderasi ({arah})'
    elif t['signifikan']:
        jenis = 'rentetan berjenjang signifikan, tanpa moderasi'
    elif sb:
        jenis = f'tidak ada rentetan, tapi {nm["z"]} memoderasi ({arah})'
    else:
        jenis = 'tidak ada rentetan maupun moderasi'
    kalimat = (f'Pengaruh tak langsung X→{nm["m1"]}→{nm["m2"]}→{nm["y"]}: '
               f'{_angka_id(t["b"])} [{_angka_id(t["lo"])}, {_angka_id(t["hi"])}] '
               f'{"(signifikan)" if t["signifikan"] else "(tidak signifikan)"}; '
               f'interaksi {nm["m2"]}×{nm["z"]}: b={_angka_id(kb["b"])} '
               f'(p {_p_id(kb["p"])}). Pengaruh tak langsung pada tiga '
               f'tingkat {nm["z"]} — '
               + '; '.join(f"{c['nama']}: {_angka_id(c['b'])}"
                           for c in h['kondisional']) + '.')
    return jenis, kalimat


def _p_sig(p):
    return p is not None and p < 0.05


def _cari_p(h, target, nama):
    for e in h['persamaan']:
        if e['target'] == target:
            for k in e['koef']:
                if k['nama'] == nama and not k['interaksi']:
                    return k['p']
    return None


# ── tabel spesifikasi 9 varian (dibaca buat_data_jalur) ────────────────────
# roles   : [(kunci_nama, konstruk), ...] — konstruk 'Y' selalu terakhir
# params  : [(kunci, default, label_untuk_slider), ...]
# nama_def: label ramah default per peran
# spek(p) : -> (jalur, interaksi) untuk kalibrasi_per_jalur
# persamaan/rantai/kondisional: untuk analisis_jalur_umum
# diminta : {(target, nama_koef): kunci_param} — kolom "β diminta"
VARIAN_JALUR = {
'mediasi-paralel': {
    'roles': [('x', 'X'), ('m1', 'M1'), ('m2', 'M2'), ('y', 'Y')],
    'params': [('a1', 0.50, 'Jalur a1 · X → M1'), ('a2', 0.45, 'Jalur a2 · X → M2'),
               ('b1', 0.35, 'Jalur b1 · M1 → Y'), ('b2', 0.30, 'Jalur b2 · M2 → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm1': 'Kepuasan', 'm2': 'Kepercayaan',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M1', 'dari': {'X': p['a1']}},
                        {'target': 'M2', 'dari': {'X': p['a2']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M1': p['b1'], 'M2': p['b2']}}],
                       []),
    'persamaan': [{'target': 'M1', 'pred': ['X']},
                  {'target': 'M2', 'pred': ['X']},
                  {'target': 'Y', 'pred': ['X', 'M1', 'M2']}],
    'rantai': [{'nama': 'X→M1→Y', 'jalur': ['X', 'M1', 'Y']},
               {'nama': 'X→M2→Y', 'jalur': ['X', 'M2', 'Y']}],
    'kondisional': [],
    'diminta': {('M1', 'X'): 'a1', ('M2', 'X'): 'a2', ('Y', 'X'): 'langsung',
                ('Y', 'M1'): 'b1', ('Y', 'M2'): 'b2'},
    'simpulan': _simpul_paralel,
},
'mediasi-berjenjang': {
    'roles': [('x', 'X'), ('m1', 'M1'), ('m2', 'M2'), ('y', 'Y')],
    'params': [('a1', 0.55, 'Jalur a1 · X → M1'), ('d', 0.45, 'Jalur d · M1 → M2'),
               ('b2', 0.40, 'Jalur b2 · M2 → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm1': 'Kepuasan', 'm2': 'Loyalitas',
                 'y': 'Beli Lagi'},
    'analisis': 'berjenjang',  # kaitan.mediasi_berjenjang (teruji)
},
'mediasi-campuran': {
    'roles': [('x', 'X'), ('m1', 'M1'), ('m2', 'M2'), ('y', 'Y')],
    'params': [('a1', 0.50, 'Jalur a1 · X → M1'), ('a2', 0.40, 'Jalur a2 · X → M2'),
               ('d', 0.35, 'Jalur d · M1 → M2'),
               ('b1', 0.30, 'Jalur b1 · M1 → Y'), ('b2', 0.30, 'Jalur b2 · M2 → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm1': 'Kepuasan', 'm2': 'Kepercayaan',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M1', 'dari': {'X': p['a1']}},
                        {'target': 'M2', 'dari': {'X': p['a2'], 'M1': p['d']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M1': p['b1'], 'M2': p['b2']}}],
                       []),
    'persamaan': [{'target': 'M1', 'pred': ['X']},
                  {'target': 'M2', 'pred': ['X', 'M1']},
                  {'target': 'Y', 'pred': ['X', 'M1', 'M2']}],
    'rantai': [{'nama': 'X→M1→Y', 'jalur': ['X', 'M1', 'Y']},
               {'nama': 'X→M2→Y', 'jalur': ['X', 'M2', 'Y']},
               {'nama': 'X→M1→M2→Y', 'jalur': ['X', 'M1', 'M2', 'Y']}],
    'kondisional': [],
    'diminta': {('M1', 'X'): 'a1', ('M2', 'X'): 'a2', ('M2', 'M1'): 'd',
                ('Y', 'X'): 'langsung', ('Y', 'M1'): 'b1', ('Y', 'M2'): 'b2'},
    'simpulan': _simpul_campuran,
},
'moderasi-dual': {
    'roles': [('x', 'X'), ('z1', 'Z1'), ('z2', 'Z2'), ('y', 'Y')],
    'params': [('bx', 0.35, 'Pengaruh X → Y'), ('bz1', 0.20, 'Pengaruh Z1 → Y'),
               ('bz2', 0.20, 'Pengaruh Z2 → Y'),
               ('i1', 0.22, 'Interaksi X×Z1 → Y'),
               ('i2', 0.20, 'Interaksi X×Z2 → Y')],
    'nama_def': {'x': 'Harga', 'z1': 'Kualitas', 'z2': 'Promosi',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'Y', 'dari': {'X': p['bx'], 'Z1': p['bz1'],
                                                 'Z2': p['bz2']} }],
                       [{'target': 'Y', 'x': 'X', 'z': 'Z1', 'bobot': p['i1']},
                        {'target': 'Y', 'x': 'X', 'z': 'Z2', 'bobot': p['i2']}]),
    'persamaan': [{'target': 'Y', 'pred': ['X', 'Z1', 'Z2'],
                   'interaksi': [{'x': 'X', 'z': 'Z1'}, {'x': 'X', 'z': 'Z2'}]}],
    'rantai': [],
    'kondisional': [],
    'diminta': {('Y', 'X'): 'bx', ('Y', 'Z1'): 'bz1', ('Y', 'Z2'): 'bz2',
                ('Y', 'X×Z1'): 'i1', ('Y', 'X×Z2'): 'i2'},
    'simpulan': _simpul_dual,
},
'moderasi-jalur-a': {
    'roles': [('x', 'X'), ('m', 'M'), ('z', 'Z'), ('y', 'Y')],
    'params': [('a', 0.50, 'Jalur a · X → M'), ('az', 0.15, 'Z → M'),
               ('ia', 0.30, 'Interaksi X×Z → M (penguat jalur a)'),
               ('b', 0.40, 'Jalur b · M → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm': 'Kepuasan', 'z': 'Kualitas',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M', 'dari': {'X': p['a'], 'Z': p['az']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M': p['b']}}],
                       [{'target': 'M', 'x': 'X', 'z': 'Z',
                         'bobot': p['ia']}]),
    'persamaan': [{'target': 'M', 'pred': ['X', 'Z'],
                   'interaksi': [{'x': 'X', 'z': 'Z'}]},
                  {'target': 'Y', 'pred': ['X', 'M']}],
    'rantai': [{'nama': 'X→M→Y', 'jalur': ['X', 'M', 'Y']}],
    'kondisional': [
        {'nama': 'Z rendah (−1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', -1.0)}},
        {'nama': 'Z sedang', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', 0.0)}},
        {'nama': 'Z tinggi (+1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', 1.0)}}],
    'diminta': {('M', 'X'): 'a', ('M', 'Z'): 'az', ('M', 'X×Z'): 'ia',
                ('Y', 'X'): 'langsung', ('Y', 'M'): 'b'},
    'simpulan': _simpul_jalur_a,
},
'moderasi-jalur-b': {
    'roles': [('x', 'X'), ('m', 'M'), ('z', 'Z'), ('y', 'Y')],
    'params': [('a', 0.50, 'Jalur a · X → M'), ('b', 0.40, 'Jalur b · M → Y'),
               ('bz', 0.15, 'Z → Y'), ('ib', 0.25, 'Interaksi M×Z → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm': 'Kepuasan', 'z': 'Kualitas',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M', 'dari': {'X': p['a']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M': p['b'], 'Z': p['bz']}}],
                       [{'target': 'Y', 'x': 'M', 'z': 'Z',
                         'bobot': p['ib']}]),
    'persamaan': [{'target': 'M', 'pred': ['X']},
                  {'target': 'Y', 'pred': ['X', 'M', 'Z'],
                   'interaksi': [{'x': 'M', 'z': 'Z'}]}],
    'rantai': [{'nama': 'X→M→Y', 'jalur': ['X', 'M', 'Y']}],
    'kondisional': [
        {'nama': 'Z rendah (−1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('M', 'Y'): ('M', 'Z', -1.0)}},
        {'nama': 'Z sedang', 'jalur': ['X', 'M', 'Y'],
         'mod': {('M', 'Y'): ('M', 'Z', 0.0)}},
        {'nama': 'Z tinggi (+1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('M', 'Y'): ('M', 'Z', 1.0)}}],
    'diminta': {('M', 'X'): 'a', ('Y', 'X'): 'langsung', ('Y', 'M'): 'b',
                ('Y', 'Z'): 'bz', ('Y', 'M×Z'): 'ib'},
    'simpulan': _simpul_jalur_b,
},
'moderasi-keduanya': {
    'roles': [('x', 'X'), ('m', 'M'), ('z', 'Z'), ('y', 'Y')],
    'params': [('a', 0.50, 'Jalur a · X → M'), ('az', 0.15, 'Z → M'),
               ('ia', 0.22, 'Interaksi X×Z → M'),
               ('b', 0.40, 'Jalur b · M → Y'), ('bz', 0.15, 'Z → Y'),
               ('ib', 0.22, 'Interaksi M×Z → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm': 'Kepuasan', 'z': 'Kualitas',
                 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M', 'dari': {'X': p['a'], 'Z': p['az']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M': p['b'], 'Z': p['bz']}}],
                       [{'target': 'M', 'x': 'X', 'z': 'Z', 'bobot': p['ia']},
                        {'target': 'Y', 'x': 'M', 'z': 'Z',
                         'bobot': p['ib']}]),
    'persamaan': [{'target': 'M', 'pred': ['X', 'Z'],
                   'interaksi': [{'x': 'X', 'z': 'Z'}]},
                  {'target': 'Y', 'pred': ['X', 'M', 'Z'],
                   'interaksi': [{'x': 'M', 'z': 'Z'}]}],
    'rantai': [{'nama': 'X→M→Y', 'jalur': ['X', 'M', 'Y']}],
    'kondisional': [
        {'nama': 'Z rendah (−1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', -1.0),
                 ('M', 'Y'): ('M', 'Z', -1.0)}},
        {'nama': 'Z sedang', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', 0.0),
                 ('M', 'Y'): ('M', 'Z', 0.0)}},
        {'nama': 'Z tinggi (+1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z', 1.0),
                 ('M', 'Y'): ('M', 'Z', 1.0)}}],
    'diminta': {('M', 'X'): 'a', ('M', 'Z'): 'az', ('M', 'X×Z'): 'ia',
                ('Y', 'X'): 'langsung', ('Y', 'M'): 'b', ('Y', 'Z'): 'bz',
                ('Y', 'M×Z'): 'ib'},
    'simpulan': _simpul_keduanya,
},
'moderasi-3jalur': {
    'roles': [('x', 'X'), ('m', 'M'), ('z1', 'Z1'), ('z2', 'Z2'), ('y', 'Y')],
    'params': [('a', 0.50, 'Jalur a · X → M'), ('az1', 0.15, 'Z1 → M'),
               ('ia', 0.25, 'Interaksi X×Z1 → M'),
               ('b', 0.40, 'Jalur b · M → Y'), ('bz2', 0.15, 'Z2 → Y'),
               ('ib', 0.25, 'Interaksi M×Z2 → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm': 'Kepuasan', 'z1': 'Kualitas',
                 'z2': 'Promosi', 'y': 'Keputusan'},
    'spek': lambda p: ([{'target': 'M', 'dari': {'X': p['a'], 'Z1': p['az1']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M': p['b'], 'Z2': p['bz2']}}],
                       [{'target': 'M', 'x': 'X', 'z': 'Z1', 'bobot': p['ia']},
                        {'target': 'Y', 'x': 'M', 'z': 'Z2',
                         'bobot': p['ib']}]),
    'persamaan': [{'target': 'M', 'pred': ['X', 'Z1'],
                   'interaksi': [{'x': 'X', 'z': 'Z1'}]},
                  {'target': 'Y', 'pred': ['X', 'M', 'Z2'],
                   'interaksi': [{'x': 'M', 'z': 'Z2'}]}],
    'rantai': [{'nama': 'X→M→Y', 'jalur': ['X', 'M', 'Y']}],
    'kondisional': [
        {'nama': 'Z1 & Z2 rendah (−1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z1', -1.0),
                 ('M', 'Y'): ('M', 'Z2', -1.0)}},
        {'nama': 'Z1 & Z2 sedang', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z1', 0.0),
                 ('M', 'Y'): ('M', 'Z2', 0.0)}},
        {'nama': 'Z1 & Z2 tinggi (+1 SD)', 'jalur': ['X', 'M', 'Y'],
         'mod': {('X', 'M'): ('X', 'Z1', 1.0),
                 ('M', 'Y'): ('M', 'Z2', 1.0)}}],
    'diminta': {('M', 'X'): 'a', ('M', 'Z1'): 'az1', ('M', 'X×Z1'): 'ia',
                ('Y', 'X'): 'langsung', ('Y', 'M'): 'b', ('Y', 'Z2'): 'bz2',
                ('Y', 'M×Z2'): 'ib'},
    'simpulan': _simpul_3jalur,
},
'gabungan': {
    'roles': [('x', 'X'), ('m1', 'M1'), ('m2', 'M2'), ('z', 'Z'), ('y', 'Y')],
    'params': [('a1', 0.55, 'Jalur a1 · X → M1'), ('d', 0.45, 'Jalur d · M1 → M2'),
               ('b2', 0.40, 'Jalur b2 · M2 → Y'), ('bz', 0.15, 'Z → Y'),
               ('ib', 0.22, 'Interaksi M2×Z → Y'),
               ('langsung', 0.10, 'Jalur langsung (c′) · X → Y')],
    'nama_def': {'x': 'Harga', 'm1': 'Kepuasan', 'm2': 'Loyalitas',
                 'z': 'Kualitas', 'y': 'Beli Lagi'},
    'spek': lambda p: ([{'target': 'M1', 'dari': {'X': p['a1']}},
                        {'target': 'M2', 'dari': {'M1': p['d']}},
                        {'target': 'Y', 'dari': {'X': p['langsung'],
                                                 'M2': p['b2'], 'Z': p['bz']}}],
                       [{'target': 'Y', 'x': 'M2', 'z': 'Z',
                         'bobot': p['ib']}]),
    'persamaan': [{'target': 'M1', 'pred': ['X']},
                  {'target': 'M2', 'pred': ['M1']},
                  {'target': 'Y', 'pred': ['X', 'M2', 'Z'],
                   'interaksi': [{'x': 'M2', 'z': 'Z'}]}],
    'rantai': [{'nama': 'X→M1→M2→Y', 'jalur': ['X', 'M1', 'M2', 'Y']}],
    'kondisional': [
        {'nama': 'Z rendah (−1 SD)', 'jalur': ['X', 'M1', 'M2', 'Y'],
         'mod': {('M2', 'Y'): ('M2', 'Z', -1.0)}},
        {'nama': 'Z sedang', 'jalur': ['X', 'M1', 'M2', 'Y'],
         'mod': {('M2', 'Y'): ('M2', 'Z', 0.0)}},
        {'nama': 'Z tinggi (+1 SD)', 'jalur': ['X', 'M1', 'M2', 'Y'],
         'mod': {('M2', 'Y'): ('M2', 'Z', 1.0)}}],
    'diminta': {('M1', 'X'): 'a1', ('M2', 'M1'): 'd', ('Y', 'X'): 'langsung',
                ('Y', 'M2'): 'b2', ('Y', 'Z'): 'bz', ('Y', 'M2×Z'): 'ib'},
    'simpulan': _simpul_gabungan,
},
}


def _reg_lokal(y, X):
    """OLS + t + p — cerminan kaitan._reg (untuk efek total per X).

    kaitan._reg tidak dipakai langsung supaya batas modul tetap rapi
    (berkas_kerja hanya memanggil API publik kaitan); rumusnya sama:
    OLS dengan intersep, galat baku dari pinv, p dua arah (t Student).
    """
    y = np.asarray(y, float)
    X = np.asarray(X, float)
    n = len(y)
    A = np.column_stack([np.ones(n), X])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    resid = y - A @ coef
    k = A.shape[1]
    dof = n - k
    if dof <= 0:
        return {'b': coef[1:], 't': np.full(k - 1, np.nan),
                'p': np.full(k - 1, np.nan)}
    s2 = float(resid @ resid) / dof
    cov = s2 * np.linalg.pinv(A.T @ A)
    se = np.sqrt(np.diag(cov))
    tval = coef / np.where(se > 0, se, np.nan)
    pval = 2 * (1 - stats.t.cdf(np.abs(tval), df=dof))
    return {'b': coef[1:], 't': tval[1:], 'p': pval[1:]}


def _koef_total(df, fokus, kovariat, target):
    """Efek TOTAL fokus → target (Y ~ fokus + kovariat, tanpa mediator).

    df sudah terstandardisasi (buat_data_jalur membakukan dulu), jadi
    koefisien OLS = β. Kembalikan dict {b, t, p} untuk FOKUS saja.
    """
    import pandas as pd
    d = df[[fokus] + list(kovariat) + [target]].apply(
        pd.to_numeric, errors='coerce').dropna()
    y = d[target].to_numpy(float)
    X = d[[fokus] + list(kovariat)].to_numpy(float)
    r = _reg_lokal(y, X)
    return {'b': float(r['b'][0]), 't': float(r['t'][0]),
            'p': float(r['p'][0])}


def _ols_b(y, X):
    """Koefisien OLS saja (tanpa t/p) — untuk putaran bootstrap per X.

    Dipakai di dalam putaran bootstrap supaya tidak menghitung galat
    baku/p 500 kali; titik estimasi tetap dari _reg_lokal.
    """
    y = np.asarray(y, float)
    X = np.asarray(X, float)
    A = np.column_stack([np.ones(len(y)), X])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    return coef[1:]


def _per_x_umum(model, h, spec, p, kode_nama, df):
    """Hasil mediasi LENGKAP per X untuk paralel/berjenjang X jamak (30Nov26).

    Diambil dari persamaan gabungan (koefisien parsial — X lain sudah
    dikendalikan di tiap persamaan) + tak_langsung per rantai (bootstrap),
    BUKAN dari mediasi satu-per-satu (yang akan memberi c' yang salah:
    c' harus dari persamaan Y ~ SEMUA X + mediator). Berjenjang PUN
    memakai persamaan penuh (M2 ~ SEMUA X + M1; Y ~ SEMUA X + M1 + M2)
    — angka kartu per-X SAMA dengan tabel gabungan di halaman yang sama.
    Dulu (40dcc81) berjenjang memakai persamaan rantai (M2~M1 saja,
    Y~X+M2 saja) karena persamaan penuh terbukti bias di n=150; itu
    membuat lencana "tercapai" mengukur rantai sementara angka SPSS-nya
    meleset (d rantai 0,467 lawan SPSS 0,359; c' rantai 0,092 lawan
    SPSS -0,002) — dua angka untuk jalur yang sama di satu halaman.
    Sejak perbaikan ini kalibrasi menargetkan persamaan penuh (bobot
    struktural dikompensasi naik sampai batas 2,0), jadi yang
    dikalibrasi = yang ditampilkan. Jalur via M1 saja (b1) dari
    persamaan penuh yang sama, seperti mediasi_berjenjang 1X.
    """
    xs = list(spec.get('xs') or [])
    if len(xs) < 2:
        return []
    pers = {}
    for eq in h.get('persamaan') or []:
        pers[eq['target']] = {k['nama']: k for k in eq.get('koef') or []
                              if not k.get('interaksi')}
    tak = {t['nama']: t for t in h.get('tak_langsung') or []}
    diminta_peta = spec.get('diminta') or {}

    def _koef(target, pred):
        k = (pers.get(target) or {}).get(pred) or {}
        return {'b': k.get('b'), 't': k.get('t'), 'p': k.get('p')}

    def _diminta(target, pred):
        kunci = diminta_peta.get((target, pred))
        return p.get(kunci) if kunci else None

    def _sig(pv):
        try:
            return float(pv) < 0.05
        except (TypeError, ValueError):
            return False

    nm_x = {k: kode_nama.get(k, k) for k in xs}
    nm_m1 = kode_nama.get('M1', 'M1')
    nm_m2 = kode_nama.get('M2', 'M2')
    nm_y = kode_nama.get('Y', 'Y')
    keluar = []
    for xi in xs:
        lain = [x for x in xs if x != xi]
        c = _koef_total(df, xi, lain, 'Y')
        c['ket'] = f"pengaruh {nm_x[xi]} → {nm_y} TANPA perantara (c)"
        cp = dict(_koef('Y', xi))
        cp['ket'] = (f"pengaruh {nm_x[xi]} → {nm_y} "
                     f"SETELAH perantara masuk (c')")
        cp['diminta'] = _diminta('Y', xi)
        if model == 'mediasi-paralel':
            a1 = dict(_koef('M1', xi))
            a1['ket'] = f"pengaruh {nm_x[xi]} → {nm_m1} (a1)"
            a1['diminta'] = _diminta('M1', xi)
            a2 = dict(_koef('M2', xi))
            a2['ket'] = f"pengaruh {nm_x[xi]} → {nm_m2} (a2)"
            a2['diminta'] = _diminta('M2', xi)
            b1 = dict(_koef('Y', 'M1'))
            b1['ket'] = f"pengaruh {nm_m1} → {nm_y} (b1)"
            b1['diminta'] = _diminta('Y', 'M1')
            b2 = dict(_koef('Y', 'M2'))
            b2['ket'] = f"pengaruh {nm_m2} → {nm_y} (b2)"
            b2['diminta'] = _diminta('Y', 'M2')
            j1 = tak.get(f'{xi}→M1→Y') or {}
            j2 = tak.get(f'{xi}→M2→Y') or {}
            jalur = [
                {'nama': f"{nm_x[xi]} → {nm_m1} → {nm_y}",
                 'b': j1.get('b'), 'lo': j1.get('lo'), 'hi': j1.get('hi'),
                 'signifikan': bool(j1.get('signifikan')),
                 'ket': f"a1 × b1 = {_angka_id(a1.get('b') or 0, 4)} × {_angka_id(b1.get('b') or 0, 4)}"},
                {'nama': f"{nm_x[xi]} → {nm_m2} → {nm_y}",
                 'b': j2.get('b'), 'lo': j2.get('lo'), 'hi': j2.get('hi'),
                 'signifikan': bool(j2.get('signifikan')),
                 'ket': f"a2 × b2 = {_angka_id(a2.get('b') or 0, 4)} × {_angka_id(b2.get('b') or 0, 4)}"},
            ]
            s1, s2 = jalur[0]['signifikan'], jalur[1]['signifikan']
            cp_sig = _sig(cp.get('p'))
            if s1 and s2:
                jenis = ('mediasi paralel penuh' if not cp_sig
                         else 'mediasi paralel parsial')
            elif s1:
                jenis = f'mediasi hanya via {nm_m1}'
            elif s2:
                jenis = f'mediasi hanya via {nm_m2}'
            else:
                jenis = 'tidak ada mediasi'
            total = (jalur[0]['b'] or 0) + (jalur[1]['b'] or 0)
            kalimat = (f"Pengaruh tak langsung via {nm_m1}: "
                       f"{_angka_id(jalur[0]['b'] or 0)} "
                       f"({'signifikan' if s1 else 'tidak signifikan'}); "
                       f"via {nm_m2}: {_angka_id(jalur[1]['b'] or 0)} "
                       f"({'signifikan' if s2 else 'tidak signifikan'}). "
                       f"Total tak langsung: {_angka_id(total)}.")
            entri = {'x': xi, 'nama': nm_x[xi], 'c': c, 'a1': a1, 'a2': a2,
                     'b1': b1, 'b2': b2, 'cp': cp, 'jalur': jalur,
                     'tidak_langsung': {'b': total,
                                        'signifikan': bool(s1 or s2),
                                        'ket': 'jumlah dua jalur via perantara'},
                     'jenis': jenis, 'kalimat': kalimat}
        else:  # mediasi-berjenjang — PERSAMAAN PENUH (lihat docstring):
            # a1/d/b1/b2/cp dibaca dari persamaan gabungan (h['persamaan'])
            # — angka yang SAMA dengan tabel gabungan di halaman yang sama
            # (M2 ~ SEMUA X + M1; Y ~ SEMUA X + M1 + M2, cara SPSS).
            # Matriks skor terbakukan (sekali, untuk bootstrap).
            dd = df[xs + ['M1', 'M2', 'Y']].dropna()
            arr = {c: dd[c].to_numpy(float) for c in dd.columns}
            n_bar = len(dd)
            kolom_x = [arr[xi]] + [arr[k] for k in lain]
            a1 = dict(_koef('M1', xi))
            a1['ket'] = f"pengaruh {nm_x[xi]} → {nm_m1} (a1)"
            a1['diminta'] = _diminta('M1', xi)
            d = dict(_koef('M2', 'M1'))
            d['ket'] = f"pengaruh {nm_m1} → {nm_m2} (d)"
            d['diminta'] = _diminta('M2', 'M1')
            cp = dict(_koef('Y', xi))
            cp['ket'] = (f"pengaruh {nm_x[xi]} → {nm_y} "
                         f"SETELAH perantara masuk (c')")
            cp['diminta'] = _diminta('Y', xi)
            b2 = dict(_koef('Y', 'M2'))
            b2['ket'] = f"pengaruh {nm_m2} → {nm_y} (b2)"
            b2['diminta'] = _diminta('Y', 'M2')
            b1 = dict(_koef('Y', 'M1'))
            b1['ket'] = f"pengaruh {nm_m1} → {nm_y} (b1)"
            # Bootstrap GABUNGAN (satu resampling untuk kedua jalur):
            # tiap putaran hitung ulang a1 (M1~X), d (M2~X+M1), b2/cp/b1
            # (Y~X+M1+M2); j1 = a1×b1, j2 = a1×d×b2.
            # Konstanta bootstrap sama dengan kaitan (500 putaran, seed 7).
            from app.hitung.kaitan import N_BOOTSTRAP, SEED_BOOTSTRAP
            rng = np.random.default_rng(SEED_BOOTSTRAP)
            dasar = np.arange(n_bar)
            n_boot = N_BOOTSTRAP
            j1s = np.empty(n_boot)
            j2s = np.empty(n_boot)
            x_m1 = np.column_stack(kolom_x)
            x_m2f = np.column_stack(kolom_x + [arr['M1']])
            x_yf = np.column_stack(kolom_x + [arr['M1'], arr['M2']])
            i_m1 = 1 + len(lain)
            for i in range(n_boot):
                idx = rng.choice(dasar, n_bar, replace=True)
                a1b = _ols_b(arr['M1'][idx], x_m1[idx])[0]
                db = _ols_b(arr['M2'][idx], x_m2f[idx])[i_m1]
                b2b = _ols_b(arr['Y'][idx], x_yf[idx])[-1]
                b1b = _ols_b(arr['Y'][idx], x_yf[idx])[i_m1]
                j1s[i] = a1b * b1b
                j2s[i] = a1b * db * b2b
            j1_b = float((a1.get('b') or 0) * (b1.get('b') or 0))
            j2_b = float((a1.get('b') or 0) * (d.get('b') or 0)
                         * (b2.get('b') or 0))
            j1_lo, j1_hi = np.percentile(j1s, [2.5, 97.5])
            j2_lo, j2_hi = np.percentile(j2s, [2.5, 97.5])
            jalur = [
                {'nama': f"{nm_x[xi]} → {nm_m1} → {nm_y}",
                 'b': j1_b, 'lo': float(j1_lo), 'hi': float(j1_hi),
                 'signifikan': bool(j1_lo > 0 or j1_hi < 0),
                 'ket': f"a1 × b1 = {_angka_id(a1.get('b') or 0, 4)} × {_angka_id(b1.get('b') or 0, 4)}"},
                {'nama': f"{nm_x[xi]} → {nm_m1} → {nm_m2} → {nm_y}",
                 'b': j2_b, 'lo': float(j2_lo), 'hi': float(j2_hi),
                 'signifikan': bool(j2_lo > 0 or j2_hi < 0),
                 'ket': (f"a1 × d × b2 = {_angka_id(a1.get('b') or 0, 4)} × "
                         f"{_angka_id(d.get('b') or 0, 4)} × {_angka_id(b2.get('b') or 0, 4)}")},
            ]
            s1, s2 = jalur[0]['signifikan'], jalur[1]['signifikan']
            sig = s1 or s2
            cp_sig = _sig(cp.get('p'))
            c_b = c.get('b') or 0
            cp_b = cp.get('b') or 0
            if not sig:
                jenis = 'tidak ada mediasi'
                kalimat = (f"Rantai {nm_x[xi]} → {nm_m1} → {nm_m2} → "
                           f"{nm_y} TIDAK meneruskan pengaruh (selang "
                           f"kepercayaan 95% kedua jalur melewati nol).")
            elif not cp_sig:
                jenis = 'mediasi penuh'
                kalimat = (f"Pengaruh {nm_x[xi]} terhadap {nm_y} berjalan "
                           f"SEPENUHNYA lewat {nm_m1} dan {nm_m2} — pengaruh "
                           f"langsungnya hilang setelah keduanya masuk.")
            else:
                jenis = 'mediasi parsial'
                kalimat = (f"Pengaruh {nm_x[xi]} terhadap {nm_y} SEBAGIAN "
                           f"lewat rantai {nm_m1} → {nm_m2}; pengaruh "
                           f"langsung masih ada tapi lebih kecil "
                           f"({_angka_id(cp_b)} < {_angka_id(c_b)}).")
            total = (jalur[0]['b'] or 0) + (jalur[1]['b'] or 0)
            entri = {'x': xi, 'nama': nm_x[xi], 'c': c, 'a1': a1, 'd': d,
                     'b1': b1, 'b2': b2, 'cp': cp, 'jalur': jalur,
                     'tidak_langsung': {'b': total, 'signifikan': bool(sig),
                                        'ket': 'jumlah DUA jalur '
                                               '(saling tumpang-tindih — '
                                               'bukan bagian)'},
                     'jenis': jenis, 'kalimat': kalimat}
        keluar.append(entri)
    return keluar


def _hasil_umum(model: str, df, spec: dict, p: dict, nama_lb: dict) -> dict:
    """Analisis untuk 8 varian via analisis_jalur_umum + simpulan."""
    from app.hitung.jalur_umum import analisis_jalur_umum
    h = analisis_jalur_umum(
        df, persamaan=spec['persamaan'],
        rantai=spec.get('rantai') or [],
        kondisional=spec.get('kondisional') or [])
    if not h.get('boleh'):
        raise ValueError(h.get('sebab', 'Analisis jalur gagal.'))
    # tempel nama ramah + β diminta ke tiap koefisien
    kode_nama = {k: nama_lb.get(kk, k) for kk, k in spec['roles']}
    # (30Nov26) hasil mediasi LENGKAP per X bila X jamak — dari persamaan
    # gabungan (parsial), sebelum nama diganti label (cocokkan pakai kode).
    if (spec.get('xs') and len(spec['xs']) > 1
            and model in ('mediasi-paralel', 'mediasi-berjenjang')):
        h['per_x'] = _per_x_umum(model, h, spec, p, kode_nama, df)
    peta_diminta = spec.get('diminta') or {}
    for eq in h['persamaan']:
        eq['nama_target'] = kode_nama.get(eq['target'], eq['target'])
        for kf in eq['koef']:
            kf['diminta'] = p.get(peta_diminta.get((eq['target'], kf['nama'])))
            if kf['interaksi']:
                x_, z_ = kf['nama'].split('×')
                kf['nama_panjang'] = (
                    f"{kode_nama.get(x_, x_)}×{kode_nama.get(z_, z_)}")
            else:
                kf['nama_panjang'] = kode_nama.get(kf['nama'], kf['nama'])
    # (1Des26, langkah 4) uji F simultan tiap persamaan + nama prediktor
    # ramah, F dihitung dari matriks lewat uji_f (cara ANOVA SPSS),
    # bukan dari R², supaya konsisten dengan R² yang sudah tampil.
    _fmap = _uji_f_persamaan(df, spec.get('persamaan') or [])
    for eq in h['persamaan']:
        eq['uji_f'] = _fmap.get(eq['target']) or {'bisa': False}
        eq['nama_pred'] = [(kf.get('nama_panjang') or kf.get('nama'))
                           for kf in eq.get('koef') or []]
    for r in h['tak_langsung']:
        for kk, k in spec['roles']:
            r['nama'] = r['nama'].replace(k, nama_lb.get(kk, k))
    # (15Des26) indeks mediasi termoderasi: nama ramah + arti satu kalimat
    _label_jenis = {
        'mediasi-termoderasi': 'Indeks mediasi termoderasi',
        'mediasi-termoderasi-bersyarat':
            'Indeks mediasi termoderasi bersyarat',
        'mediasi-termoderasi-ganda': 'Indeks mediasi termoderasi ganda',
    }
    _tingkat = {-1.0: 'rendah (−1 SD)', 0.0: 'sedang',
                1.0: 'tinggi (+1 SD)'}
    for ix in h.get('indeks_mediasi') or []:
        rantai_ramah = ix['rantai']
        for kk, k in sorted(spec['roles'], key=lambda t: -len(t[1])):
            rantai_ramah = rantai_ramah.replace(k, nama_lb.get(kk, k))
        z_ramah = kode_nama.get(ix['moderator'], ix['moderator'])
        ix['nama'] = (f"{_label_jenis.get(ix['jenis'], ix['jenis'])} · "
                      f"{rantai_ramah} · penguat {z_ramah}")
        if ix.get('lain'):
            ix['nama'] += ' · ' + ', '.join(
                f"{kode_nama.get(kk2, kk2)} "
                f"{_tingkat.get(vv, vv)}"
                for kk2, vv in ix['lain'].items())
        if ix['jenis'] == 'mediasi-termoderasi':
            ix['arti'] = (f"Setiap kenaikan 1 SD {z_ramah}, pengaruh tak "
                          f"langsung berubah sebesar nilai indeks ini. "
                          f"Signifikan berarti perubahan itu nyata, "
                          f"bukan kebetulan.")
        elif ix['jenis'] == 'mediasi-termoderasi-bersyarat':
            ix['arti'] = (f"Pada tingkat penguat tersebut, setiap "
                          f"kenaikan 1 SD {z_ramah} mengubah pengaruh "
                          f"tak langsung sebesar nilai indeks ini.")
        else:
            ix['arti'] = ("Indeks ini menguji apakah kekuatan moderasi "
                          "ikut berubah mengikuti penguat lainnya. "
                          "Signifikan berarti kedua penguat bekerja "
                          "bersama, bukan sendiri-sendiri.")
    jenis, kalimat = spec['simpulan'](p, h, nama_lb)
    h['jenis'] = jenis
    h['kalimat'] = kalimat
    return h


def _hasil_berjenjang(df, p: dict, nama_lb: dict) -> dict:
    """Bungkus kaitan.mediasi_berjenjang + β diminta untuk tabel."""
    from app.hitung import kaitan as _kaitan
    from app.hitung.berurutan import sk_mediasi_berjenjang
    h = _kaitan.mediasi_berjenjang(df, 'X', 'M1', 'M2', 'Y')
    if not h.get('boleh'):
        raise ValueError(h.get('sebab', 'Analisis jalur gagal.'))
    h['diminta'] = dict(p)
    # (1Des26, langkah 4) entri persamaan untuk uji F: kaitan.
    # mediasi_berjenjang (TERKUNCI) tidak mengembalikan 'persamaan',
    # jadi dirakit di sini dari skor df (persamaan PENUH cara SPSS:
    # M1 ~ X; M2 ~ X + M1; Y ~ X + M1 + M2).
    _sp_bj = [{'target': 'M1', 'pred': ['X']},
              {'target': 'M2', 'pred': ['X', 'M1']},
              {'target': 'Y', 'pred': ['X', 'M1', 'M2']}]
    _fm_bj = _uji_f_persamaan(df, _sp_bj)
    _nk_bj = {'X': nama_lb.get('x', 'X'), 'M1': nama_lb.get('m1', 'M1'),
              'M2': nama_lb.get('m2', 'M2'), 'Y': nama_lb.get('y', 'Y')}
    h['persamaan'] = [
        {'target': t, 'nama_target': _nk_bj[t], 'pred': pr,
         'nama_pred': [_nk_bj[c] for c in pr],
         'r2': (_fm_bj[t].get('r2') if _fm_bj[t].get('bisa') else None),
         'uji_f': _fm_bj[t]}
        for t, pr in (('M1', ['X']), ('M2', ['X', 'M1']),
                      ('Y', ['X', 'M1', 'M2']))]
    return h


def buat_data_jalur(model: str, n: int, params: dict, nama: dict,
                    skala: int = 5, alpha: float = 0.85,
                    mode: str = 'presisi', seed: int | None = None,
                    item_per=None, addon=None) -> dict:
    """Bangun data model jalur + ukur ulang HASILNYA SENDIRI (jujur).

    model  : 'mediasi' | 'moderasi'
    params : mediasi  -> {'a': X→M, 'b': M→Y, 'langsung': X→Y (c')}
             moderasi -> {'bx': X→Y, 'bz': Z→Y, 'interaksi': X×Z→Y}
    nama   : label ramah user, mis. {'x': 'Harga', 'm': 'Kepuasan',
             'y': 'Keputusan'}
    """
    import pandas as pd
    from app.hitung import kaitan as _kaitan
    from app.hitung.berurutan import sk_mediasi, sk_moderasi, sk_mediasi_berjenjang

    model = str(model or '').strip()
    _MODEL_JALUR = ('mediasi', 'moderasi') + tuple(VARIAN_JALUR.keys())
    if model not in _MODEL_JALUR:
        raise ValueError(f"Model jalur '{model}' belum didukung.")

    n = max(30, min(2000, int(n or 150)))
    skala = int(skala or 5)
    mode = mode if mode in ('presisi', 'natural', 'presisi_variasi') else 'presisi'
    alpha = min(0.95, max(0.60, float(alpha or 0.85)))
    seed_pakai = seed if seed is not None else 7
    params = dict(params or {})
    nama = dict(nama or {})

    def _batas(v, baku=0.0):
        return _angka_jalur(v, baku)

    def _label(kunci, baku):
        t = str(nama.get(kunci, '') or '').strip()
        return t[:40] if t else baku

    # X aktif untuk mediasi (30Nov26): satu X = kode 'X' (perilaku lama);
    # >1 X = 'X1'..'X8' sesuai nomornya. ip_x = jumlah butir per kode X
    # (untuk ditambal ke _ip_klien sesudah pemetaan kunci klien).
    # spek_umum = spek sintetis untuk analisis _hasil_umum (hanya bila
    # model mediasi lanjutan dipakai dengan X jamak).
    xs = ['X']
    ip_x = {}
    spek_umum = None
    # ukur_penuh = prediktor tambahan saat kalibrasi MENGUKUR (bukan saat
    # mengoreksi) — hanya berjenjang yang memakainya (lihat cabangnya):
    # persamaan SPSS-nya lebih lebar dari spek strukturalnya.
    ukur_penuh = None

    if model == 'mediasi':
        b = _batas(params.get('b'), 0.40)
        xs, ip_x = _x_jalur(item_per)
        # (30Nov26) target PER X: a_i dan langsung_i tiap X dari slidernya
        # sendiri (a1/a2/.../langsung1/langsung2/...); kunci bersama 'a' /
        # 'langsung' tetap diterima sebagai jatuh-bila-tidak-ada.
        a_per = _target_per_x(params, 'a', 0.50, xs)
        c_per = _target_per_x(params, 'langsung', 0.10, xs)
        jalur = sk_mediasi(a_per, b, langsung=c_per, m='M')
        interaksi = None
        konstruk = xs + ['M', 'Y']
        kode_x = xs + ['M']
        label_x = [(_label('x', k) if k in ('X', 'X1')
                    else _label(k.lower(), k)) for k in xs] \
            + [_label('m', 'M')]
        diminta = {'a': a_per[xs[0]], 'b': b, 'langsung': c_per[xs[0]]}
        for i, k in enumerate(xs, start=1):
            diminta[f'a{i}'] = a_per[k]
            diminta[f'langsung{i}'] = c_per[k]
        analisis_kind = 'mediasi'
        nama_lb = {'x': _label('x', 'X'), 'm': _label('m', 'M'),
                   'y': _label('y', 'Y')}
    elif model == 'moderasi':
        bx = _batas(params.get('bx'), 0.35)
        bz = _batas(params.get('bz'), 0.20)
        bi = _batas(params.get('interaksi'), 0.25)
        spek = sk_moderasi('X', 'Z', bx, bz, bi)
        jalur, interaksi = spek['jalur'], spek['interaksi']
        konstruk = ['X', 'Z', 'Y']
        kode_x = ['X', 'Z']
        label_x = [_label('x', 'X'), _label('z', 'Z')]
        diminta = {'bx': bx, 'bz': bz, 'interaksi': bi}
        analisis_kind = 'moderasi'
        nama_lb = {'x': _label('x', 'X'), 'z': _label('z', 'Z'),
                   'y': _label('y', 'Y')}
    elif model == 'mediasi-berjenjang':
        spec = VARIAN_JALUR[model]
        p = {k: _batas(params.get(k), dflt) for k, dflt, _ in spec['params']}
        xs, ip_x = _x_jalur(item_per)
        if len(xs) == 1:
            jalur = sk_mediasi_berjenjang('X', p['a1'], p['d'], p['b2'],
                                          langsung=p['langsung'], m1='M1', m2='M2')
            interaksi = None
            konstruk = ['X', 'M1', 'M2', 'Y']
            kode_x = ['X', 'M1', 'M2']
            label_x = [_label(kk, k) for kk, k in spec['roles'] if k != 'Y']
            diminta = p
            analisis_kind = 'berjenjang'
            nama_lb = {kk: _label(kk, dv)
                       for kk, dv in spec['nama_def'].items()}
            # (30Nov26) kalibrasi menargetkan PERSAMAAN PENUH (cara SPSS),
            # bukan rantai: M2 ~ X + M1 dan Y ~ X + M1 + M2. Galat ukur
            # butir melemahkan koefisien penuh; bobot struktural
            # dikompensasi naik (batas 2,0), target & toleransi tetap.
            ukur_penuh = {'M2': ['X', 'M1'], 'Y': ['X', 'M1', 'M2']}
        else:
            # X jamak (30Nov26): M1 dari SEMUA X, M2 hanya dari M1, Y dari
            # SEMUA X + M2. Analisis lewat jalur umum (koefisien parsial)
            # + render umum di klien (lihat d.banyak_x). Target PER X:
            # a1_i dan langsung_i dari slidernya sendiri.
            for i, _k in enumerate(xs, start=1):
                p[f'a1_{i}'] = _batas(params.get(f'a1_{i}'), p['a1'])
                p[f'langsung{i}'] = _batas(params.get(f'langsung{i}'),
                                            p['langsung'])
            jalur = [{'target': 'M1',
                      'dari': {k: p[f'a1_{i}']
                               for i, k in enumerate(xs, start=1)}},
                     {'target': 'M2', 'dari': {'M1': p['d']}},
                     {'target': 'Y',
                      'dari': {**{k: p[f'langsung{i}']
                                  for i, k in enumerate(xs, start=1)},
                               'M2': p['b2']}}]
            interaksi = None
            spek_umum = _spek_berjenjang_banyak_x(spec, xs)
            konstruk = [k for _kk, k in spek_umum['roles']]
            kode_x = [k for _kk, k in spek_umum['roles'] if k != 'Y']
            label_x = [_label(kk, k) for kk, k in spek_umum['roles']
                       if k != 'Y']
            diminta = p
            analisis_kind = 'umum'
            nama_lb = {kk: _label(kk, dv)
                       for kk, dv in spek_umum['nama_def'].items()}
            # (30Nov26) sama seperti 1X: kalibrasi menargetkan persamaan
            # penuh M2 ~ SEMUA X + M1 dan Y ~ SEMUA X + M1 + M2.
            ukur_penuh = {'M2': list(xs) + ['M1'],
                          'Y': list(xs) + ['M1', 'M2']}
    else:  # 8 varian generik
        spec = VARIAN_JALUR[model]
        p = {k: _batas(params.get(k), dflt) for k, dflt, _ in spec['params']}
        if model == 'mediasi-paralel':
            # X jamak (30Nov26): spek sintetis — tiap X jalurnya sendiri
            # (Xi -> M1 -> Y dan Xi -> M2 -> Y). 1 X = spek asli, tak berubah.
            # Target PER X (a1_i/a2_i/langsung_i) diisi di sini supaya
            # spek() dan peta diminta membacanya (lihat _spek_..._banyak_x).
            xs, ip_x = _x_jalur(item_per)
            if len(xs) > 1:
                spec = _spek_paralel_banyak_x(spec, xs)
                for i, _k in enumerate(xs, start=1):
                    p[f'a1_{i}'] = _batas(params.get(f'a1_{i}'), p['a1'])
                    p[f'a2_{i}'] = _batas(params.get(f'a2_{i}'), p['a2'])
                    p[f'langsung{i}'] = _batas(params.get(f'langsung{i}'),
                                                p['langsung'])
        spek_umum = spec
        jalur, interaksi = spec['spek'](p)
        # nama konstruk suku interaksi — CARA SAMA seperti spek_pembangun.py
        # (kalibrasi MENYALIN dict ini, jadi setdefault harus di sini supaya
        #  kolom interaksi bisa dibuang dari unduhan di bawah).
        for _it in (interaksi or []):
            _it.setdefault('sumber', f"{_it['x']}x{_it['z']}")
        konstruk = [k for _kk, k in spec['roles']]
        kode_x = [k for _kk, k in spec['roles'] if k != 'Y']
        label_x = [_label(kk, k) for kk, k in spec['roles'] if k != 'Y']
        diminta = p
        analisis_kind = 'umum'
        nama_lb = {kk: _label(kk, dv)
                   for kk, dv in spec['nama_def'].items()}

    # toleransi mengikuti mode (sama seperti buat_data())
    if mode == 'natural':
        tol, putaran = 0.40, 1
    else:  # 'presisi' & 'presisi_variasi' -> kalibrasi penuh
        tol, putaran = 0.02, 40

    # jumlah butir PER KONSTRUK (29Nov26): kunci klien huruf kecil
    # ('x','m','y',...) dipetakan dulu ke kode mesin ('X','M','Y',...).
    _ip_klien = ({_KUNCI_JALUR.get(str(k).lower(), str(k).upper()): v
                  for k, v in item_per.items()}
                 if isinstance(item_per, dict) else {})
    # X jamak mediasi (30Nov26): satu X yang datang sebagai 'x1' harus
    # tetap jadi kode 'X' — tambal hitungannya ke kunci 'X'.
    _ip_klien.update(ip_x)
    ip_butir = _normalisasi_item_per(_ip_klien, konstruk)

    kel = kalibrasi_per_jalur(
        jalur, n_resp=n, item_per=ip_butir, skala=skala,
        alpha_rentang=(alpha, alpha), toleransi=tol,
        maks_putaran=putaran, seed=seed_pakai,
        interaksi=interaksi, ukur_penuh=ukur_penuh)
    data = kel['data']

    # skor konstruk via _skor_item() = rata-rata item VALID (-1 = sel
    # kosong diabaikan), SAMA dengan skor_item() yang dipakai kalibrasi.
    # Prinsip: yang diukur saat kalibrasi = yang ditampilkan ke user.
    # Baris yang semua itemnya kosong menjadi NaN lalu dibuang kaitan.
    df = pd.DataFrame({k: _skor_item(data, k) for k in konstruk})

    # ── UKUR TERSTANDARDISASI (cara SPSS: koefisien beta) ──────────
    # Alasan (Wulan, 19Okt26): kaitan._reg menghitung OLS MENTAH (b dalam
    # satuan skor), sedangkan user menyetel koefisien TERSTANDARDISASI.
    # Tanpa pembakuan, "β diminta vs β terbaca" meleset jauh — terukur:
    # interaksi moderasi diminta 0,30 → terbaca 0,77 (Y tidak dibakukan
    # di kaitan.moderasi). Setelah dibakukan: b = β, sejajar dengan halaman
    # regresi (yang juga menampilkan β terstandardisasi). T/p/R²/CI/
    # simpulan TIDAK berubah (invariant terhadap standardisasi).
    # Catatan: /klinik menampilkan B mentah untuk data unggahan — sama
    # seperti kartu regresi klinik yang menampilkan kolom 'B', bukan 'β'.
    def _z(s):
        sd = float(s.std(ddof=1))
        return (s - s.mean()) / sd if sd > 0 else s * 0.0
    df = df.apply(_z)

    if analisis_kind == 'mediasi':
        # X jamak (30Nov26): X pertama = utama, X lain = kovariat yang
        # dikendalikan (pola ACC Bos 21Sep26, "Semua x masuk"). 1 X =
        # mediasi() biasa — mediasi_banyak_x mendelegasikan ke sana.
        hasil = (_kaitan.mediasi(df, 'X', 'M', 'Y') if len(xs) == 1
                 else _kaitan.mediasi_banyak_x(df, xs, 'M', 'Y'))
        # (30Nov26) hasil mediasi LENGKAP per X bila X jamak: tiap X
        # dihitung sebagai fokus (X lain kovariat) — sama lengkapnya
        # seperti X1 (a/c/cp/tidak_langsung/jenis/kalimat). `hasil`
        # sendiri TIDAK berubah (tetap fokus X1) supaya 1X dan klien
        # lama tidak terganggu.
        if len(xs) > 1:
            per_x = []
            for i, xi in enumerate(xs):
                rot = [xi] + [x for x in xs if x != xi]
                r = _kaitan.mediasi_banyak_x(df, rot, 'M', 'Y')
                r['nama'] = label_x[i]
                per_x.append(r)
            hasil['per_x'] = per_x
        # (1Des26, langkah 4) entri persamaan untuk uji F: kaitan.mediasi
        # (TERKUNCI) tidak mengembalikan 'persamaan', jadi dirakit di sini
        # dari skor df (cara SPSS: M ~ SEMUA X; Y ~ SEMUA X + M).
        _sp_med = [{'target': 'M', 'pred': list(xs)},
                   {'target': 'Y', 'pred': list(xs) + ['M']}]
        _fm_med = _uji_f_persamaan(df, _sp_med)
        _nk_med = {k: label_x[i] for i, k in enumerate(xs)}
        _nk_med['M'] = label_x[len(xs)]
        _nk_med['Y'] = nama_lb.get('y', 'Y')
        hasil['persamaan'] = [
            {'target': t, 'nama_target': _nk_med[t], 'pred': pr,
             'nama_pred': [_nk_med[c] for c in pr],
             'r2': (_fm_med[t].get('r2') if _fm_med[t].get('bisa') else None),
             'uji_f': _fm_med[t]}
            for t, pr in (('M', list(xs)), ('Y', list(xs) + ['M']))]
    elif analisis_kind == 'moderasi':
        hasil = _kaitan.moderasi(df, 'X', 'Z', 'Y')
    elif analisis_kind == 'berjenjang':
        hasil = _hasil_berjenjang(df, diminta, nama_lb)
    else:
        hasil = _hasil_umum(model, df, spek_umum or VARIAN_JALUR[model],
                            diminta, nama_lb)
    if not hasil.get('boleh'):
        raise ValueError(hasil.get('sebab', 'Analisis jalur gagal.'))
    # Kalimat/ket tampil dirapikan ke koma Indonesia (30Nov26): kalimat
    # dari kaitan.py yang terkunci ikut dirapikan di sini, bukan di sana.
    _rapikan_kalimat_hasil(hasil)

    # ── siapkan struktur unduhan (format SAMA seperti buat_data()) ──
    # Kolom SUKU INTERAKSI (mis. 'XxZ') TIDAK ikut diunduh — mahasiswa
    # menghitungnya sendiri di SPSS/SmartPLS (alur belajar yang benar;
    # kalau sudah jadi kolom, mahasiswa bingung "ini variabel apa").
    for _it in (interaksi or []):
        _nm_suku = _it.get('sumber')
        if _nm_suku and _nm_suku in data['item']:
            del data['item'][_nm_suku]
    kolom = []
    for nm in data['item']:
        for i in range(data['item'][nm].shape[1]):
            kolom.append(f'{nm}{i+1}')
    pratinjau = [[int(data['item'][nm][i, j])
                  for nm in data['item']
                  for j in range(data['item'][nm].shape[1])]
                 for i in range(min(6, n))]
    kolom_pls = _header_pls({'kolom': kolom, 'nama_x': label_x,
                             'kode_x': kode_x})

    galat_maks = float(kel.get('galat_maks', 0.0) or 0.0)
    hasil_jalur = {'model': model, 'n': n, 'diminta': diminta,
                   'hasil': hasil,
                   'nama': {k: _label(k, k.upper()) for k in nama_lb},
                   'galat_maks': galat_maks,
                   'tercapai': bool(kel.get('tercapai', False)),
                   'mode': mode,
                   'banyak_x': len(xs) > 1,
                   'kolom': kolom, 'kolom_pls': kolom_pls,
                   'jumlah_item': len(kolom), 'pratinjau': pratinjau,
                   'nama_x': label_x, 'kode_x': kode_x,
                   'data': data}
    # addon mode penelitian (29Nov26): hanya mengotori data UNDUHAN +
    # quality gate; koefisien & pratinjau di atas tetap dari data bersih.
    if addon:
        _terapkan_addon(hasil_jalur, addon, skala, seed_pakai)
    return hasil_jalur


# ── simpan hasil terakhir untuk unduhan ─────────────────────────────────
# ⚠️ Disimpan ke BERKAS, bukan hanya memori: kalau server restart atau ada
# beberapa pekerja (uvicorn worker), memori proses bisa berbeda → unduhan 404.
#
# SESI ANONIM (keputusan Bos 22Okt26): simpanan DIPISAH per sesi browser
# (cookie sl_sesi berisi kode acak, tanpa login). Dulu satu simpanan
# bersama untuk semua pengunjung → dua mahasiswa generate berbarengan,
# unduhan bisa TERTUKAR (yang turun data orang lain). Sekarang berkasnya
# terakhir_<sesi>.pkl; tanpa sesi sah → terakhir.pkl bersama (perilaku
# lama, hanya untuk klien tanpa cookie).
_TERAKHIR_PER_SESI = {}
_SWEEP = {'waktu': 0.0}
_BATAS_BERKAS_SESI = 300     # jumlah berkas sesi terbanyak yang disimpan
_BATAS_CACHE_SESI = 100      # entri terbanyak di cache memori cadangan


def _tampung(k, d) -> None:
    """Taruh ke cache memori DENGAN batas (BUG-4 review 22Okt26: dulu
    dict ini tidak pernah dibersihkan — tumbuh selama container hidup.
    Cache hanya cadangan bila berkas gagal dibaca, jadi membuang yang
    paling lama aman.)"""
    _TERAKHIR_PER_SESI[k] = d
    while len(_TERAKHIR_PER_SESI) > _BATAS_CACHE_SESI:
        _TERAKHIR_PER_SESI.pop(next(iter(_TERAKHIR_PER_SESI)), None)


def _kunci_sesi(sesi) -> str:
    import re
    return sesi if sesi and re.fullmatch(r'[a-f0-9]{32}', str(sesi)) else ''


def _berkas_terakhir(sesi=None):
    from pathlib import Path
    d = Path('/app/data')
    if not d.exists():
        d = Path(__file__).resolve().parent.parent / 'data'
    d.mkdir(parents=True, exist_ok=True)
    k = _kunci_sesi(sesi)
    return d / (f'terakhir_{k}.pkl' if k else 'terakhir.pkl')


def _sapu_sesi_lama(folder) -> None:
    """Hapus berkas sesi berumur > 7 hari; jalan paling sering 1 jam sekali."""
    import time
    now = time.time()
    if now - _SWEEP['waktu'] < 3600:
        return
    _SWEEP['waktu'] = now
    batas = now - 7 * 24 * 3600
    try:
        for f in folder.glob('terakhir_*.pkl'):
            try:
                if f.stat().st_mtime < batas:
                    f.unlink()
            except OSError:
                pass
    except OSError:
        pass
    # Batas JUMLAH (BUG-3 review agen Bos 22Okt26): umur saja tidak cukup
    # — 1.000 mahasiswa dalam 7 hari berarti 1.000 berkas menumpuk.
    # Sisakan yang terbaru; entri cache memorinya ikut dibuang.
    try:
        sisa = sorted(folder.glob('terakhir_*.pkl'),
                      key=lambda f: f.stat().st_mtime, reverse=True)
        for f in sisa[_BATAS_BERKAS_SESI:]:
            try:
                f.unlink()
                _TERAKHIR_PER_SESI.pop(f.name[len('terakhir_'):-len('.pkl')], None)
            except OSError:
                pass
    except OSError:
        pass


def simpan_terakhir(d: dict, sesi=None) -> None:
    import os
    import pickle
    k = _kunci_sesi(sesi) or '__bersama'
    _tampung(k, d)
    berkas = _berkas_terakhir(sesi)
    # Tulis atomik (berkas sementara lalu ganti nama): unduhan yang datang
    # bersamaan dengan generate tidak membaca berkas setengah tertulis.
    tmp = berkas.with_name(berkas.name + '.tmp')
    with open(tmp, 'wb') as f:
        pickle.dump(d, f, protocol=5)
    os.replace(tmp, berkas)
    _sapu_sesi_lama(berkas.parent)


def ambil_terakhir(sesi=None) -> dict:
    """Selalu baca dari BERKAS sesi itu — jangan percaya cache memori.

    BUG (temuan Bos 22Okt26): dulu cache memori diisi sekali saat unduhan
    pertama lalu TIDAK PERNAH diperbarui, sedangkan simpan_terakhir hanya
    menulis berkas. Akibatnya mahasiswa mengubah setelan, membuat data
    baru, lalu mengunduh — yang turun tetap data PERTAMA selamanya.
    Sekarang berkas adalah satu-satunya sumber kebenaran (memang itu
    alasan penyimpanan berkas dipilih: aman lintas pekerja); memori
    hanya cadangan bila berkas gagal dibaca."""
    import pickle
    k = _kunci_sesi(sesi) or '__bersama'
    p = _berkas_terakhir(sesi)
    if p.exists():
        try:
            with open(p, 'rb') as f:
                _tampung(k, pickle.load(f))
            return _TERAKHIR_PER_SESI[k]
        except Exception:                      # noqa: BLE001
            pass
    return _TERAKHIR_PER_SESI.get(k) or {}


def _baris(d: dict):
    """Hasilkan baris data sebagai list nilai (item demi item).

    Baris mengikuti URUTAN d['kolom'] (bukan urutan dict item) supaya
    kolom demografi — yang disimpan TERPISAH di data['demografi'] karena
    nilainya string — tetap sejajar dengan kepalanya di CSV/Excel.
    (Produksi 500 di titik ini: demografi ikut masuk data['item'] lalu
    dipaksa int() di sini.)
    """
    data = d['data']
    item = data.get('item') or {}
    demo = data.get('demografi') or {}
    peta = {}
    for nm, mat in item.items():
        for j in range(mat.shape[1]):
            peta[f'{nm}{j + 1}'] = (nm, j)
    for i in range(d['n']):
        baris = []
        for kol in d['kolom']:
            if kol in demo:
                baris.append(demo[kol][i])
            elif kol in peta:
                nm, j = peta[kol]
                baris.append(int(item[nm][i, j]))
            else:
                baris.append('')
        yield baris


def _header_ramah(d: dict) -> list[str]:
    """Nama kolom berkas unduhan — memakai nama variabel dari user.

    Contoh: X11, X12, X13 → 'X1_Tingkat_Edukasi_1', ...
    Tanda spasi diganti garis bawah supaya AMAN dibaca SPSS/SmartPLS
    (SPSS menolak nama kolom berspasi).
    """
    nama_x = d.get('nama_x') or []
    kode_x = d.get('kode_x') or []
    peta = {}
    for k, n in zip(kode_x, nama_x):
        bersih = ''.join(c if (c.isalnum() or c in '-_') else '_' for c in n)
        bersih = bersih.strip('_') or k
        peta[k] = bersih[:40]

    hasil = []
    for kol in d['kolom']:
        cocok = None
        for k in kode_x:
            if kol.startswith(k) and kol[len(k):].isdigit():
                cocok = k
                break
        if cocok:
            nomor = kol[len(cocok):]
            hasil.append(f"{peta.get(cocok, cocok)}_{nomor}")
        else:
            hasil.append(kol)
    return hasil


def _kode_pendek(kol: str) -> str:
    """Ubah nama kolom panjang → KODE PENDEK konvensi SmartPLS.

    KENAPA ADA (permintaan Bos, Tahap 1 · 19Sep26):
    SmartPLS memakai KODE PENDEK (KP1, H1, Y1) sebagai nama indikator,
    sedangkan SPSS memakai NAMA PANJANG yang mudah dibaca.
    Bos: "Format unduhan = PILIHAN: Unduh untuk SPSS (nama panjang) /
    Unduh untuk PLS (kode pendek)."

    Cara kerja: ambil HURUF AWAL tiap kata + nomor item.
        'Harga_1'                       → 'H1'
        'Kualitas_Produk_2'             → 'KP2'
        'X1_Tingkat_Edukasi_1'          → 'XTE1'
        'Y1'                            → 'Y1'      (sudah pendek, biarkan)
        'skor_M'                        → 'M'       (kata 'skor' dibuang)

    ⚠️ ATURAN: kalau hasilnya kosong/bentrok, JANGAN mengarang —
    biarkan nama aslinya dipakai. Kode pendek yang salah lebih berbahaya
    daripada nama panjang yang benar.
    """
    bersih = kol.strip()
    if not bersih:
        return kol

    # Pisahkan jadi kata + nomor di ujung.
    # 'Kualitas_Produk_2' → kata ['Kualitas','Produk'], nomor '2'
    cocok = re.match(r'^(.+?)[_\s-]*(\d+)?$', bersih)
    if not cocok:
        return kol
    inti, nomor = cocok.group(1), cocok.group(2) or ''

    kata = [w for w in re.split(r'[_\s-]+', inti) if w]
    # Buang kata umum yang bukan nama konstruk.
    BUANG = {'skor', 'total', 'mean', 'rerata', 'item', 'score'}
    kata = [w for w in kata if w.lower() not in BUANG] or kata
    if not kata:
        return kol

    # ⚠️ CACAT YANG DIPERBAIKI 19Sep26 (terukur dari uji fungsi langsung):
    # aturan pertama "satu kata → pakai apa adanya" SALAH untuk nama konstruk.
    #   'Harga_1'   → keluar 'Harga1'  padahal SmartPLS pakai 'H1'
    #   'Promosi_3' → keluar 'Pro3'    padahal harus 'P3'
    # AKAR: nama konstruk SATU KATA tetap perlu disingkat jadi HURUF AWAL,
    # sama seperti konstruk banyak kata. Yang TIDAK boleh disingkat hanya
    # kode yang MEMANG sudah pendek (Y1, M, XTE1).
    if len(kata) == 1:
        dasar = kata[0]
        # Kalau sudah pendek (≤3 huruf) ATAU sudah memuat angka (kode buatan
        # user seperti X1/Y1), biarkan apa adanya — jangan diubah.
        if len(dasar) <= 3 or any(c.isdigit() for c in dasar):
            pass  # pakai apa adanya
        else:
            # Huruf awal saja (konvensi SmartPLS): Harga → H, Promosi → P
            dasar = dasar[0].upper()
    else:
        # Banyak kata: ambil HURUF AWAL tiap kata → 'Kualitas Produk' = 'KP'
        dasar = ''.join(w[0] for w in kata if w).upper()

    return f"{dasar}{nomor}"


def _header_pls(d: dict) -> list[str]:
    """Header untuk SmartPLS — KODE PENDEK, dan WAJIB unik.

    ⚠️ KENAPA dicek unik: dua kolom berbeda bisa menghasilkan kode sama
    (mis. 'Kualitas_Produk_1' dan 'Kualitas_Pelayanan_1' → 'KP1').
    SmartPLS MENOLAK berkas dengan nama kolom kembar. Kalau bentrok,
    Wulan beri akhiran angka (KP1, KP1b, KP1c) supaya berkas tetap sah
    — dan itu lebih baik daripada gagal impor.
    """
    hasil = []
    terpakai = {}
    for kol in _header_ramah(d):
        kode = _kode_pendek(kol)
        if kode in terpakai:
            terpakai[kode] += 1
            # KP1 → KP1b, KP1c, ... (hindari '_2' yang bisa disangka item)
            akhiran = chr(ord('a') + terpakai[kode] - 1)
            kode = f"{kode}{akhiran}"
        else:
            terpakai[kode] = 1
        hasil.append(kode)
    return hasil


def ke_csv(d: dict, untuk: str = 'spss', pemisah: str = ',') -> bytes:
    """CSV siap impor.

    untuk   : 'spss' → nama PANJANG ('Kualitas_Produk_1')
              'pls'  → kode PENDEK  ('KP1') — konvensi SmartPLS
    pemisah : ',' atau ';' — Windows berbahasa Indonesia sering butuh ';'
              (Excel Indonesia memakai koma sebagai pemisah DESIMAL,
               jadi kalau kolom dipisah koma juga, berkas terbaca 1 kolom).
    """
    judul = _header_pls(d) if untuk == 'pls' else _header_ramah(d)
    buf = io.StringIO()
    buf.write(pemisah.join(judul) + '\n')
    for baris in _baris(d):
        # -1 = sel kosong (konvensi internal). Di SPSS/SmartPLS harus jadi
        # sel KOSONG (SYSMIS/missing) — bukan angka -1. (Wulan, 19Okt26)
        buf.write(pemisah.join('' if v == -1 else str(v)
                               for v in baris) + '\n')
    return buf.getvalue().encode('utf-8')


def ke_xlsx(d: dict, untuk: str = 'spss') -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Data Penelitian'
    ws.append(_header_pls(d) if untuk == 'pls' else _header_ramah(d))
    for baris in _baris(d):
        # -1 = sel kosong → None = sel kosong di Excel (SYSMIS di SPSS,
        # missing di SmartPLS). (Wulan, 19Okt26)
        ws.append([None if v == -1 else v for v in baris])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
