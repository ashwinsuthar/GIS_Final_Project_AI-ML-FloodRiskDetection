"""Build an immutable, validated atlas run and atomically activate it."""

import argparse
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

from .exposure import HIGH, LOW, overlays
from .features import BANDS, load_stack, prepare, write_raster
from .model import evaluate, metrics, probability, samples
from .render import render

ROOT = Path(__file__).resolve().parents[1]


def event_dates(path):
    dates = pd.to_datetime(
        gpd.read_file(path, columns=["event"]).event, utc=True, errors="raise"
    )
    return set(dates.dt.strftime("%Y-%m-%d"))


def build(args):
    data, output = args.data.resolve(), args.output.resolve()
    reference = data / "reference"
    if args.prepare:
        prepare(data / "source", reference, data / "processed")
    stack = args.stack or data / "processed/predictors.tif"
    inventory = args.inventory or data / "processed/inventory.geojson"
    meta_path = args.metadata or data / "pilot.json"
    provenance = json.loads(meta_path.read_text(encoding="utf-8"))
    expected = {
        "title",
        "region",
        "event",
        "label_type",
        "description",
        "inputs",
        "ward_vintage",
        "sources",
    }
    if not expected.issubset(provenance) or not isinstance(provenance["sources"], list):
        raise ValueError("Metadata must follow data/pilot.json, including source links")
    train_event = event_dates(inventory)
    if train_event != {provenance["event"]}:
        raise ValueError("Inventory event must match the study metadata")
    if bool(args.test_stack) != bool(args.test_inventory):
        raise ValueError("Provide both independent-event stack and inventory")
    cube, profile = load_stack(stack)
    X, y, groups = samples(inventory, cube, profile, args.block)
    print("Fitting spatial and random comparisons …", flush=True)
    scores, model, sig, folds = evaluate(X, y, groups)
    if args.test_stack:
        if train_event.intersection(event_dates(args.test_inventory)):
            raise ValueError("Independent evaluation requires a distinct event")
        test, meta = load_stack(args.test_stack)
        xx, yy, _ = samples(args.test_inventory, test, meta, args.block)
        if len(set(yy)) < 2:
            raise ValueError("External evaluation needs both classes")
        scores["external_event"] = {
            "samples": len(yy),
            "metrics": metrics(yy, probability(model, sig, xx)),
        }
    valid = np.isfinite(cube).all(axis=0)
    xx = cube[:, valid].T
    prob = np.full(valid.shape, np.nan, dtype="float32")
    spread = prob.copy()
    prob[valid] = probability(model, sig, xx)
    spread[valid] = np.std([probability(m, c, xx) for m, c in folds], axis=0)
    output.mkdir(parents=True, exist_ok=True)
    run = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    with TemporaryDirectory(dir=output, prefix=".stage-") as tmp:
        stage = Path(tmp)
        write_raster(
            stage / "susceptibility.tif",
            [prob, spread],
            ["calibrated_score", "fold_std"],
            profile,
        )
        shutil.copy2(stack, stage / "predictors.tif")
        shutil.copy2(inventory, stage / "inventory.geojson")
        joblib.dump(
            {"model": model, "calibrator": sig, "bands": BANDS},
            stage / "model.joblib",
            compress=3,
        )
        exposure = overlays(reference, stage, prob, profile)
        bounds = render(
            stage, [prob, spread, cube[BANDS.index("elevation_m")]], profile
        )

        report = {
            "run": run,
            "provenance": provenance,
            "bounds": bounds,
            "block_m": args.block,
            "pixel_m": profile["transform"].a,
            "thresholds": [LOW, HIGH],
            "exposure": exposure,
            **scores,
        }
        (stage / "report.json").write_text(
            json.dumps(report, indent=2, allow_nan=False), encoding="utf8"
        )
        stage.rename(output / run)
    pointer = output / (run + ".json")
    pointer.write_text(json.dumps({"run": run}), encoding="utf8")
    os.replace(pointer, output / "current.json")
    print(
        f"Activated {run}: {scores['samples']} samples, spatial calibrated AUC {scores['calibrated']['auc']:.3f}"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=ROOT / "data")
    p.add_argument("--output", type=Path, default=ROOT / "outputs")
    p.add_argument(
        "--prepare",
        action="store_true",
        help="Rebuild the pilot features and proxy inventory",
    )
    p.add_argument("--stack", type=Path)
    p.add_argument("--inventory", type=Path)
    p.add_argument("--metadata", type=Path)
    p.add_argument("--test-stack", type=Path)
    p.add_argument("--test-inventory", type=Path)
    p.add_argument("--block", type=int, default=450)
    args = p.parse_args()
    if args.block <= 0:
        p.error("Block size must be positive")
    if (args.stack or args.inventory) and args.metadata is None:
        p.error("Supply explicit provenance with --metadata for custom inputs")
    build(args)
