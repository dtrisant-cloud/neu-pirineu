#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Neu prevista al Pirineu amb cota de neu, retallada amb l'MDT.

Font: ECMWF IFS, dades obertes (0,25°), https://www.ecmwf.int/en/forecasts/datasets/open-data

Mètode, per a cada interval de 6 h de la previsió:
  1. Precipitació de l'interval (tp, mm) del model.
  2. Cota de neu: altura de la isoterma 0 °C de temperatura humida (calculada amb
     t, r i gh als nivells de pressió) menys 200 m (paràmetre --marge).
  3. Les dues es passen a la malla de l'MDT (200 m per defecte, EPSG:25831).
  4. A cada píxel: neu = precipitació × fracció de neu, on la fracció passa de 0 a 1
     entre (cota - 100 m) i (cota + 100 m) segons l'altitud de l'MDT.
     1 mm d'aigua = 1 cm de neu per defecte (--relacio 10).
Així el perímetre de la neu segueix el relleu real i no la malla de 25 km del model.

Sortides (a --sortida, per defecte ./dades):
  neu_prevista.gpkg   capes neu_24h, neu_48h, neu_72h... (polígons per franges de cm)
  neu_XXh.tif         neu acumulada (cm) en ràster
  cota_neu_XXh.tif    cota de neu mitjana ponderada per la precipitació (m)
  resum.json          passada, hores i resum per sectors del Pirineu

Ús:  python neu_pirineu.py [--hores 24 48 72] [--res 200] [--mdt dades/mdt.tif]
Només necessita GDAL i numpy (tots dos venen amb QGIS).
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile
import random
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
gdal.SetConfigOption("GRIB_NORMALIZE_UNITS", "NO")  # t en K, tp en m
ogr.UseExceptions()

BASE = "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"
# Rèpliques oficials amb la mateixa estructura de camins (si AWS respon 503)
MIRALLS = [BASE, "https://data.ecmwf.int/forecasts"]
EXT_LL = (-4.6, 41.2, 3.95, 44.0)          # xmin, ymin, xmax, ymax (graus)
WIN = (-6.0, 45.5, 5.5, 40.0)              # finestra de retall del model (ulx, uly, lrx, lry)
EPSG = 25831
NIVELLS = [1000, 925, 850, 700, 600, 500]  # hPa
FRANGES = [1, 5, 10, 20, 30, 50, 75, 100, 150, 200]
PAS = 6                                    # hores entre passos

# Sectors per al resum (lon min, lat min, lon max, lat max)
SECTORS = {
    "Pirineu occidental": (-1.8, 42.6, -0.25, 43.15),
    "Pirineu central": (-0.25, 42.35, 1.35, 42.95),
    "Pirineu oriental": (1.35, 42.2, 2.9, 42.75),
}

try:
    AQUI = os.path.dirname(os.path.abspath(__file__))
except NameError:  # consola de QGIS: carpeta del projecte obert
    try:
        from qgis.core import QgsProject
        AQUI = QgsProject.instance().homePath() or os.getcwd()
    except Exception:
        AQUI = os.getcwd()


# ---------------------------------------------------------------- descàrrega
def _get(url, rang=None, intents=12):
    for i in range(intents):
        u = url.replace(BASE, MIRALLS[i % len(MIRALLS)], 1) if url.startswith(BASE) else url
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "neu-pirineu/2.0"})
            if rang:
                req.add_header("Range", "bytes=%d-%d" % rang)
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception:
            if i == intents - 1:
                raise
            time.sleep(min(40, 2 ** (i // 3 + 1)) * (0.5 + random.random()))


def _stem(run, step):
    d, h = run.strftime("%Y%m%d"), run.strftime("%H")
    return "%s/%s/%sz/ifs/0p25/oper/%s%s0000-%dh-oper-fc" % (BASE, d, h, d, h, step)


def ultima_passada(step_max):
    ara = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    cand = dt.datetime(ara.year, ara.month, ara.day, 12 if ara.hour >= 12 else 0)
    for _ in range(8):
        try:
            _get(_stem(cand, step_max) + ".index")
            return cand
        except Exception:
            cand -= dt.timedelta(hours=12)
    raise RuntimeError("No trobo cap passada recent de l'ECMWF amb %d h" % step_max)


def _llegeix(buf, tmp, nom):
    p = os.path.join(tmp, nom + ".grib2")
    with open(p, "wb") as f:
        f.write(buf)
    ds = gdal.Translate("", p, format="MEM", projWin=list(WIN), projWinSRS="EPSG:4326",
                        outputType=gdal.GDT_Float32)
    a = ds.GetRasterBand(1).ReadAsArray().astype(np.float64)
    gt = ds.GetGeoTransform()
    os.remove(p)
    return a, gt


def baixa_pas(run, step, tmp):
    """Retorna dict amb tp (mm acumulats) i t/r/gh per nivell, retallats."""
    stem = _stem(run, step)
    voler = {("tp", "")}
    for lv in NIVELLS:
        for p in ("t", "r", "gh"):
            voler.add((p, str(lv)))
    sel = []
    for linia in _get(stem + ".index").decode().splitlines():
        m = json.loads(linia)
        k = (m.get("param"), m.get("levelist", ""))
        if k in voler:
            sel.append((m["_offset"], m["_length"], k))
    sel.sort()
    # Agrupa missatges propers en una sola petició (menys peticions = menys errors 503)
    grups = []
    for off, ln, k in sel:
        if grups and off - grups[-1]["fi"] < 3_000_000:
            grups[-1]["fi"] = max(grups[-1]["fi"], off + ln)
            grups[-1]["msgs"].append((off, ln, k))
        else:
            grups.append({"ini": off, "fi": off + ln, "msgs": [(off, ln, k)]})

    def un_grup(g):
        buf = _get(stem + ".grib2", (g["ini"], g["fi"] - 1))
        res = []
        for off, ln, (p, lv) in g["msgs"]:
            a, gt = _llegeix(buf[off - g["ini"]: off - g["ini"] + ln], tmp,
                             "s%d_%s_%s" % (step, p, lv or "sfc"))
            res.append(((p, lv), a, gt))
        return res
    out, gt = {}, None
    with ThreadPoolExecutor(3) as ex:
        for res in ex.map(un_grup, grups):
            for k, a, g in res:
                out[k] = a
                gt = g
    if len(out) != len(voler):
        raise RuntimeError("Falten camps al pas %d h" % step)
    out[("tp", "")] = out[("tp", "")] * 1000.0  # m -> mm
    return out, gt


# ---------------------------------------------------------------- física
def bulb_humit(t_c, rh):
    """Temperatura de bulb humit (°C), fórmula de Stull (2011)."""
    rh = np.clip(rh, 1, 100)
    return (t_c * np.arctan(0.151977 * np.sqrt(rh + 8.313659)) + np.arctan(t_c + rh)
            - np.arctan(rh - 1.676331) + 0.00391838 * rh ** 1.5 * np.arctan(0.023101 * rh)
            - 4.686035)


def cota_tw0(camps):
    """Altura (m) de la primera isoterma Tw = 0 °C des de baix."""
    tw = [bulb_humit(camps[("t", str(l))] - 273.15, camps[("r", str(l))]) for l in NIVELLS]
    z = [camps[("gh", str(l))] for l in NIVELLS]
    res = np.full(tw[0].shape, np.nan)
    res[tw[0] <= 0] = np.maximum(z[0][tw[0] <= 0], 0)
    for i in range(len(NIVELLS) - 1):
        a, b = tw[i], tw[i + 1]
        creua = np.isnan(res) & (a > 0) & (b <= 0)
        f = np.where(creua, a / np.where(a - b == 0, 1, a - b), 0)
        res[creua] = (z[i] + f * (z[i + 1] - z[i]))[creua]
    res[np.isnan(res)] = z[-1][np.isnan(res)]
    return res


# ---------------------------------------------------------------- malla
class Malla:
    def __init__(self, mdt, res):
        ds = gdal.Warp("", mdt, format="MEM", dstSRS="EPSG:%d" % EPSG,
                       outputBounds=EXT_LL, outputBoundsSRS="EPSG:4326",
                       xRes=res, yRes=res, resampleAlg="average", outputType=gdal.GDT_Float32)
        self.z = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
        self.gt = ds.GetGeoTransform()
        self.nx, self.ny = ds.RasterXSize, ds.RasterYSize
        self.bounds = (self.gt[0], self.gt[3] + self.gt[5] * self.ny,
                       self.gt[0] + self.gt[1] * self.nx, self.gt[3])
        self.mar = self.z <= 0

    def a_malla(self, arr, gt_src, alg):
        src = gdal.GetDriverByName("MEM").Create("", arr.shape[1], arr.shape[0], 1, gdal.GDT_Float32)
        src.SetGeoTransform(gt_src)
        s = osr.SpatialReference(); s.ImportFromEPSG(4326)
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        src.SetProjection(s.ExportToWkt())
        src.GetRasterBand(1).WriteArray(arr.astype(np.float32))
        d = gdal.Warp("", src, format="MEM", dstSRS="EPSG:%d" % EPSG, outputBounds=self.bounds,
                      width=self.nx, height=self.ny, resampleAlg=alg)
        return d.GetRasterBand(1).ReadAsArray()

    def desa(self, arr, path, nodata=None):
        drv = gdal.GetDriverByName("GTiff")
        ds = drv.Create(path, self.nx, self.ny, 1, gdal.GDT_Float32,
                        ["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES"])
        ds.SetGeoTransform(self.gt)
        s = osr.SpatialReference(); s.ImportFromEPSG(EPSG)
        ds.SetProjection(s.ExportToWkt())
        b = ds.GetRasterBand(1)
        b.WriteArray(arr)
        if nodata is not None:
            b.SetNoDataValue(nodata)
        ds = None

    def lonlat_mask(self, caixa):
        s = osr.SpatialReference(); s.ImportFromEPSG(EPSG)
        t = osr.SpatialReference(); t.ImportFromEPSG(4326)
        t.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        ct = osr.CoordinateTransformation(t, s)
        x0, y0, _ = ct.TransformPoint(caixa[0], caixa[1])
        x1, y1, _ = ct.TransformPoint(caixa[2], caixa[3])
        xs = self.gt[0] + (np.arange(self.nx) + 0.5) * self.gt[1]
        ys = self.gt[3] + (np.arange(self.ny) + 0.5) * self.gt[5]
        return (ys[:, None] >= y0) & (ys[:, None] <= y1) & (xs[None, :] >= x0) & (xs[None, :] <= x1)


# ---------------------------------------------------------------- polígons
def poligons(malla, neu, gpkg, capa, info, franges=FRANGES):
    drv = gdal.GetDriverByName("MEM")
    ds = drv.Create("", malla.nx, malla.ny, 1, gdal.GDT_Float32)
    ds.SetGeoTransform(malla.gt)
    srs = osr.SpatialReference(); srs.ImportFromEPSG(EPSG)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(neu)

    mem = ogr.GetDriverByName("Memory").CreateDataSource("m")
    lyr = mem.CreateLayer("c", srs, ogr.wkbMultiPolygon)
    lyr.CreateField(ogr.FieldDefn("ID", ogr.OFTInteger))
    lyr.CreateField(ogr.FieldDefn("cmin", ogr.OFTReal))
    lyr.CreateField(ogr.FieldDefn("cmax", ogr.OFTReal))
    gdal.ContourGenerateEx(ds.GetRasterBand(1), lyr, options=[
        "ID_FIELD=0", "ELEV_FIELD_MIN=1", "ELEV_FIELD_MAX=2", "POLYGONIZE=YES",
        "FIXED_LEVELS=" + ",".join(str(x) for x in franges)])

    gdrv = ogr.GetDriverByName("GPKG")
    out = gdrv.Open(gpkg, 1) if os.path.exists(gpkg) else gdrv.CreateDataSource(gpkg)
    if out.GetLayerByName(capa) is not None:
        out.DeleteLayer(capa)
    ol = out.CreateLayer(capa, srs, ogr.wkbMultiPolygon, options=["SPATIAL_INDEX=YES"])
    for nom, tipus in (("cm_min", ogr.OFTInteger), ("cm_max", ogr.OFTInteger),
                       ("franja", ogr.OFTString), ("hores", ogr.OFTInteger),
                       ("passada", ogr.OFTString), ("fins_a", ogr.OFTString),
                       ("model", ogr.OFTString)):
        ol.CreateField(ogr.FieldDefn(nom, tipus))
    ol.StartTransaction()
    n = 0
    for f in lyr:
        lo = f.GetField("cmin")
        if lo is None or lo < franges[0] - 1e-6:
            continue
        lo = int(round(lo))
        hi = None if lo >= franges[-1] else franges[franges.index(lo) + 1]
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        g = g.SimplifyPreserveTopology(malla.gt[1] * 0.5)
        if not g.IsValid():
            g = g.MakeValid()
        nf = ogr.Feature(ol.GetLayerDefn())
        nf.SetGeometry(ogr.ForceToMultiPolygon(g))
        nf.SetField("cm_min", lo)
        if hi is not None:
            nf.SetField("cm_max", hi)
        nf.SetField("franja", "%d-%d cm" % (lo, hi) if hi else "> %d cm" % lo)
        for k in ("hores", "passada", "fins_a", "model"):
            nf.SetField(k, info[k])
        ol.CreateFeature(nf)
        n += 1
    ol.CommitTransaction()
    return n


# ---------------------------------------------------------------- principal
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hores", type=int, nargs="+", default=[24, 48, 72])
    p.add_argument("--res", type=float, default=200 if "GITHUB_ACTIONS" in os.environ else 100, help="mida de píxel (m) per retallar amb l'MDT")
    p.add_argument("--relacio", type=float, default=10.0, help="cm de neu per cm d'aigua")
    p.add_argument("--marge", type=float, default=200.0, help="m per sota de la Tw=0 °C on comença a nevar")
    p.add_argument("--transicio", type=float, default=200.0, help="gruix (m) de la franja aiguaneu")
    p.add_argument("--mdt", default=None)
    p.add_argument("--sortida", default=os.path.join(AQUI, "dades"))
    a, _ = p.parse_known_args(argv)

    hores = sorted({int(h) for h in a.hores})
    if any(h % PAS for h in hores):
        sys.exit("Les hores han de ser múltiples de %d" % PAS)
    mdt = a.mdt
    if mdt is None:
        for cand in ("mdt_pirineu_100m.tif", "mdt_pirineu_200m.tif"):
            if os.path.exists(os.path.join(a.sortida, cand)):
                mdt = os.path.join(a.sortida, cand)
                break
    os.makedirs(a.sortida, exist_ok=True)

    run = ultima_passada(hores[-1])
    try:
        return calcula(a, hores, mdt, run)
    except Exception as e:
        print("Error amb la passada %s (%s). Provo l'anterior." % (run.strftime("%Y-%m-%d %Hz"), e))
        return calcula(a, hores, mdt, run - dt.timedelta(hours=12))


def calcula(a, hores, mdt, run):
    run_txt = run.strftime("%Y-%m-%d %Hz")
    print("Passada ECMWF:", run_txt, "| MDT:", mdt)
    malla = Malla(mdt, a.res)

    neu = np.zeros(malla.z.shape, np.float32)
    sum_p = None
    sum_pc = None
    resum = {"passada": run_txt, "passada_iso": run.strftime("%Y-%m-%dT%H:00Z"),
             "generat": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
             "model": "ECMWF IFS 0.25", "relacio": a.relacio, "periodes": []}
    gpkg = os.path.join(a.sortida, "neu_prevista.gpkg")

    with tempfile.TemporaryDirectory() as tmp:
        prev, gt = baixa_pas(run, 0, tmp)
        cota_prev = cota_tw0(prev) - a.marge
        for s in range(PAS, hores[-1] + 1, PAS):
            act, gt = baixa_pas(run, s, tmp)
            cota_act = cota_tw0(act) - a.marge
            dp = np.maximum(act[("tp", "")] - prev[("tp", "")], 0)
            cota = 0.5 * (cota_prev + cota_act)
            sum_p = dp if sum_p is None else sum_p + dp
            sum_pc = dp * cota if sum_pc is None else sum_pc + dp * cota

            dp_m = np.maximum(malla.a_malla(dp, gt, "cubicspline"), 0)
            cota_m = malla.a_malla(cota, gt, "bilinear")
            frac = np.clip((malla.z - cota_m + a.transicio / 2) / a.transicio, 0, 1)
            neu += (dp_m * frac * a.relacio / 10.0).astype(np.float32)
            print("  +%3d h  precip màx %.1f mm" % (s, float(dp.max())))
            prev, cota_prev = act, cota_act

            if s in hores:
                neu_out = np.where(malla.mar, 0, neu)
                cota_mitja = np.where(sum_p > 0.5, sum_pc / np.maximum(sum_p, 1e-6), np.nan)
                cota_mitja_m = malla.a_malla(np.nan_to_num(cota_mitja, nan=-9999), gt, "near")
                cota_mitja_m[cota_mitja_m < -1000] = -9999
                malla.desa(neu_out, os.path.join(a.sortida, "neu_%dh.tif" % s))
                malla.desa(cota_mitja_m, os.path.join(a.sortida, "cota_neu_%dh.tif" % s), -9999)
                fi = run + dt.timedelta(hours=s)
                info = {"hores": s, "passada": run_txt, "fins_a": fi.strftime("%Y-%m-%d %H UTC"),
                        "model": "ECMWF IFS 0.25 + MDT"}
                n = poligons(malla, neu_out, gpkg, "neu_%dh" % s, info)
                sect = {}
                for nom, caixa in SECTORS.items():
                    m = malla.lonlat_mask(caixa) & ~malla.mar
                    cm = neu_out[m]
                    cotes = cota_mitja_m[m]
                    cotes = cotes[cotes > -1000]
                    sect[nom] = {"neu_max_cm": int(round(float(np.percentile(cm, 99.5)))) if cm.size else 0,
                                 "cota_neu_m": int(round(float(np.median(cotes)) / 50) * 50) if cotes.size else None}
                resum["periodes"].append({"hores": s, "fins_a": fi.strftime("%Y-%m-%dT%H:00Z"),
                                          "poligons": n, "sectors": sect})
                print("  neu_%dh: %d polígons" % (s, n), json.dumps(sect, ensure_ascii=False))

    with open(os.path.join(a.sortida, "resum.json"), "w", encoding="utf-8") as f:
        json.dump(resum, f, ensure_ascii=False, indent=1)
    print("Fet ->", a.sortida)

    if "qgis.core" not in sys.modules:
        return resum
    try:  # dins QGIS: refresca les capes
        from qgis.core import QgsProject
        for l in QgsProject.instance().mapLayers().values():
            if "neu_prevista.gpkg" in l.source() or "cota_neu_" in l.source() or "neu_" in os.path.basename(l.source()):
                l.dataProvider().reloadData()
                l.triggerRepaint()
    except Exception:
        pass
    return resum


if __name__ == "__main__":
    main()
