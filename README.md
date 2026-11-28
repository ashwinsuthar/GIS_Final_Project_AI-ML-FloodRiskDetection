# Bengaluru Flood Atlas

**AI-powered urban flood susceptibility and infrastructure exposure mapping using SAR–optical fusion and explainable machine learning**

IIIT Bangalore GIS project · Ashwin Suthar (MT2025024), Lanka Lakshmisivani Reddy (MT2025067), Rinku Kumari Pareta (MT2025102), Ruturaj Dnyandeo Wairkar (MT2025108).

The included study replays the **5 September 2022 Bellandur–Kaikondrahalli event**. Its 30 m grid covers 21.08 km² in southeastern Bengaluru. The app opens with an executed model, real satellite windows, event-date infrastructure, and downloadable GIS layers. All map layers and frontend assets are served locally.

## Run on Windows

From this project directory, the prepared environment can launch the dashboard with:

```powershell
.\.venv\Scripts\python -m uvicorn flood.api:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000) or [the interactive API documentation](http://127.0.0.1:8000/docs). The preview launched during implementation uses port **8017**.

For a fresh checkout, install Python 3.13 and create an environment. The compiled frontend is included.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\start.ps1
```

To edit the frontend, use Node 22.14 or later in the Node 22 line. Run `npm.cmd --prefix web ci` and `npm.cmd --prefix web run build`. For live editing, start the API on 8000 and run `npm.cmd --prefix web run dev` in another terminal.

## Demonstrate the project

1. Open **Map explorer**. Turn on **High-zone roads** and **High-zone buildings**. The exposure totals count only intersections with the high class.
2. Click a colored cell to inspect its calibrated score, between-fold standard deviation and three strongest signed TreeSHAP contributions. A blank cell gives its coverage status.
3. Choose **Model disagreement** to locate cells where the four spatial training folds predict differently. The indicator measures model instability. Its units are score standard deviation.
4. Open **Model evaluation** and switch between spatial and random folds. Compare the two single-sensor rows with **SAR + optical** to isolate sensor fusion. **Fusion** adds terrain, hydrology and rainfall.
5. Use **Sources & exports** to download the susceptibility GeoTIFF, exposed ways, intersecting buildings, ward summaries, inventory or machine-readable evaluation. In QGIS, load band 1 with class breaks at 0.35 and 0.65. Band 2 contains fold disagreement. Overlay the GeoJSON vectors using on-the-fly reprojection.

## Results from the bundled run

| Pilot measurement | Result |
|---|---:|
| Modeled land | 16.4394 km² (77.98% of the grid) |
| High-score land at threshold 0.65 | 1.1520 km² |
| Road length inside high-score cells | 2.561 km of 234.096 covered km (1.09%) |
| Buildings intersecting high-score cells | 9 of 4,981 covered footprints (0.18%) |
| Inventory | 103 positive candidates, 309 sampled controls |
| Spatial evaluation | 98 occupied 450 m blocks, 4 outer folds |
| Calibrated fused XGBoost | ROC AUC 0.954, average precision 0.799, F1 0.817, Brier 0.069 |

**Research finding.** Spatial ROC AUC for XGBoost was 0.585 with SAR, 0.826 with optical inputs, 0.832 with both sensors, and 0.956 with both sensors plus context, before calibration. The sensor-only gain over optical was small. The contextual predictors account for most of the observed improvement. The full Random Forest also performed well (0.958 spatial ROC AUC). Elevation and slope had the largest mean absolute SHAP contributions for the full XGBoost model. This experiment supports a comparison on one proxy inventory. Generalization to other storms and wards requires additional observations.

## Data, labels and model design

| Input | Product and treatment |
|---|---|
| Radar predictors | Sentinel-1A IW RTC, relative orbit 165, 12 Aug 2022. Mean linear power over output cells, followed by conversion to VV and VH dB and their dB difference. |
| Optical predictors | Sentinel-2A L2A, tile 43PGQ, 16 Aug 2022. Original product DN offset removed. NDVI, NDWI and NDBI. Scene classification retains vegetation and bare/built land. Water, clouds, shadows and other unsuitable classes are masked. |
| Terrain | Copernicus GLO-30 **surface** elevation, slope and circular aspect components. Priority-flood depression filling followed by steepest D8 routing supplies contributing-cell count and a wetness index. Edge catchments are truncated by the pilot extent. |
| Rainfall | CHIRPS v3 final satellite-disaggregated daily fields summed for 29 Aug–4 Sep. Four native-cell totals span about 96.6–130.2 mm. Resampling preserves the coarse rainfall support. |
| Infrastructure | OpenStreetMap history at 00:00 UTC on 5 Sep 2022. All highway-tagged ways (including paths), closed building ways and waterway-tagged ways. Mapped waterways act as a drainage proxy. Building relations and unmapped assets are outside this inventory. |
| Reporting boundaries | DataMeet 243-ward BBMP layer clipped to the grid. Figures describe partial ward coverage under this boundary vintage. |
| Reference inventory | Median-filtered event VV (5 Sep) and recovery VV (17 Sep), same orbit, restricted to valid land below 7° slope. A candidate has event VV below −14 dB and recovery brighter by at least 3 dB. Controls have both acquisitions above −11 dB and change within 2 dB. Ambiguous cells stay unlabeled. |

The source windows are bundled in `data/source`. Exact STAC item IDs, bands and CHIRPS URLs are in `data/source/sources.json`. The active run also contains its predictor stack and inventory. The projected grid uses WGS 84 / UTM zone 43N (EPSG:32643). File downloads use native GeoTIFF and WGS 84 GeoJSON. The Leaflet PNG overlays are independently warped to Web Mercator for display.

**Interpretation limits.** The radar rules identify candidate inundation and stable controls. Urban radar shadow, open ground and changing surfaces can mimic water. The sampled 1:3 class ratio affects calibrated scores. The 7° eligibility rule also constrains how terrain importance can be interpreted. Field-confirmed labels, flood depths, exhaustive drain coverage and independent event validation are unavailable in the bundled run. Exposure measures asset overlap with modeled classes. A score describes susceptibility under this study’s sampling design.

**Validation.** Four stratified spatial folds keep each 450 m block intact and provide one out-of-fold prediction per sample. Adjacent blocks may share a boundary. Random stratified folds use the same observations. The calibration step fits a sigmoid to three inner group-held-out folds for each outer training set. The final deployed XGBoost uses all training samples and a separate grouped out-of-fold sigmoid. The primary classification metrics use threshold 0.50. The cartographic high zone uses 0.65. Average precision summarizes the precision–recall curve. The report includes confusion matrices, fold summaries, reliability bins, accuracy, precision, recall, F1, IoU, Brier and ROC AUC. Global SHAP uses held-out rows. Local SHAP adds to the fitted model’s raw log-odds before sigmoid calibration.

The [2026 Bengaluru baseline](https://doi.org/10.1016/j.scs.2026.107158) already studies spatial validation, explainability and exposure. This project's contribution is a reproducible comparison of sensor-only fusion and full-context models, with nested spatial calibration, cell-level explanations and measured infrastructure exposure on an independently assembled pilot. Published results are excluded from the project metrics.

## Reproduce or extend the study

```powershell
.\.venv\Scripts\python -m flood.pipeline --prepare
.\.venv\Scripts\python -m unittest discover -s tests -v
```

This rebuilds inputs from the included source windows, refits eight configurations and publishes a new immutable run. `outputs/current.json` switches only after all run artifacts have been written. Set `FLOOD_OUTPUT` when serving a different outputs directory. The tests check spatial split isolation, flow routing, raster area, exposed geometry, the API and local SHAP additivity.

To retrieve the public inputs again, run `python tools/acquire_rasters.py` and `python tools/acquire_vectors.py` with the environment active. Existing satellite windows are reused. The official BBMP/OpenCity low-lying-area KML was catalogued but its download was blocked during implementation. Its locations would be susceptibility references and would require event-specific verification before use as labels. [OpenCity resource](https://data.opencity.in/dataset/flooding-locations-in-bengaluru-urban/resource/62ceac3b-f6e2-4dd1-ae9f-be80b1f2fda8)

For independent labels or another event, supply a named-band stack in the exact `flood/features.py:BANDS` order, and a Point GeoJSON with integer `label` (0/1), `event` and `source`. Each event needs its own pre-event stack and one distinct observation per valid pixel. Use a copy of `data/pilot.json` with revised metadata, event date, label type and sources. Supply corresponding roads, buildings, waterways and ward polygons under the custom data directory’s `reference` subfolder. Input geometries need a declared CRS. Infrastructure uses `id`; wards use `name` or `KGISWardName`.

```powershell
python -m flood.pipeline --data study --stack study/train.tif --inventory study/train.geojson --metadata study/metadata.json --test-stack study/later.tif --test-inventory study/later.geojson --output study/outputs
```

For Earth Engine users, `gee/export_sources.js` prepares aligned raw inputs using GRD, harmonized surface reflectance, SRTM and CHIRPS v2. It is an alternative product configuration. Keep these exports in a separate study folder and identify the products in its metadata. Earth Engine execution requires a registered project.

## Deployment and spatial database

The Python service serves the compiled app and versioned files from the same origin. `GET /api/current` describes the active experiment. `GET /api/runs/{run}/pixel?lon=…&lat=…` supplies a cell-level explanation. `GET /api/runs/{run}/files/{name}` serves the GIS artifacts. A database is optional for the bundled run.

```powershell
docker compose up --build atlas
docker compose --profile spatial up -d --wait db
docker compose exec -T db psql -U atlas -d flood_atlas -f /sql/import.sql
```

Run the database commands in another terminal if the app is in the foreground. The transaction imports the active run into `atlas.study` and a GiST-indexed `atlas.feature` table, keyed by run, layer and feature ordinal. Re-importing the same immutable run is idempotent. QGIS can connect to PostgreSQL on localhost port 5433. The development password is `local-atlas`; set `ATLAS_DB_PASSWORD` before the first database creation to override it. The Docker Compose configuration was checked. The Docker engine was unavailable for a container or PostGIS execution test.

## Attribution

Contains modified Copernicus Sentinel data (2022), Copernicus DEM GLO-30 and Climate Hazards Center CHIRPS v3 daily rainfall. Acquisition details are listed in the source manifest and the dashboard catalogue. Road, building and waterway data © OpenStreetMap contributors, available under the Open Database License. Bengaluru municipal boundary data by the DataMeet India community, CC BY 4.0. Boundaries and infrastructure have been clipped, reprojected and intersected with the model output. [Planetary Computer](https://planetarycomputer.microsoft.com/catalog) · [CHIRPS v3](https://www.chc.ucsb.edu/data/chirps3) · [OSM licensing](https://www.openstreetmap.org/copyright) · [DataMeet Bengaluru](https://github.com/datameet/Municipal_Spatial_Data/tree/master/Bangalore)
