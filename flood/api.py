"""Read-only API for versioned GIS layers, downloadable artifacts and pixel explanations."""

import json
import os
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import rasterio as rio
import xgboost as xgb
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pyproj import Transformer

from .features import BANDS

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get("FLOOD_OUTPUT", ROOT / "outputs"))
WEB = ROOT / "web/dist"
FILES = {
    "report.json",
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
app = FastAPI(title="Bengaluru Flood Atlas", version="1.0.0")


def run_dir(run):
    if not run or any(c not in "0123456789TZ-abcdef" for c in run):
        raise HTTPException(404, "Unknown run")
    directory = OUTPUT / run
    if not (directory / "report.json").is_file():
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
    return FileResponse(run_dir(run) / name)


@lru_cache(maxsize=2)
def fitted(path):
    return joblib.load(path / "model.joblib")


@app.get("/api/runs/{run}/pixel")
def pixel(
    run: str, lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)
):
    folder = run_dir(run)
    with rio.open(folder / "susceptibility.tif") as ds:
        x, y = Transformer.from_crs(4326, ds.crs, always_xy=True).transform(lon, lat)
        if not (
            ds.bounds.left <= x < ds.bounds.right
            and ds.bounds.bottom < y <= ds.bounds.top
        ):
            return {"covered": False, "reason": "Outside the study grid"}
        cell = next(ds.sample([(x, y)], masked=True))
        if np.ma.getmaskarray(cell).any():
            return {"covered": False, "reason": "Masked or missing observations"}
    with rio.open(folder / "predictors.tif") as ds:
        values = next(ds.sample([(x, y)]))
    model = fitted(folder)["model"]
    shap = model.get_booster().predict(
        xgb.DMatrix(values[None, :]), pred_contribs=True
    )[0]
    return {
        "covered": True,
        "score": float(cell[0]),
        "spread": float(cell[1]),
        "base_margin": float(shap[-1]),
        "drivers": sorted(
            [
                {"feature": n, "value": float(v), "shap": float(s)}
                for n, v, s in zip(BANDS, values, shap[:-1], strict=True)
            ],
            key=lambda d: -abs(d["shap"]),
        ),
    }


if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="dashboard")
