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
4. `web.py` dibuixa els mapes i la pàgina `index.html`.

## Posar-ho en marxa
- *Settings → Pages → Build and deployment → Source: GitHub Actions*.
- *Actions → Actualitza mapa de neu → Run workflow* per fer la primera publicació.
- Al grup de WhatsApp, fixa l'enllaç de la pàgina (`https://USUARI.github.io/neu-pirineu/`).

## QGIS
La web també publica `neu_prevista.gpkg` (EPSG:25831), que es pot carregar directament a QGIS.
També pots executar `neu_pirineu.py` des de la consola de Python de QGIS.

Valors orientatius d'un model global: no substitueixen el butlletí d'allaus ni la previsió local.
Dades: ECMWF Open Data (CC-BY-4.0), Copernicus DEM GLO-90 (© ESA/DLR).
