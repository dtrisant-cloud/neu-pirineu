#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dibuixa els mapes PNG i la pàgina web (carpeta web/) a partir de dades/."""
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap, LightSource
from matplotlib.patches import Patch
import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()
AQUI = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(AQUI, "dades")
W = os.path.join(AQUI, "web")
TZ = ZoneInfo("Europe/Madrid")

FR = [1, 5, 10, 20, 30, 50, 75, 100, 150, 200, 10000]
COL = ["#d9f0ff", "#a8d8f5", "#5eb1ea", "#2c7fd2", "#3446b5", "#6d36b8",
       "#a531a8", "#d93a8f", "#f06c6c", "#ffb347"]
LLOCS = [("Aneto", 0.656, 42.631), ("Andorra la Vella", 1.521, 42.507), ("Vielha", 0.796, 42.702),
         ("Puigcerdà", 1.928, 42.432), ("Jaca", -0.55, 42.57), ("Pamplona", -1.64, 42.81),
         ("Benasc", 0.523, 42.604), ("Sort", 1.131, 42.413), ("Ripoll", 2.19, 42.20),
         ("Barcelona", 2.17, 41.39), ("Saragossa", -0.88, 41.65), ("Tolosa", 1.44, 43.60),
         ("Pau", -0.37, 43.30), ("Perpinyà", 2.895, 42.699), ("Bilbao", -2.93, 43.26),
         ("Lleida", 0.62, 41.62), ("Formigal", -0.40, 42.77), ("Canigó", 2.456, 42.519)]
CIMS = {"Aneto", "Canigó"}
LLOCS += [("Donostia", -1.98, 43.32), ("Hendaia", -1.78, 43.36), ("Cap de Creus", 3.32, 42.32),
          ("Figueres", 2.96, 42.27), ("Lorda", -0.05, 43.10)]
# Vista del mapa web: de la costa basca (golf de Biscaia) a Cap de Creus
VISTA_LL = (-2.25, 42.0, 3.38, 43.45)


def llegeix(path):
    ds = gdal.Open(path)
    a = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    gt = ds.GetGeoTransform()
    ext = (gt[0], gt[0] + gt[1] * ds.RasterXSize, gt[3] + gt[5] * ds.RasterYSize, gt[3])
    return a, ext


def base(z):
    ls = LightSource(azdeg=315, altdeg=40)
    from matplotlib.colors import LinearSegmentedColormap
    hyp = LinearSegmentedColormap.from_list("hyp", [(0, "#7fa86a"), (400 / 3400, "#a9c47f"),
        (900 / 3400, "#e2dca2"), (1500 / 3400, "#d3b483"), (2000 / 3400, "#b28c6c"),
        (2600 / 3400, "#c9bdb3"), (3000 / 3400, "#efebe8"), (1, "#ffffff")])
    zz = np.clip(z, 0, 3400) / 3400.0
    rgb = hyp(zz)[..., :3]
    hs = ls.hillshade(z, vert_exag=2.0, dx=200, dy=200)
    out = rgb * (0.45 + 0.65 * hs[..., None])
    out = np.clip(out, 0, 1)
    out[z <= 0] = np.array([0.62, 0.77, 0.89])
    return out


def proj_ll(lon, lat):
    s = osr.SpatialReference(); s.ImportFromEPSG(4326)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    t = osr.SpatialReference(); t.ImportFromEPSG(25831)
    x, y, _ = osr.CoordinateTransformation(s, t).TransformPoint(lon, lat)
    return x, y


def hora_local(iso):
    d = dt.datetime.strptime(iso, "%Y-%m-%dT%H:%MZ")
    return d.replace(tzinfo=dt.timezone.utc).astimezone(TZ)


DIES = ["dl", "dt", "dc", "dj", "dv", "ds", "dg"]


def fmt(d):
    return "%s %d/%d %dh" % (DIES[d.weekday()], d.day, d.month, d.hour)


def mapa(z, rgb, ext, h, resum, per, out, win, tif=None, titol=None, fr=FR, estacions=None, peu=None):
    neu, _ = llegeix(tif or os.path.join(D, "neu_%dh.tif" % h))
    neu = neu[win]
    neu = np.where(z <= 0, 0, neu)
    asp = (ext[3] - ext[2]) / (ext[1] - ext[0])
    fig = plt.figure(figsize=(16, 16 * 0.99 * asp / 0.86 + 0.1), dpi=110)
    ax = fig.add_axes([0.005, 0.07, 0.99, 0.86])
    ax.imshow(rgb, extent=ext, interpolation="bilinear")
    cmap = ListedColormap(COL)
    norm = BoundaryNorm(fr, cmap.N)
    m = np.ma.masked_less(neu, 1)
    ax.imshow(m, extent=ext, cmap=cmap, norm=norm, alpha=0.62, interpolation="nearest")
    x = np.linspace(ext[0], ext[1], neu.shape[1])
    y = np.linspace(ext[3], ext[2], neu.shape[0])
    ax.contour(x, y, neu, levels=fr[:-1], colors="#14324f", linewidths=0.35, alpha=0.7)
    for nom, lon, lat in LLOCS:
        px, py = proj_ll(lon, lat)
        if not (ext[0] < px < ext[1] and ext[2] < py < ext[3]):
            continue
        cim = nom in CIMS
        ax.plot(px, py, "^" if cim else "o", ms=4 if cim else 3, color="#222", mec="white", mew=0.6)
        ax.annotate(nom, (px, py), xytext=(-4, 3) if lon > 3.2 else (4, 3), textcoords="offset points", fontsize=8.5,
                    ha="right" if lon > 3.2 else "left",
                    color="#111", path_effects=[matplotlib.patheffects.withStroke(linewidth=2.2, foreground="white")])
    for e in estacions or []:
        px, py = proj_ll(e["lon"], e["lat"])
        if not (ext[0] < px < ext[1] and ext[2] < py < ext[3]):
            continue
        g = e["gruix_cm"]
        col = COL[max(0, min(len(COL) - 1, np.searchsorted(fr, g, side="right") - 1))] if g >= fr[0] else "#ffffff"
        ax.plot(px, py, "o", ms=9, color=col, mec="#111", mew=1.1, zorder=5)
        ax.annotate("%d" % g, (px, py), xytext=(0, 7), textcoords="offset points", fontsize=8.5, ha="center",
                    weight="bold", color="#111", zorder=6,
                    path_effects=[matplotlib.patheffects.withStroke(linewidth=2.2, foreground="white")])
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3]); ax.axis("off")
    if titol is None:
        ini = hora_local(resum["passada_iso"]); fi = hora_local(per["fins_a"])
        titol = "Neu nova prevista en %d h  ·  %s → %s" % (h, fmt(ini), fmt(fi))
        font = "ECMWF IFS %s UTC + MDT Copernicus" % resum["passada"]
    else:
        titol, font = titol
    fig.text(0.008, 0.955, titol, fontsize=17, weight="bold")
    fig.text(0.992, 0.955, font, fontsize=10, ha="right", color="#444")
    hand = [Patch(facecolor=c, edgecolor="#14324f", lw=0.4, alpha=0.8,
                  label=("> %d" % fr[i]) if i == len(COL) - 1 else "%d–%d" % (fr[i], fr[i + 1]))
            for i, c in enumerate(COL)]
    fig.legend(handles=hand, loc="lower left", ncol=10, frameon=False, fontsize=9.5,
               bbox_to_anchor=(0.005, 0.0), title="cm de neu", title_fontsize=9.5,
               handlelength=1.6, columnspacing=1.0)
    if peu is None:
        peu = " · ".join("%s: cota ~%s m" % (k.replace("Pirineu ", "").capitalize(), v["cota_neu_m"])
                         for k, v in per["sectors"].items() if v["cota_neu_m"] is not None)
    fig.text(0.992, 0.02, peu, fontsize=10, ha="right", color="#222")
    fig.savefig(out, dpi=110)
    if h == 72 and tif is None:  # miniatura per a WhatsApp (~1200 px, <300 kB)
        fig.savefig(os.path.join(W, "previa.jpg"), dpi=75, pil_kwargs={"quality": 80, "optimize": True})
    plt.close(fig)


HTML = """<!doctype html>
<html lang="ca"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Neu prevista al Pirineu</title>
<meta property="og:title" content="Neu prevista al Pirineu">
<meta property="og:description" content="Mapa de neu nova i cota de neu, s'actualitza dues vegades al dia.">
<meta property="og:type" content="website">
<meta property="og:url" content="https://dtrisant-cloud.github.io/neu-pirineu/">
<meta property="og:image" content="https://dtrisant-cloud.github.io/neu-pirineu/previa.jpg?v={{v}}">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<style>
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f6f8;color:#1a2330}
header{padding:12px 14px 4px}h1{font-size:1.25rem;margin:0}
.sub{font-size:.85rem;color:#556;margin-top:3px}
.tabs{display:flex;gap:6px;padding:8px 14px}
.tabs button{flex:1;padding:10px 0;border:0;border-radius:8px;background:#dfe6ee;font-size:1rem;font-weight:600}
.tabs button.on{background:#2c7fd2;color:#fff}
.map{padding:0 6px}.map img{width:100%;border-radius:6px;display:block}
table{border-collapse:collapse;margin:10px 14px;font-size:.92rem;width:calc(100% - 28px);background:#fff;border-radius:8px;overflow:hidden}
td,th{padding:7px 8px;border-bottom:1px solid #e5e9ee;text-align:left}th{background:#eef2f6}
.nota{font-size:.78rem;color:#667;padding:4px 14px 8px;line-height:1.4}
h2{font-size:1rem;margin:14px 14px 0}
.tabs button{font-size:.92rem}
</style></head><body>
<header><h1>❄️ Neu prevista al Pirineu</h1>
<div class="sub">Passada ECMWF de {{passada}} · actualitzat {{generat}}</div></header>
<div class="tabs">{{botons}}</div>
<div class="map"><a id="lnk" href="#"><img id="img" src="" alt="mapa"></a></div>
<div id="info"></div>
<div class="nota" id="nota"></div>
<div class="nota">Dades: ECMWF Open Data (CC-BY-4.0), Copernicus DEM GLO-90{{fonts_est}}.</div>
<script>
const VI={{vistes}}, V="{{v}}";
function sel(k){document.querySelectorAll('.tabs button').forEach(b=>b.classList.toggle('on',b.dataset.k===k));
const v=VI[k];document.getElementById('img').src=v.img+'?v='+V;document.getElementById('lnk').href=v.img+'?v='+V;
document.getElementById('info').innerHTML=v.info;document.getElementById('nota').innerHTML=v.nota;}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>sel(b.dataset.k));sel("{{k0}}");
</script></body></html>"""


def main():
    os.makedirs(W, exist_ok=True)
    resum = json.load(open(os.path.join(D, "resum.json"), encoding="utf-8"))
    z, ext = llegeix(os.path.join(D, "neu_%dh.tif" % resum["periodes"][0]["hores"]))
    mdt = [f for f in ("mdt_pirineu_200m.tif", "mdt_pirineu_100m.tif") if os.path.exists(os.path.join(D, f))][0]
    ds = gdal.Warp("", os.path.join(D, mdt), format="MEM", outputBounds=(ext[0], ext[2], ext[1], ext[3]),
                   width=z.shape[1], height=z.shape[0], resampleAlg="average")
    z = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    # retalla a la vista
    x0, y0 = proj_ll(VISTA_LL[0], VISTA_LL[1]); x1, y1 = proj_ll(VISTA_LL[2], VISTA_LL[3])
    x0 = min(x0, proj_ll(VISTA_LL[0], VISTA_LL[3])[0]); x1 = max(x1, proj_ll(VISTA_LL[2], VISTA_LL[1])[0])
    y0 = min(y0, proj_ll(VISTA_LL[2], VISTA_LL[1])[1]); y1 = max(y1, proj_ll(VISTA_LL[0], VISTA_LL[3])[1])
    rx = (ext[1] - ext[0]) / z.shape[1]
    c0, c1 = int((max(x0, ext[0]) - ext[0]) / rx), int((min(x1, ext[1]) - ext[0]) / rx)
    r0, r1 = int((ext[3] - min(y1, ext[3])) / rx), int((ext[3] - max(y0, ext[2])) / rx)
    win = (slice(r0, r1), slice(c0, c1))
    ext = (ext[0] + c0 * rx, ext[0] + c1 * rx, ext[3] - r1 * rx, ext[3] - r0 * rx)
    z = z[win]
    rgb = base(z)
    nota_prev = ("Neu nova acumulada des de l'inici de la passada. Cota de neu = isoterma 0 °C de bulb humit "
                 "del model menys 200 m, mitjana ponderada per la precipitació; la neu es retalla amb l'MDT (200 m). "
                 "Relació 1 mm d'aigua = 1 cm de neu. Model global de ~25 km: valors orientatius, no substitueix el "
                 "butlletí d'allaus ni la previsió local (Meteocat, AEMET, Météo-France).")
    vistes = {}
    for per in resum["periodes"]:
        h = per["hores"]
        mapa(z, rgb, ext, h, resum, per, os.path.join(W, "neu_%dh.png" % h), win)
        t = "<table><tr><th>Sector</th><th>Neu màx.</th><th>Cota de neu</th></tr>"
        for k, v in per["sectors"].items():
            t += "<tr><td>%s</td><td>%s cm</td><td>%s m</td></tr>" % (k, v["neu_max_cm"], v["cota_neu_m"] or "–")
        vistes[str(h)] = {"etiqueta": "%d h" % h, "img": "neu_%dh.png" % h, "info": t + "</table>", "nota": nota_prev}

    fonts_est = ""
    acum = os.path.join(D, "acumulada.json")
    if os.path.exists(acum):
        ac = json.load(open(acum, encoding="utf-8"))
        est = []
        if os.path.exists(os.path.join(D, "estacions.json")):
            ej = json.load(open(os.path.join(D, "estacions.json"), encoding="utf-8"))
            est = ej["estacions"]
            if ej.get("fonts"):
                fonts_est = ", gruix de neu mesurat: " + ", ".join(ej["fonts"])
        fr_ac = ac["franges"] + [100000]
        fi = hora_local(ac["fins_a"])
        taula_est = ""
        if est:
            taula_est = ("<h2>Gruix de neu mesurat a les estacions</h2><table><tr><th>Estació</th><th>Alt.</th>"
                         "<th>Gruix</th><th>Neu nova 7 d</th><th>Dia</th></tr>")
            for e in est:
                nn = "–" if e.get("neu_nova_7d_cm") is None else "%d cm" % e["neu_nova_7d_cm"]
                taula_est += ("<tr><td>%s <small>(%s)</small></td><td>%d m</td><td><b>%d cm</b></td><td>%s</td>"
                              "<td>%s</td></tr>" % (e["nom"], e["font"], e["alt"], e["gruix_cm"], nn,
                                                    "/".join(e["data"].split("-")[:0:-1])))
            taula_est += "</table>"
        incomplet = ""
        if ac["passades"] < ac["passades_previstes"]:
            incomplet = (" Encara s'està completant l'històric: hi ha %d de %d passades, la resta s'afegeixen "
                         "a les properes actualitzacions." % (ac["passades"], ac["passades_previstes"]))
        nota_ac = ("Neu CAIGUDA segons el model: suma de les primeres 12 h de cada passada de l'ECMWF (00z i 12z), "
                   "retallada amb la cota de neu i l'MDT. No té en compte la fusió, el vent ni l'assentament, així "
                   "que no és el gruix que hi ha a terra. Els punts són el gruix de neu MESURAT a les estacions "
                   "(darrera dada, cm)." + incomplet)
        for per in ac["periodes"]:
            k = per["clau"]
            ini = hora_local(per["des_de"])
            if k == "7d":
                et, tit = "7 dies", "Neu caiguda els darrers 7 dies  ·  %s → %s" % (fmt(ini), fmt(fi))
            else:
                et, tit = "Temporada", "Neu caiguda des del %d/%d  ·  fins %s" % (ini.day, ini.month, fmt(fi))
            mapa(z, rgb, ext, 0, ac, per, os.path.join(W, "neu_acum_%s.png" % k), win,
                 tif=os.path.join(D, "neu_acum_%s.tif" % k), fr=fr_ac, estacions=est,
                 titol=(tit, "ECMWF IFS (12 h de cada passada) + MDT"),
                 peu="Punts: gruix de neu mesurat a les estacions (cm)" if est else "")
            t = "<table><tr><th>Sector</th><th>Neu caiguda màx.</th></tr>"
            for sk, v in per["sectors"].items():
                t += "<tr><td>%s</td><td>%s cm</td></tr>" % (sk, v["neu_max_cm"])
            vistes["acum_" + k] = {"etiqueta": et, "img": "neu_acum_%s.png" % k,
                                   "info": t + "</table>" + taula_est, "nota": nota_ac}

    gen = hora_local(resum["generat"])
    k0 = str(resum["periodes"][-1]["hores"])
    botons = "".join('<button data-k="%s">%s</button>' % (k, v["etiqueta"]) for k, v in vistes.items())
    html = HTML
    for k, v in {"passada": resum["passada"] + " UTC", "generat": fmt(gen).split(" ", 1)[1].rsplit(" ", 1)[0]
                   + " " + gen.strftime("%H:%M"), "botons": botons, "k0": k0, "fonts_est": fonts_est,
                   "v": resum["passada_iso"].replace(":", ""), "vistes": json.dumps(vistes, ensure_ascii=False)}.items():
        html = html.replace("{{%s}}" % k, str(v))
    open(os.path.join(W, "index.html"), "w", encoding="utf-8").write(html)
    print("Web ->", W)


if __name__ == "__main__":
    import matplotlib.patheffects  # noqa
    main()
