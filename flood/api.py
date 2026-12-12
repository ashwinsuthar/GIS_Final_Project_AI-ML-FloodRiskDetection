"""Read-only API for versioned GIS layers, downloadable artifacts and ward explanations."""

import json
import os
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get("FLOOD_OUTPUT", ROOT / "outputs"))
WEB = ROOT / "web/dist"
FILES = {
    "report.json",
    "filings.json",
    "details.json",
    "sources.json",
    "reports.csv",
    "ward_months.csv",
    "training.csv",
    "november.csv",
    "december.csv",
    "susceptibility.tif",
    "risk.png",
    "terrain.png",
    "spread.png",
    "roads.geojson",
    "buildings.geojson",
    "wards.geojson",
    "exposed_roads.geojson",
    "exposed_buildings.geojson",
    "waterways.geojson",
    "inventory.geojson",
}
app = FastAPI(title="Bengaluru Flood Atlas", version="2.0.0")


def run_dir(run):
    if not run or any(c not in "0123456789TZ-abcdef" for c in run):
        raise HTTPException(404, "Unknown run")
    directory = OUTPUT / run
    if (
        not (directory / "report.json").is_file()
        or not (directory / "filings.json").is_file()
    ):
        raise HTTPException(404, "Run unavailable")
    return directory


@app.get("/api/current")
def current():
    try:
        pointer = json.loads((OUTPUT / "current.json").read_text())
    except FileNotFoundError:
        raise HTTPException(
            503, "Build a study run with python -m flood.pipeline --prepare"
        )
    return json.loads(
        (run_dir(pointer["run"]) / "report.json").read_text(encoding="utf8")
    )


@app.get("/api/runs/{run}/files/{name}")
def artifact(run: str, name: str):
    if name not in FILES:
        raise HTTPException(404, "Unknown layer")
    path = run_dir(run) / name
    if not path.is_file():
        raise HTTPException(404, "Layer unavailable")
    return FileResponse(path)


@lru_cache(maxsize=2)
def lookup(path):
    return gpd.read_file(path / "wards.geojson"), json.loads(
        (path / "details.json").read_text(encoding="utf8")
    )


@app.get("/api/runs/{run}/pixel")
def pixel(
    run: str, lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)
):
    folder = run_dir(run)
    wards, details = lookup(folder)
    indices = wards.sindex.query(Point(lon, lat), predicate="within")
    if len(indices) != 1:
        return {"covered": False, "reason": "Outside Bengaluru or on a ward boundary"}
    row = wards.iloc[indices[0]]
    name = row["name"]
    if name not in details:
        return {
            "covered": False,
            "name": name,
            "reason": "Insufficient matching observations",
        }
    return {
        "covered": True,
        "name": name,
        "score": float(row.score),
        "spread": float(row.spread),
        **details[name],
    }


@app.get("/api/runs/{run}/forecast")
def future_prediction(run: str, refresh: bool = False):
    """Estimate next-three-day waterlogging filings, with explicit archive status."""
    from .outlook import forecast

    folder = run_dir(run)
    try:
        return forecast(folder, refresh)
    except (KeyError, OSError, TypeError, ValueError, IndexError) as exc:
        raise HTTPException(
            503,
            "Forecast unavailable. Check the study files and rebuild with python -m flood.forecast.",
        ) from exc


@app.get("/api/runs/{run}/forecast/backtest.csv")
def forecast_validation(run: str):
    from .outlook import fitted
    from .weather import BASE

    try:
        fitted(run_dir(run))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise HTTPException(
            503, "Forecast validation unavailable for this study."
        ) from exc
    return FileResponse(BASE / "backtest.csv", filename="backtest.csv")


if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="dashboard")
