"""Analis jalur UMUM untuk varian mediasi/moderasi lanjutan (Wulan, 19Okt26).

Fungsi bespoke di kaitan.py (mediasi, moderasi, mediasi_berjenjang) TERBUKTI
BENAR dan dilindungi gerbang — JANGAN diubah/diutak-atik. Modul ini menangani
varian yang analisnya BELUM ADA: mediasi paralel & campuran, moderasi dual,
moderasi jalur-a / jalur-b / keduanya / 3jalur, dan gabungan.

Prinsip (SAMA seperti kaitan.py):
  - df SUDAH terstandardisasi (z-score) oleh pemanggil — koefisien OLS = beta.
  - Suku interaksi = Xs × Zs (cara kaitan.moderasi — menghindari
    multikolinearitas palsu).
  - OLS + t/p cara kaitan._reg.
  - Pengaruh tak langsung = hasil kali koefisien sepanjang rantai,
    selang kepercayaan via bootstrap (cara kaitan.mediasi).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .kaitan import _reg, _std, AMBANG_P

N_BOOT = 500
SEED_BOOT = 721


def _siapkan(df: pd.DataFrame, kolom: list[str]):
    """Ambil kolom sebagai matriks numpy bersih (drop baris tak lengkap)."""
    d = df[kolom].apply(pd.to_numeric, errors='coerce').dropna()
    return d


def analisis_jalur_umum(df: pd.DataFrame, persamaan: list[dict],
                        rantai: list[dict] | None = None,
                        kondisional: list[dict] | None = None,
                        n_boot: int = N_BOOT,
                        seed: int = SEED_BOOT) -> dict:
    """Estimasi persamaan struktural generik + pengaruh tak langsung.

    persamaan: [{'target': 'M1', 'pred': ['X'],
                 'interaksi': [{'x': 'X', 'z': 'Z'}]}, ...]
      - 'pred': prediktor utama (efek langsung).
      - 'interaksi': tiap suku dibentuk Xs×Zs, masuk ke persamaan yang sama.
    rantai: [{'nama': 'X→M1→Y', 'jalur': ['X', 'M1', 'Y']}, ...]
      - pengaruh tak langsung = kali koefisien sepanjang rantai (bootstrap).
    kondisional: [{'nama': 'Z rendah (-1 SD)', 'rantai': ['X','M','Y'],
                   'mod': {('X','M'): ('X','Z', -1.0)}}]
      - pengaruh tak langsung BERSYARAT untuk mediasi termoderasi:
        tiap sisi rantai boleh diganti koefisien kondisional
        b_utama + b_int × nilai_z.
    """
    rantai = rantai or []
    kondisional = kondisional or []

    butuh = set()
    for p in persamaan:
        butuh.add(p['target'])
        butuh.update(p.get('pred', []))
        for it in p.get('interaksi', []):
            butuh.update([it['x'], it['z']])
    d = _siapkan(df, sorted(butuh))
    n = len(d)
    if n < 20:
        return {'boleh': False,
                'sebab': f'Setelah dibersihkan tinggal {n} baris. '
                         f'Butuh minimal 20 baris.'}
    arr = {c: d[c].to_numpy(float) for c in d.columns}
    std = {c: _std(v) for c, v in arr.items()}

    def rancang(pred: list[str], interaksi: list[dict]):
        """Matriks desain + nama kolom: prediktor lalu suku interaksi."""
        kol, nama = [], []
        for c in pred:
            kol.append(std[c]); nama.append(c)
        for it in interaksi:
            kol.append(std[it['x']] * std[it['z']])
            nama.append(f"{it['x']}×{it['z']}")
        return np.column_stack(kol), nama

    # ── 1. tiap persamaan: OLS penuh (+interaksi) & tereduksi (tanpa) ──
    hasil_eq = []
    for p in persamaan:
        t, pred = p['target'], list(p.get('pred', []))
        its = list(p.get('interaksi', []))
        Xf, nm_f = rancang(pred, its)
        Xr, nm_r = rancang(pred, [])
        yv = std[t]
        rf = _reg(yv, Xf)
        rr = _reg(yv, Xr)
        koef = []
        for i, nm in enumerate(nm_f):
            koef.append({'nama': nm, 'b': float(rf['b'][i]),
                         't': float(rf['t'][i]), 'p': float(rf['p'][i]),
                         'interaksi': i >= len(pred)})
        hasil_eq.append({
            'target': t, 'r2': float(rf['r2']),
            'r2_tanpa_interaksi': float(rr['r2']) if its else None,
            'delta_r2': float(rf['r2'] - rr['r2']) if its else None,
            'koef': koef,
        })

    # peta cepat: (dari, ke) -> koefisien pada data penuh
    def ambil(ke: str, dari: str) -> float:
        for eq in hasil_eq:
            if eq['target'] == ke:
                for k in eq['koef']:
                    if k['nama'] == dari and not k['interaksi']:
                        return k['b']
        return float('nan')

    def efek_rantai(jalur: list[str], ganti: dict | None = None) -> float:
        """Hasil kali koefisien sepanjang rantai (dengan modifikasi kondisional)."""
        ganti = ganti or {}
        total = 1.0
        for a, b_ in zip(jalur[:-1], jalur[1:]):
            if (a, b_) in ganti:
                total *= ganti[(a, b_)]
            else:
                total *= ambil(b_, a)
        return total

    # ── 2. pengaruh tak langsung + bootstrap ──
    def bootstrap(fx):
        rng = np.random.default_rng(seed)
        base = np.arange(n)
        vals = np.empty(n_boot)
        for i in range(n_boot):
            idx = rng.choice(base, n, replace=True)
            vals[i] = fx(idx)
        lo, hi = np.percentile(vals, [2.5, 97.5])
        return float(vals.mean()), float(lo), float(hi)

    def efek_boot(jalur: list[str], ganti_idx=None):
        # ganti_idx: {(a,b): (x_int, z_int, nilai_z)} untuk sisi termoderasi
        def satu(idx):
            tot = 1.0
            for a, b_ in zip(jalur[:-1], jalur[1:]):
                # cari persamaan target b_ (prediktor + suku interaksi)
                eq = next(e for e in hasil_eq if e['target'] == b_)
                pred = [k['nama'] for k in eq['koef'] if not k['interaksi']]
                its = []
                for k in eq['koef']:
                    if k['interaksi']:
                        x_, z_ = k['nama'].split('×')
                        its.append({'x': x_, 'z': z_})
                cols, _nm = [], []
                for c in pred:
                    cols.append(_std(arr[c][idx])); _nm.append(c)
                for it in its:
                    cols.append(_std(arr[it['x']][idx]) * _std(arr[it['z']][idx]))
                    _nm.append(f"{it['x']}×{it['z']}")
                Xb = np.column_stack(cols)
                yb = _std(arr[b_][idx])
                rb = _reg(yb, Xb)
                peta = dict(zip(_nm, rb['b']))
                if ganti_idx and (a, b_) in ganti_idx:
                    xi, zi, zv = ganti_idx[(a, b_)]
                    k_int = f"{xi}×{zi}"
                    tot *= float(peta[a] + peta.get(k_int, 0.0) * zv)
                else:
                    tot *= float(peta[a])
            return tot
        return satu

    tak_langsung = []
    for r in rantai:
        b = efek_rantai(r['jalur'])
        mean, lo, hi = bootstrap(efek_boot(r['jalur']))
        tak_langsung.append({
            'nama': r['nama'], 'b': float(b),
            'lo': lo, 'hi': hi,
            'signifikan': bool((lo > 0 and hi > 0) or (lo < 0 and hi < 0)),
        })

    kond = []
    for k in kondisional:
        g = {}
        for (a, b_), (xi, zi, zv) in k['mod'].items():
            eq = next(e for e in hasil_eq if e['target'] == b_)
            peta = {c['nama']: c['b'] for c in eq['koef']}
            g[(a, b_)] = float(peta[a] + peta.get(f"{xi}×{zi}", 0.0) * zv)
        b = efek_rantai(k['jalur'], g)
        kond.append({'nama': k['nama'], 'b': float(b)})

    # ── 3. indeks mediasi termoderasi (ala SmartPLS 4.1.2.4) ──────────
    # Pengaruh tak langsung ditulis sebagai polinomial terhadap moderator:
    # tiap sisi rantai berbentuk b0 + b1*Z (+ b2*W), hasil kalinya
    # polinomial. Indeks = turunan polinomial itu:
    #   - mediasi termoderasi          : turunan thd satu-satunya moderator
    #     (jalur a: ia*b ; jalur b: a*ib ; rantai panjang: hasil kali
    #     koefisien lain dikali koefisien interaksi).
    #   - mediasi termoderasi bersyarat: turunan thd satu moderator yang
    #     dinilai pada tingkat moderator lain (-1/0/+1 SD), untuk model
    #     dua moderator atau satu moderator di kedua jalur.
    #   - mediasi termoderasi ganda    : turunan silang (dua moderator:
    #     ia*ib ; satu moderator di kedua jalur: 2*ia*ib, yaitu perubahan
    #     indeks bersyarat per 1 SD moderator).
    # Bootstrap memakai urutan resample yang sama (seed sama) dengan
    # pengaruh tak langsung, supaya selangnya konsisten.
    peta_penuh = {(eq['target'], k['nama']): k['b']
                  for eq in hasil_eq for k in eq['koef']}

    def peta_boot(idx):
        peta = {}
        for eq in hasil_eq:
            pred = [k['nama'] for k in eq['koef'] if not k['interaksi']]
            its = []
            for k in eq['koef']:
                if k['interaksi']:
                    x_, z_ = k['nama'].split('×')
                    its.append({'x': x_, 'z': z_})
            cols, nm = [], []
            for c in pred:
                cols.append(_std(arr[c][idx])); nm.append(c)
            for it in its:
                cols.append(_std(arr[it['x']][idx])
                            * _std(arr[it['z']][idx]))
                nm.append(f"{it['x']}×{it['z']}")
            rb = _reg(_std(arr[eq['target']][idx]),
                      np.column_stack(cols))
            for nama_k, b_k in zip(nm, rb['b']):
                peta[(eq['target'], nama_k)] = float(b_k)
        return peta

    def polinomial(peta, jalur):
        poli = {(): 1.0}
        for a, b_ in zip(jalur[:-1], jalur[1:]):
            bentuk = {(): peta.get((b_, a), float('nan'))}
            eq = next(e for e in hasil_eq if e['target'] == b_)
            for k in eq['koef']:
                if k['interaksi']:
                    x_, z_ = k['nama'].split('×')
                    if x_ == a:
                        bentuk[(z_,)] = peta.get((b_, k['nama']), 0.0)
            hasil = {}
            for mon1, c1 in poli.items():
                for mon2, c2 in bentuk.items():
                    mon = tuple(sorted(mon1 + mon2))
                    hasil[mon] = hasil.get(mon, 0.0) + c1 * c2
            poli = hasil
        return poli

    def turunan(poli, z):
        hasil = {}
        for mon, c in poli.items():
            if z in mon:
                sisa = list(mon)
                sisa.remove(z)
                kunci = tuple(sisa)
                hasil[kunci] = hasil.get(kunci, 0.0) + c * mon.count(z)
        return hasil

    def nilai_poli(poli, nilai):
        total = 0.0
        for mon, c in poli.items():
            suku = c
            for z in mon:
                suku *= nilai.get(z, 0.0)
            total += suku
        return total

    indeks = []
    for r in rantai:
        poli = polinomial(peta_penuh, r['jalur'])
        moderator = []
        for mon in poli:
            for z in mon:
                if z not in moderator:
                    moderator.append(z)
        if not moderator:
            continue
        derajat = max(len(mon) for mon in poli)
        spek = []  # (jenis, moderator, nilai_lain, fungsi polinomial)
        if len(moderator) == 1 and derajat == 1:
            z = moderator[0]
            spek.append(('mediasi-termoderasi', z, {},
                         lambda pl, z=z: nilai_poli(turunan(pl, z), {})))
        elif len(moderator) == 1:
            z = moderator[0]
            for tingkat in (-1.0, 0.0, 1.0):
                spek.append(('mediasi-termoderasi-bersyarat', z,
                             {z: tingkat},
                             lambda pl, z=z, t=tingkat:
                             nilai_poli(turunan(pl, z), {z: t})))
            spek.append(('mediasi-termoderasi-ganda', z, {},
                         lambda pl, z=z:
                         nilai_poli(turunan(turunan(pl, z), z), {})))
        else:
            for z in moderator:
                lain = [w for w in moderator if w != z]
                for tingkat in (-1.0, 0.0, 1.0):
                    nilai_lain = {w: tingkat for w in lain}
                    spek.append(('mediasi-termoderasi-bersyarat', z,
                                 nilai_lain,
                                 lambda pl, z=z, nl=nilai_lain:
                                 nilai_poli(turunan(pl, z), nl)))
            z1, z2 = moderator[0], moderator[1]
            spek.append(('mediasi-termoderasi-ganda', z1, {z2: None},
                         lambda pl, z1=z1, z2=z2:
                         nilai_poli(turunan(turunan(pl, z1), z2), {})))
        # peta koefisien tiap resample dihitung sekali, dipakai semua indeks
        rng = np.random.default_rng(seed)
        base = np.arange(n)
        peta_resample = [peta_boot(rng.choice(base, n, replace=True))
                         for _ in range(n_boot)]
        poli_resample = [polinomial(pb, r['jalur'])
                         for pb in peta_resample]
        for jenis, z, nilai_lain, fungsi in spek:
            b = float(fungsi(poli))
            vals = np.array([fungsi(pl) for pl in poli_resample])
            lo, hi = np.percentile(vals, [2.5, 97.5])
            indeks.append({
                'jenis': jenis, 'rantai': r['nama'], 'moderator': z,
                'lain': {k: v for k, v in nilai_lain.items()
                         if v is not None},
                'b': b, 'lo': float(lo), 'hi': float(hi),
                'signifikan': bool((lo > 0 and hi > 0)
                                   or (lo < 0 and hi < 0)),
            })

    return {'boleh': True, 'n': n, 'persamaan': hasil_eq,
            'tak_langsung': tak_langsung, 'kondisional': kond,
            'indeks_mediasi': indeks}
