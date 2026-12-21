# ❄️ Neu prevista al Pirineu

Mapa de neu nova prevista per a 24, 48 i 72 h, amb la cota de neu, que s'actualitza sol
dues vegades al dia (cap a les 9:40 i les 21:40) i es publica a GitHub Pages.

## Com funciona
1. `neu_pirineu.py` baixa la darrera passada del model **ECMWF IFS** (dades obertes, 0,25°):
   precipitació, i temperatura, humitat i geopotencial als nivells de pressió.
2. Per a cada interval de 6 h calcula la **cota de neu** (isoterma 0 °C de bulb humit − 200 m)
   i reparteix la precipitació sobre l'**MDT Copernicus a 200 m**: neu on el terreny és per
   sobre de la cota (franja d'aiguaneu de ±100 m). 1 mm d'aigua = 1 cm de neu.
3. Fa polígons per franges de cm (`neu_prevista.gpkg`) i un resum per sectors (`resum.json`).
4. `acumulada.py` suma les primeres 12 h de cada passada (00z i 12z) des de l'1 de novembre:
   **neu caiguda** els darrers 7 dies i en tota la temporada, segons el model (sense fusió).
   Els camps de cada passada es guarden a `dades/historic/` (cache de GitHub Actions); les que
   falten es baixen de l'arxiu de l'ECMWF, unes quantes a cada execució.
5. `estacions.py` baixa el **gruix de neu mesurat** a les estacions de Météo-France (dades
   obertes) i, si hi ha el secret `METEOCAT_API_KEY`, també les del Meteocat (XEMA).
6. `web.py` dibuixa els mapes i la pàgina `index.html`.

## Posar-ho en marxa
- *Settings → Pages → Build and deployment → Source: GitHub Actions*.
- *Actions → Actualitza mapa de neu → Run workflow* per fer la primera publicació.
- Al grup de WhatsApp, fixa l'enllaç de la pàgina (`https://USUARI.github.io/neu-pirineu/`).

## Estacions del Meteocat (opcional)
Demana una clau gratuïta a https://apidocs.meteocat.gencat.cat/ i desa-la a
*Settings → Secrets and variables → Actions → New repository secret* amb el nom
`METEOCAT_API_KEY`.

## QGIS
La web també publica `neu_prevista.gpkg` (EPSG:25831), que es pot carregar directament a QGIS.
També pots executar `neu_pirineu.py` des de la consola de Python de QGIS.

Valors orientatius d'un model global: no substitueixen el butlletí d'allaus ni la previsió local.
Dades: ECMWF Open Data (CC-BY-4.0), Copernicus DEM GLO-90 (© ESA/DLR).
