#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gruix de neu MESURAT a les estacions del Pirineu (dades reals, no model).

Fonts:
  - Météo-France, dades climatològiques quotidianes (obertes, data.gouv.fr): departaments
    pirinencs 64, 65, 31, 09, 11 i 66. Columnes NEIGETOT* (gruix total, cm) i HNEIGEF
    (neu fresca del dia, cm). S'actualitzen cada dia amb un dia de retard.
  - Meteocat, XEMA (variable 38, gruix de neu a terra): només si hi ha la clau a la
    variable d'entorn METEOCAT_API_KEY (es demana gratis a apidocs.meteocat.gencat.cat).

Sortida: dades/estacions.json amb, per a cada estació, el darrer gruix mesurat i la neu
fresca dels darrers 7 dies.

Ús:  python estacions.py
"""
import csv
import datetime as dt
import gzip
import io
import json
import os
import random
import sys
import time
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
DEPS = ["64", "65", "31", "09", "11", "66"]
CAIXA = (-2.3, 42.0, 3.4, 43.2)   # lon/lat; deixa fora la plana (Tolosa, Pau...)
ALT_MIN = 600                      # m: només estacions de muntanya
DIES_MAX = 4                       # mesura més antiga acceptada
DATASET_MF = "6569b51ae64326786e4e8e1a"
UA = {"User-Agent": "neu-pirineu/2.0"}


def _get(url, headers=None, intents=5):
    for i in range(intents):
        try:
            req = urllib.request.Request(url, headers=dict(UA, **(headers or {})))
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception:
            if i == intents - 1:
                raise
            time.sleep(2 ** i * (0.5 + random.random()))


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def net(nom):
    """'LAC D'ARDIDEN-NIVOSE' -> 'Lac D'Ardiden (Nivôse)', 'PIAU -S-' -> 'Piau'."""
    n = nom.strip().replace("_", " ").replace(" -S-", "").replace("-S-", "")
    n = n.replace("-NIVOSE", " (Nivôse)").replace(" SAPC", "")
    return " ".join(n.split()).title().replace("(Nivôse)", "(Nivôse)")


# ---------------------------------------------------------------- Météo-France
def urls_mf(dep, avui):
    """URL del fitxer 'autres-parametres' més recent del departament."""
    api = ("https://www.data.gouv.fr/api/2/datasets/%s/resources/?page_size=50&q=%s"
           % (DATASET_MF, "departement_%s_periode" % dep))
    try:
        d = json.loads(_get(api))
        for r in d.get("data", []):
            t = (r.get("title") or "") + " " + (r.get("url") or "")
            if "autres" in t and ("latest" in t or "%d-%d" % (avui.year - 1, avui.year) in t):
                return r["url"]
    except Exception as e:
        print("  API data.gouv.fr no respon (%s); provo l'adreça directa" % e)
    a = avui.year - 1
    return ("https://object.files.data.gouv.fr/meteofrance/data/synchro_ftp/BASE/QUOT/"
            "Q_%s_latest-%d-%d_autres-parametres.csv.gz" % (dep, a, a + 1))


def meteo_france(avui):
    out = []
    desde = (avui - dt.timedelta(days=10)).strftime("%Y%m%d")
    for dep in DEPS:
        url = urls_mf(dep, avui)
        try:
            raw = gzip.decompress(_get(url))
        except Exception as e:
            print("  Météo-France %s: no s'ha pogut baixar (%s)" % (dep, e))
            continue
        files = csv.DictReader(io.StringIO(raw.decode("utf-8", "replace")), delimiter=";")
        cols = files.fieldnames or []
        c_tot = [c for c in ("NEIGETOTX", "NEIGETOT06", "NEIGETOT") if c in cols]
        c_fre = "HNEIGEF" if "HNEIGEF" in cols else None
        if not c_tot:
            print("  Météo-France %s: el fitxer no té gruix de neu (%s)" % (dep, ",".join(cols[:15])))
            continue
        est = {}
        for f in files:
            data = f.get("AAAAMMJJ", "")
            if data < desde:
                continue
            lat, lon, alt = _num(f.get("LAT")), _num(f.get("LON")), _num(f.get("ALTI"))
            if None in (lat, lon, alt) or alt < ALT_MIN:
                continue
            if not (CAIXA[0] <= lon <= CAIXA[2] and CAIXA[1] <= lat <= CAIXA[3]):
                continue
            e = est.setdefault(f["NUM_POSTE"], {"nom": net(f.get("NOM_USUEL", "")),
                                                "lat": lat, "lon": lon, "alt": int(alt),
                                                "font": "Météo-France", "dies": {}})
            tot = next((_num(f.get(c)) for c in c_tot if _num(f.get(c)) is not None), None)
            fre = _num(f.get(c_fre)) if c_fre else None
            e["dies"][data] = (tot, fre)
        n = 0
        for e in est.values():
            dies = e.pop("dies")
            amb = sorted(d for d, (t, _) in dies.items() if t is not None)
            if not amb:
                continue
            ult = amb[-1]
            e["data"] = "%s-%s-%s" % (ult[:4], ult[4:6], ult[6:])
            e["gruix_cm"] = int(round(dies[ult][0]))
            lim = (dt.datetime.strptime(ult, "%Y%m%d") - dt.timedelta(days=6)).strftime("%Y%m%d")
            fres = [f for d, (_, f) in dies.items() if lim <= d <= ult and f is not None]
            e["neu_nova_7d_cm"] = int(round(sum(fres))) if fres else None
            out.append(e)
            n += 1
        print("  Météo-France %s: %d estacions amb gruix de neu" % (dep, n))
    return out


# ---------------------------------------------------------------- Meteocat
def meteocat(avui, clau):
    base = "https://api.meteo.cat/xema/v1"
    h = {"X-Api-Key": clau}
    try:
        meta = json.loads(_get(base + "/estacions/metadades?estat=ope&data=%sZ" % avui.strftime("%Y-%m-%d"), h))
    except Exception as e:
        print("  Meteocat: no s'han pogut llegir les estacions (%s)" % e)
        return []
    info = {m["codi"]: m for m in meta}
    ultim = {}
    for k in range(DIES_MAX, -1, -1):  # de més antic a més recent: es queda l'últim valor
        d = avui - dt.timedelta(days=k)
        try:
            dades = json.loads(_get(base + "/variables/mesurades/38/%d/%02d/%02d" % (d.year, d.month, d.day), h))
        except Exception as e:
            print("  Meteocat %s: %s" % (d.date(), e))
            continue
        for est in dades:
            for v in est.get("variables", []):
                for l in v.get("lectures", []):
                    if l.get("valor") is not None and l.get("estat") in (None, "", "V", "T"):
                        ultim[est["codi"]] = (l["data"][:10], float(l["valor"]))
    out = []
    for codi, (data, val) in ultim.items():
        m = info.get(codi)
        if not m:
            continue
        c = m.get("coordenades", {})
        out.append({"nom": m.get("nom", codi), "lat": c.get("latitud"), "lon": c.get("longitud"),
                    "alt": int(m.get("altitud") or 0), "font": "Meteocat", "data": data,
                    "gruix_cm": int(round(val)), "neu_nova_7d_cm": None})
    print("  Meteocat: %d estacions amb gruix de neu" % len(out))
    return out


def main():
    avui = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    est = meteo_france(avui)
    clau = os.environ.get("METEOCAT_API_KEY", "").strip()
    if clau:
        est += meteocat(avui, clau)
    else:
        print("  Meteocat: sense clau (METEOCAT_API_KEY), no s'inclou")
    limit = (avui - dt.timedelta(days=DIES_MAX)).strftime("%Y-%m-%d")
    est = [e for e in est if e["data"] >= limit and e["lat"] is not None]
    est.sort(key=lambda e: -e["alt"])
    res = {"generat": avui.strftime("%Y-%m-%dT%H:%MZ"), "estacions": est,
           "fonts": sorted({e["font"] for e in est})}
    sortida = os.path.join(AQUI, "dades", "estacions.json")
    with open(sortida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("Estacions amb gruix de neu: %d -> %s" % (len(est), sortida))
    for e in est[:40]:
        print("  %-28s %4d m  %s  %3d cm  (%s)" % (e["nom"][:28], e["alt"], e["data"], e["gruix_cm"], e["font"]))


if __name__ == "__main__":
    sys.exit(main())
