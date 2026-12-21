#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Neu caiguda acumulada al Pirineu, sumant les primeres 12 h de cada passada de l'ECMWF.

Cada passada (00z i 12z) cobreix 12 h amb la seva previsió més curta, que és la més
fiable. Encadenant-les des de l'inici de temporada surt la neu nova caiguda dia a dia,
retallada amb la cota de neu i l'MDT igual que a neu_pirineu.py.

  - Els camps del model de cada passada (precipitació i cota Tw=0 °C, a la malla de
    0,25°) es guarden a dades/historic/AAAAMMDDHH.npz. Són molt petits i, si mai canvia
    el mètode, es poden tornar a processar sense baixar res.
  - Si falten passades (primera execució, o un dia que no va funcionar), les baixa de
    l'arxiu de l'ECMWF, amb un límit de temps per execució (--temps-max).

Atenció: és neu CAIGUDA segons el model. No té en compte la fusió, el vent ni
l'assentament, així que no és el gruix que hi ha a terra.

Sortides (a dades/):
  neu_acum_7d.tif, neu_acum_temporada.tif   neu caiguda (cm)
  neu_prevista.gpkg                         capes neu_acum_7d i neu_acum_temporada
  acumulada.json                            període, passades i resum per sectors

Ús:  python acumulada.py [--inici 2026-11-01] [--temps-max 1200]
"""
import argparse
import datetime as dt
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from osgeo import gdal, osr

import neu_pirineu as nm

FR_ACUM = [1, 10, 25, 50, 75, 100, 150, 200, 300, 400]
DIES_RECENTS = 7


def inici_temporada(avui):
    any_ = avui.year if avui.month >= 9 else avui.year - 1
    return dt.datetime(any_, 11, 1)


def nom(run):
    return run.strftime("%Y%m%d%H")


def baixa_passada(run, tmp, path):
    """Guarda la precipitació i la cota Tw=0 dels intervals 0-6 h i 6-12 h de la passada."""
    a6, gt = nm.baixa_pas(run, 6, tmp)
    a12, _ = nm.baixa_pas(run, 12, tmp)
    c6, c12 = nm.cota_tw0(a6), nm.cota_tw0(a12)
    tp6, tp12 = a6[("tp", "")], a12[("tp", "")]
    dp = np.stack([np.maximum(tp6, 0), np.maximum(tp12 - tp6, 0)]).astype(np.float32)
    cota = np.stack([c6, 0.5 * (c6 + c12)]).astype(np.float32)
    np.savez_compressed(path + ".tmp.npz", dp=dp, cota=cota, gt=np.array(gt))
    os.replace(path + ".tmp.npz", path)


def a_malla_n(malla, arrs, gt_src, alg):
    """Com Malla.a_malla, però amb moltes bandes alhora (molt més ràpid)."""
    n, ny, nx = arrs.shape
    src = gdal.GetDriverByName("MEM").Create("", nx, ny, n, gdal.GDT_Float32)
    src.SetGeoTransform(tuple(gt_src))
    s = osr.SpatialReference(); s.ImportFromEPSG(4326)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    src.SetProjection(s.ExportToWkt())
    for i in range(n):
        src.GetRasterBand(i + 1).WriteArray(arrs[i])
    d = gdal.Warp("", src, format="MEM", dstSRS="EPSG:%d" % nm.EPSG, outputBounds=malla.bounds,
                  width=malla.nx, height=malla.ny, resampleAlg=alg)
    return d.ReadAsArray().reshape(n, malla.ny, malla.nx)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inici", help="data d'inici (AAAA-MM-DD); per defecte, l'1 de novembre")
    p.add_argument("--temps-max", type=float, default=1200, help="segons màxims baixant passades")
    p.add_argument("--res", type=float, default=200 if "GITHUB_ACTIONS" in os.environ else 100)
    p.add_argument("--relacio", type=float, default=10.0)
    p.add_argument("--marge", type=float, default=200.0)
    p.add_argument("--transicio", type=float, default=200.0)
    p.add_argument("--mdt", default=None)
    p.add_argument("--sortida", default=os.path.join(nm.AQUI, "dades"))
    a, _ = p.parse_known_args(argv)

    ara = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    inici = dt.datetime.strptime(a.inici, "%Y-%m-%d") if a.inici else inici_temporada(ara)
    hist = os.path.join(a.sortida, "historic")
    os.makedirs(hist, exist_ok=True)

    darrera = nm.ultima_passada(12)
    totes = []
    r = inici
    while r <= darrera:
        totes.append(r)
        r += dt.timedelta(hours=12)

    # 1. Baixa les passades que falten, de la més recent a la més antiga
    falten = [r for r in totes if not os.path.exists(os.path.join(hist, nom(r) + ".npz"))]
    print("Passades: %d en total, en falten %d" % (len(totes), len(falten)))
    t0 = time.time()
    _get_orig, miralls_orig = nm._get, nm.MIRALLS
    # La rèplica data.ecmwf.int només guarda uns 4 dies: per a l'històric, només AWS, amb més intents
    nm.MIRALLS = [nm.BASE]
    nm._get = lambda url, rang=None, intents=10: _get_orig(url, rang, intents)

    def una(r, tmp):
        if time.time() - t0 > a.temps_max:
            return "temps"
        try:
            baixa_passada(r, tmp, os.path.join(hist, nom(r) + ".npz"))
            print("  baixada %s (%.0f s)" % (r.strftime("%Y-%m-%d %Hz"), time.time() - t0), flush=True)
            return "ok"
        except Exception as e:
            print("  no s'ha pogut baixar %s: %s" % (r.strftime("%Y-%m-%d %Hz"), e), flush=True)
            return "error"

    pendents = list(reversed(falten))
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(2) as ex:
        for volta in range(2):  # segona volta per a les que han fallat (AWS dona molts 503)
            estat = list(ex.map(lambda r: una(r, tmp), pendents))
            pendents = [r for r, e in zip(pendents, estat) if e == "error"]
            if not pendents or "temps" in estat:
                break
            time.sleep(30)
    if "temps" in estat:
        print("Límit de temps: %d passades es baixaran a la propera execució" % estat.count("temps"))
    nm._get, nm.MIRALLS = _get_orig, miralls_orig

    tenim = [r for r in totes if os.path.exists(os.path.join(hist, nom(r) + ".npz"))]
    if not tenim:
        raise SystemExit("No hi ha cap passada a l'històric")

    # 2. Reparteix cada interval de 6 h sobre l'MDT i suma
    mdt = a.mdt
    if mdt is None:
        for cand in ("mdt_pirineu_100m.tif", "mdt_pirineu_200m.tif"):
            if os.path.exists(os.path.join(a.sortida, cand)):
                mdt = os.path.join(a.sortida, cand)
                break
    malla = nm.Malla(mdt, a.res)
    fi = darrera + dt.timedelta(hours=12)
    tall_recent = fi - dt.timedelta(days=DIES_RECENTS)
    temporada = np.zeros(malla.z.shape, np.float32)
    recent = np.zeros(malla.z.shape, np.float32)
    diari = {}  # data -> {sector: cm}  (per al gràfic)
    masc = {k: nm.Malla.lonlat_mask(malla, c) & ~malla.mar for k, c in nm.SECTORS.items()}

    BLOC = 8  # passades per bloc (16 bandes)
    for i in range(0, len(tenim), BLOC):
        bloc = tenim[i:i + BLOC]
        dps, cotes, inis = [], [], []
        gt = None
        for r in bloc:
            d = np.load(os.path.join(hist, nom(r) + ".npz"))
            gt = d["gt"]
            for k in range(2):
                dps.append(d["dp"][k]); cotes.append(d["cota"][k] - a.marge)
                inis.append(r + dt.timedelta(hours=6 * k))
        dp_m = np.maximum(a_malla_n(malla, np.stack(dps), gt, "cubicspline"), 0)
        cota_m = a_malla_n(malla, np.stack(cotes), gt, "bilinear")
        for k, ini in enumerate(inis):
            frac = np.clip((malla.z - cota_m[k] + a.transicio / 2) / a.transicio, 0, 1)
            neu = dp_m[k] * frac * (a.relacio / 10.0)
            neu[malla.mar] = 0
            temporada += neu
            if ini >= tall_recent:
                recent += neu
            dia = ini.strftime("%Y-%m-%d")
            dd = diari.setdefault(dia, {s: 0.0 for s in masc})
            for s, m in masc.items():
                dd[s] += float(np.percentile(neu[m], 99)) if m.any() else 0.0
        print("  processades %d/%d passades" % (min(i + BLOC, len(tenim)), len(tenim)), flush=True)

    # 3. Desa
    res = {"inici": inici.strftime("%Y-%m-%dT%H:00Z"), "fins_a": fi.strftime("%Y-%m-%dT%H:00Z"),
           "inici_recent": tall_recent.strftime("%Y-%m-%dT%H:00Z"),
           "generat": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
           "passades": len(tenim), "passades_previstes": len(totes),
           "falten": [r.strftime("%Y-%m-%d %Hz") for r in totes if r not in tenim][:50],
           "model": "ECMWF IFS 0.25 (primeres 12 h de cada passada) + MDT",
           "franges": FR_ACUM, "periodes": [], "diari": diari}
    gpkg = os.path.join(a.sortida, "neu_prevista.gpkg")
    for clau, arr, des_de in (("7d", recent, tall_recent), ("temporada", temporada, inici)):
        malla.desa(arr, os.path.join(a.sortida, "neu_acum_%s.tif" % clau))
        info = {"hores": int((fi - des_de).total_seconds() // 3600), "passada": darrera.strftime("%Y-%m-%d %Hz"),
                "fins_a": fi.strftime("%Y-%m-%d %H UTC"), "model": res["model"]}
        n = nm.poligons(malla, arr, gpkg, "neu_acum_%s" % clau, info, FR_ACUM)
        sect = {s: {"neu_max_cm": int(round(float(np.percentile(arr[m], 99.5)))) if m.any() else 0}
                for s, m in masc.items()}
        res["periodes"].append({"clau": clau, "des_de": des_de.strftime("%Y-%m-%dT%H:00Z"),
                                "poligons": n, "sectors": sect})
        print("  neu_acum_%s: %d polígons" % (clau, n), json.dumps(sect, ensure_ascii=False))
    with open(os.path.join(a.sortida, "acumulada.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("Fet: %d de %d passades" % (len(tenim), len(totes)))
    return res


if __name__ == "__main__":
    main()
