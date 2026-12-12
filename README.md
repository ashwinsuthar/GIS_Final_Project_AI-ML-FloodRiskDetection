# AI-Powered Urban Flood Risk and Infrastructure Exposure Mapping Using SAR–Optical Data Fusion and Explainable Machine Learning: A Case Study of Bengaluru

**What the map measures.** A record in the [Sahaaya 2.0 municipal archive](https://github.com/Vonter/bbmp-citizen-grievances/tree/d5f684c452af479ffdf577f6574873857041e0cc) establishes that a complaint was filed. The model ranks Bengaluru wards by likelihood of a waterlogging filing. It has no field-verified street-level wet/dry inventory. Use this atlas for exploratory analysis, never for emergency routing, damage claims or parcel-level flood prediction.

## Run locally

The bundled results and frontend run without fetching new data. With Python 3.13 on Windows, run the following from the repository root.

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn flood.api:app --host 127.0.0.1 --port 8017
~~~

Open [the dashboard](http://127.0.0.1:8017/) or [FastAPI documentation](http://127.0.0.1:8017/docs). The existing start.ps1 and Docker Compose use port 8000. Rebuild the frontend after source edits with Node 22 or newer.

~~~powershell
npm.cmd --prefix web ci
npm.cmd --prefix web run build
~~~

## Trace a filing from map to training label

1. Choose **Filings · 5–6 Oct** and select **Hennur**. The ward panel lists complaint **21274604**, filed 5 October. Indiranagar has **21274993** on 6 October. Shivajinagar has **21258281** on 15 September.
2. Look up the ID in [reports.csv](data/bengaluru/observations/reports.csv). The source date, category, status, original ward and zone, matched name and inclusion flag are preserved. Names of staff, contact details and free-text remarks are omitted.
3. Find the corresponding ward and month in [ward_months.csv](data/bengaluru/observations/ward_months.csv). At least one matched qualifying complaint gives label 1. Zero means no qualifying complaint among recorded portal activity. An unreported flood, repeat filings for the same event and different reporting rates across wards are all possible.
4. **Sources & exports** offers the observed predictors with those labels, the November holdout scores, December estimates, exact acquisition IDs, SHA-256 hashes, queries and GIS layers. The training CSV includes November because those rows are used for the December refit. November was excluded during algorithm selection and its own evaluation.

The [pinned municipal source](data/bengaluru/observations/sources.json) covers 1 September through 6 December 2026 in this extraction. Archive end is the latest timestamp in the portal snapshot. The latest included waterlogging filing was 4 December. Dates are filing dates as published. They do not prove the exact time or cause of inundation. The archive mirror discloses AI assistance with code and documentation. The observations are municipal records. This project uses no language-model labels, invented coordinates, random dry controls or SAR-derived target values.

| Period in 2026 | Eligible filings | Wards with a filing | Model use |
|---|---:|---:|---|
| September | 243 | 112 | Selection and fitting |
| October | 220 | 118 | Selection and fitting |
| November | 78 | 58 | Later-month evaluation, then refit |
| 1–6 December | 4 | 4 | Display only |

The two source categories are Road Maintenance (Engg) water stagnation and Projects Central road stagnation / water logging. Exact category strings are in the manifest. Of 577 records, six failed normalized ward-plus-zone matching and 26 matched records were excluded for status. Registered, reopened, in-progress and closed filings count as reports. Even a closed filing does not certify inundation. Portal activity matched 364 of 369 GBA wards in each training month. The five unmatched wards are left blank. Historical administrative changes and reporting delays can affect coverage.

The 15 September filter has 31 eligible filings and 5–6 October has 69. The New Indian Express separately documented [September waterlogging near Manyata Tech Park](https://www.newindianexpress.com/cities/bengaluru/2026/Sep/16/evening-rain-blitz-leaves-bengaluru-waterlogged) and [October waterlogging including Hennur and the Hoodi underpass](https://www.newindianexpress.com/cities/bengaluru/2026/Oct/06/173mm-rainfall-uproots-trees-hits-traffic-across-bengaluru). These articles provide context only. No news location was converted to a training observation.

## GIS and predictor dates

[Raster manifest](data/bengaluru/source/sources.json) · [Vector manifest](data/bengaluru/reference/sources.json) · [Feature calculation](flood/features.py)

| Target month | Sentinel-1 RTC | Sentinel-2 L2A | Monthly CHIRPS v3 |
|---|---|---|---|
| Sep 2026 | 22 Aug | 22 Apr | Aug |
| Oct 2026 | 27 Sep | 22 Apr | Sep |
| Nov 2026 | 21 Oct | 29 Oct | Oct |
| Dec 2026 | 14 Nov | 23 Nov | Nov, preliminary |

All dates in the table are 2026. April provides clear optical land observations before the monsoon months. It can miss later land-cover changes. Sensor acquisition dates precede each target month. Product release lags, updated complaint statuses and retrospective selection of imagery preclude claims of a live forecast. December is an in-month screening exercise. The rainfall grid is coarse and resampling does not produce street-scale measurements.

The 30 m EPSG:32643 grid is used for **feature aggregation**. The statistical unit is one ward-month. The 15 inputs are mean radar VV and VH in dB and their difference, NDVI, NDWI, NDBI, elevation, slope, sine and cosine of aspect, D8 contributing cell count, topographic wetness index, distance to mapped waterways, previous-month rainfall and ward area. Vegetated and bare land pixels use Sentinel-2 scene classes 4 and 5 with the L2A reflectance offset. Optical and radar coverage fractions are exported. Missing predictor values are excluded. Static Copernicus GLO-30 terrain and OpenStreetMap waterways as of 31 August provide context. Mapped channels approximate drainage and cannot describe capacity or blockages. The bounded terrain grid truncates external catchments.

December scores are constant across a ward. The GIS raster has reporting score and fold standard deviation bands. The latter measures variation when different corporations are omitted, without providing confidence bounds. The top fifth is a relative screening cutoff, independent of the 0.5 classification threshold. On 1 December OSM extracts, approximately 551.0 of 1,538.8 km of major road ways and 552 of 1,431 covered civic or institutional building ways intersect those 73 wards. This is co-location within wards. It cannot establish how many assets flooded. OSM coverage varies, divided roads may have multiple ways, and residential buildings and minor streets are outside these counts.

## Model evaluation

Four algorithms are compared for SAR alone, optical alone, combined SAR and optical, and full fusion. The 728 September–October ward-months are split by city corporation, keeping both months for a ward together. Random stratified folds are a secondary comparison. The winning full-fusion algorithm maximizes spatial average precision. Internal calibration uses three grouped folds within each training partition. The spatial comparisons informed selection, so the later November evaluation is particularly important.

| Full fusion | Spatial average precision | Spatial ROC AUC |
|---|---:|---:|
| XGBoost | 0.4938 | 0.7037 |
| Extra Trees | 0.4924 | 0.6966 |
| Random Forest | 0.4875 | 0.7072 |
| Logistic regression | 0.4219 | 0.6248 |

XGBoost and Extra Trees are close. The calibrated XGBoost model achieved November ROC AUC 0.727, average precision 0.332 and Brier score 0.144 versus 0.158 for constant training prevalence. At 0.5 it detected 16 of 58 positive wards, missed 42 and raised 27 false positives. F1 was 0.317. Accuracy of 81.0% was below the 84.1% achieved by always predicting no report.

Ward area dominated TreeSHAP. Ranking solely by area gave November AUC 0.695 and average precision 0.300. The model's top 73 captured 23 reporting wards, versus 25 for the 73 largest wards. This limits the evidence for using the top-fifth list operationally. Neither model quality nor the area comparison establishes physical flood risk. A physical flood classifier needs independent, time-matched georeferenced flooded and surveyed dry observations, including measurement methods, coverage and evidence IDs. A ward filing cannot be converted into those observations.

The chosen model was refitted on 1,092 ward-months after the November evaluation. TreeSHAP contributions explain its raw margin before calibration and are associations. Neither complaint totals, activity, ward identifiers nor December filings are predictors.

## Reproduce and audit

~~~powershell
.\.venv\Scripts\python tools/acquire_reports.py --verify
.\.venv\Scripts\python -m flood.pipeline --prepare
.\.venv\Scripts\python -m unittest discover -s tests -v
~~~

The first command verifies a pinned archive SHA-256 and re-extracts records in a temporary directory for comparison. It downloads the upstream archive if absent. Keep the raw archive in the ignored local cache. The pipeline rebuilds from the supplied files offline, checks digests, reconciles every ward label, creates a versioned run under outputs and switches current.json only after publication. The tests use real observations. A holdout is a subset of actual observations withheld for evaluation.

For source re-acquisition, run tools/acquire_vectors.py, tools/acquire_reports.py, then tools/acquire_rasters.py with the same Python interpreter and rerun the pipeline. These scripts target fixed versions, dates and scene IDs. The CHIRPS preliminary source may be revised or withdrawn. Retain the bundled snapshot for reproducibility. The Earth Engine script offers visual cross-checks only. GRD and RTC processing differ.

Optional PostGIS import after starting Docker Desktop and freeing the configured ports follows below.

~~~powershell
docker compose --profile spatial up -d --build --wait
docker compose exec db psql -U atlas -d flood_atlas -f /sql/import.sql
~~~

## Data credits

- [Sahaaya 2.0 archive and licence](https://github.com/Vonter/bbmp-citizen-grievances) from BBMP, Bengaluru Smart City and Mahiti Kanaja via Vonter. The adapted complaint database is available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Some contents are copyright BBMP.
- [Bengaluru ward geometry](https://github.com/urbanmorph/notf/blob/4962a36a8ea106bacc1187c7a551a6bbf126ac89/website/public/assets/data/boundaries/bengaluru-wards.geojson) via Urban Morph. [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) supply waterways, roads and selected building ways under ODbL.
- Copernicus Sentinel data (2026) and Copernicus DEM via [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/catalog). Rainfall via [UCSB Climate Hazards Center CHIRPS v3](https://data.chc.ucsb.edu/products/CHIRPS/v3.0/).
