"""Publish a reproducible Bengaluru waterlogging-report study, atomically."""

import argparse
import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import geopandas as gpd
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import LeaveOneGroupOut

from .exposure import overlays
from .features import BANDS, CRS, DATES, prepare, write_raster
from .model import evaluate, explain, fit, metrics, probability
from .render import render

ROOT = Path(__file__).resolve().parents[1]
OBS = "https://github.com/Vonter/bbmp-citizen-grievances/blob/"
NEWS = "https://www.newindianexpress.com/cities/bengaluru/2026/"
TARGET = "2026-12"
HOLDOUT = "2026-11"


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False), encoding="utf8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provenance(manifest):
    obs = manifest["observations"]
    sources = [
        (
            "Sahaaya 2.0 · BBMP / Bengaluru Smart City / Mahiti Kanaja · ODbL",
            OBS + obs["revision"] + "/DATA.md",
        ),
        ("Bengaluru · 369 GBA wards", manifest["reference"]["wards"]["url"]),
        (
            "Sentinel-1 RTC · Aug–Nov 2026",
            "https://planetarycomputer.microsoft.com/dataset/sentinel-1-rtc",
        ),
        (
            "Sentinel-2 L2A · Apr, Oct & Nov 2026",
            "https://planetarycomputer.microsoft.com/dataset/sentinel-2-l2a",
        ),
        (
            "Copernicus DEM GLO-30 · static",
            "https://planetarycomputer.microsoft.com/dataset/cop-dem-glo-30",
        ),
        (
            "CHIRPS v3 · Aug–Nov 2026 · November preliminary",
            "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/",
        ),
        (
            "© OpenStreetMap contributors · waterways Aug 31, infrastructure Dec 1",
            "https://www.openstreetmap.org/copyright",
        ),
        (
            "15 September · The New Indian Express",
            NEWS + "Sep/16/evening-rain-blitz-leaves-bengaluru-waterlogged",
        ),
        (
            "5–6 October · The New Indian Express",
            NEWS + "Oct/06/173mm-rainfall-uproots-trees-hits-traffic-across-bengaluru",
        ),
    ]
    return {
        "title": "AI-Powered Urban Flood Risk and Infrastructure Exposure Mapping Using SAR–Optical Data Fusion and Explainable Machine Learning: A Case Study of Bengaluru",
        "event": obs["latest"][:10],
        "region": "Greater Bengaluru",
        "label_type": "Sahaaya 2.0",
        "description": "Each filing records reported waterlogging. A ward with zero filings may still have flooded. The December model ranks reporting likelihood and cannot verify flooded streets or predict water depth.",
        "sources": [{"name": name, "url": url} for name, url in sources],
    }


def inventory(data, meta):
    obs = data / "observations"
    for name, expected in meta["files"].items():
        if digest(obs / name) != expected:
            raise ValueError("Observation checksum mismatch: " + name)
    raw = pd.read_csv(obs / "reports.csv", dtype={"Complaint ID": str})
    if raw["Complaint ID"].duplicated().any() or len(raw) != meta["raw_reports"]:
        raise ValueError("Unexpected complaint inventory")
    records = raw[raw.included].copy()
    records["date"] = records["Grievance Date"].str[:10]
    records["month"] = records.date.str[:7]
    labels = pd.read_csv(obs / "ward_months.csv")
    counts = (
        records[records.month.isin(meta["months"])].groupby(["name", "month"]).size()
    )
    rows = labels.set_index(["name", "month"])
    if (
        not rows.index.is_unique
        or (rows.activity < 1).any()
        or (rows.activity < rows.reports).any()
        or len(counts.index.difference(rows.index))
        or not rows.reports.eq(counts.reindex(rows.index, fill_value=0)).all()
        or not rows.label.eq(rows.reports.gt(0).astype(int)).all()
        or len(records) != meta["matched_reports"]
    ):
        raise ValueError("Ward labels disagree with observed filings")
    return records, labels


def arrays(df):
    return (
        df[BANDS].to_numpy(float),
        df.label.to_numpy(int),
        df.corporation.to_numpy(str),
    )


def build(data, output):
    reference = data / "reference"
    manifest = {
        k: json.loads((data / k / "sources.json").read_text(encoding="utf8"))
        for k in ["source", "observations", "reference"]
    }
    manifest["predictor_dates"] = DATES
    for name, rec in manifest["source"].items():
        if digest(data / "source" / (name + ".tif")) != rec["sha256"]:
            raise ValueError("Source checksum mismatch: " + name)
    if len(manifest["source"]) != 28:
        raise ValueError("Incomplete sensor manifest")
    for name, record in manifest["reference"].items():
        if digest(reference / (name + ".geojson")) != record["file_sha256"]:
            raise ValueError("Reference checksum mismatch: " + name)
    records, labels = inventory(data, manifest["observations"])
    wards = gpd.read_file(reference / "wards.geojson").to_crs(CRS)
    if (
        len(wards) != 369
        or wards.name.nunique() != 369
        or not set(labels.name) <= set(wards.name)
    ):
        raise ValueError("Unexpected Bengaluru geography")
    print("Aggregating observed predictors by ward…", flush=True)
    features, zones, dem, profile = prepare(data / "source", reference, wards)
    table = labels.merge(
        features, on=["name", "month"], how="left", validate="one_to_one"
    )
    valid = table.dropna(subset=BANDS)
    train = valid[valid.month < HOLDOUT]
    test = valid[valid.month == HOLDOUT].copy()
    print(
        "Comparing models on",
        len(train),
        "ward-months. Held out:",
        len(test),
        flush=True,
    )
    report, (first, cal) = evaluate(*arrays(train))
    xx, yy, _ = arrays(test)
    test["score"] = probability(first, cal, xx)
    prevalence = float(train.label.mean())
    report["external_event"] = {
        "samples": len(yy),
        "positives": int(yy.sum()),
        "metrics": metrics(yy, test.score.to_numpy()),
        "baseline": metrics(yy, np.full(len(yy), prevalence)),
        "area_auc": float(roc_auc_score(yy, test.area_km2)),
        "area_ap": float(average_precision_score(yy, test.area_km2)),
        "priority_n": int(np.ceil(len(test) / 5)),
        "hits": {
            k: int(test.nlargest(int(np.ceil(len(test) / 5)), k).label.sum())
            for k in ["score", "area_km2"]
        },
    }
    # Freeze the algorithm before November is added to the December model.
    algorithm = report["algorithm"]
    X, y, groups = arrays(valid)
    fitted = fit(algorithm, X, y, groups)
    future = (
        features[(features.month == TARGET) & features.name.isin(valid.name)]
        .dropna(subset=BANDS)
        .copy()
    )
    query = future[BANDS].to_numpy(float)
    future["score"] = probability(*fitted, query)
    future["spread"] = np.std(
        [
            probability(*fit(algorithm, X[a], y[a], groups[a]), query)
            for a, _ in LeaveOneGroupOut().split(X, y, groups)
        ],
        axis=0,
    )
    method, contributions, bases = explain(fitted[0], query)
    thresholds = future.score.quantile([0.4, 0.8]).tolist()
    future["priority"] = future.score >= thresholds[1]
    wards = wards.merge(
        future[["name", "score", "spread", "priority"]],
        on="name",
        how="left",
        validate="one_to_one",
    )
    wards["priority"] = wards.score >= thresholds[1]
    filings = {}
    for name, batch in records.sort_values("date", ascending=False).groupby("name"):
        filings[name] = (
            batch[["Complaint ID", "date", "Grievance Status"]]
            .rename(columns={"Complaint ID": "id", "Grievance Status": "status"})
            .to_dict("records")
        )
    details = {}
    for i, (_, row) in enumerate(future.iterrows()):
        drivers = [
            {"feature": feature, "value": float(v), "shap": float(weight)}
            for feature, v, weight in zip(
                BANDS, query[i], contributions[i], strict=True
            )
        ]
        details[row["name"]] = {
            "base": float(bases[i]),
            "drivers": sorted(drivers, key=lambda d: -abs(d["shap"])),
        }
    wards["reports"] = wards.name.map(records.groupby("name").size()).where(
        wards.name.isin(labels.name)
    )
    wards.loc[wards.name.isin(labels.name) & wards.reports.isna(), "reports"] = 0
    output.mkdir(parents=True, exist_ok=True)
    run = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    with TemporaryDirectory(dir=output, prefix=".stage-") as tmp:
        stage = Path(tmp)

        def burn(col):
            return np.r_[np.nan, wards[col].to_numpy(float)][zones]

        prob, sd = burn("score"), burn("spread")
        write_raster(
            stage / "susceptibility.tif",
            [prob, sd],
            ["ward_reporting_score", "fold_std"],
            profile,
        )
        bounds = render(stage, [prob, sd, dem], profile, thresholds)
        exposure = overlays(reference, stage, wards)
        wards.to_crs(4326).to_file(stage / "wards.geojson", driver="GeoJSON")
        # One actual polygon per ward, with observed monthly counts, never geocoded pins.
        monthly = labels.pivot(index="name", columns="month", values="reports")
        wards[["name", "geometry"]].join(monthly, on="name").to_crs(4326).to_file(
            stage / "inventory.geojson", driver="GeoJSON"
        )
        save(stage / "details.json", details)
        save(stage / "filings.json", filings)
        save(stage / "sources.json", manifest)
        for name in ("reports.csv", "ward_months.csv"):
            shutil.copyfile(data / "observations" / name, stage / name)
        table.to_csv(stage / "training.csv", index=False)
        test.to_csv(stage / "november.csv", index=False)
        future.to_csv(stage / "december.csv", index=False)
        joblib.dump(
            {"model": fitted[0], "calibrator": fitted[1], "bands": BANDS},
            stage / "model.joblib",
            compress=3,
        )
        report.update(
            run=run,
            provenance=provenance(manifest),
            bounds=bounds,
            pixel_m=30,
            thresholds=thresholds,
            exposure=exposure,
            observations=manifest["observations"],
            refit=len(valid),
            skipped=len(table) - len(valid),
            explanation=method,
        )
        save(stage / "report.json", report)
        stage.rename(output / run)
    pointer = output / (run + ".json")
    save(pointer, {"run": run})
    os.replace(pointer, output / "current.json")
    print("Activated", run, algorithm, exposure, report["external_event"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=ROOT / "data/bengaluru")
    p.add_argument("--output", type=Path, default=ROOT / "outputs")
    p.add_argument(
        "--prepare",
        action="store_true",
        help="Compatibility flag. Features are always rebuilt.",
    )
    args = p.parse_args()
    build(args.data.resolve(), args.output.resolve())
