"""Three-day Sahaaya filing forecast. Completely independent of the monthly model."""

import json
from datetime import date

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .pipeline import ROOT, digest, inventory
from .weather import BASE, DAY, FIRST, LAST, MODEL, checksum, endpoint

# Use a fixed pre-study landscape to avoid treating monthly products as available
# on their observation date, or importing predictions from the monthly model.
LAND = {
    "area_km2": "Ward area",
    "waterway_m": "Distance to waterway",
    "slope_deg": "Slope",
    "twi": "Terrain wetness",
    "vv_db": "Radar VV",
    "vh_db": "Radar VH",
    "ndvi": "Vegetation index",
    "ndbi": "Built-up index",
}
FEATURES = [
    "Prior filing rate",
    "Recent filings",
    *LAND.values(),
    "Forecast precipitation",
]
LAG = 8  # first forecast date minus last day of usable filing history
HISTORY_END = LAST + 2 * DAY
EVAL_START = date(2026, 11, 3)
ARTIFACTS = ("reports.csv", "training.csv", "wards.geojson", "filings.json")


def inputs(folder):
    manifest = json.loads((folder / "sources.json").read_text(encoding="utf8"))
    records, labels = inventory(ROOT / "data/bengaluru", manifest["observations"])
    if (
        digest(folder / "reports.csv")
        != manifest["observations"]["files"]["reports.csv"]
    ):
        raise ValueError("Mismatched study filings")
    records = records[records.date <= str(HISTORY_END)].copy()
    if manifest["observations"]["latest"][:10] <= str(HISTORY_END):
        raise ValueError("Incomplete end of filing archive")
    meta = manifest["predictor_dates"]["2026-09"]
    if max(meta[0], meta[1]) >= str(FIRST):
        raise ValueError("Future predictor in historical profile")
    table = pd.read_csv(
        folder / "training.csv", usecols=["name", "month", "corporation", *LAND]
    )
    base = table[table.month == "2026-09"].set_index("name").sort_index()
    cohort = set(labels.loc[labels.month == "2026-09", "name"])
    if (
        not base.index.is_unique
        or set(base.index) != cohort
        or not set(records.name) <= cohort
    ):
        raise ValueError("Inconsistent September cohort")
    weather = json.loads((BASE / "history.json").read_text(encoding="utf8"))
    if weather["url"] != endpoint(FIRST, LAST) or weather["model"] != MODEL:
        raise ValueError("Wrong historical weather source")
    centres = np.array([[c["longitude"], c["latitude"]] for c in weather["cells"]])
    # Use a point inside each ward solely for selecting the nearest sampled grid cell.
    wards = gpd.read_file(folder / "wards.geojson").set_index("name").loc[base.index]
    reps = wards.to_crs(32643).representative_point()
    grid = gpd.GeoSeries(gpd.points_from_xy(*centres.T), crs=4326).to_crs(32643)
    dist, idx = cKDTree(np.c_[grid.x, grid.y]).query(np.c_[reps.x, reps.y])
    if dist.max() > 15000:
        raise ValueError("Forecast grid does not cover the city")
    mm = np.array([c["mm"] for c in weather["cells"]], float)
    if (
        mm.shape != (len(grid), (LAST - FIRST).days + 1, 3)
        or not np.isfinite(mm).all()
        or mm.min() < 0
    ):
        raise ValueError("Missing historical rainfall forecasts")
    base["cell"] = idx
    return base, records, mm[idx], centres.tolist()


def profile(base, records, cutoff):
    """Only complaints already filed on or before the lagged cutoff."""
    history = records[records.date <= str(cutoff)]
    recent = history[history.date >= str(cutoff - 20 * DAY)]
    frame = base.copy()
    for key, subset in [("reports", history), ("recent", recent)]:
        frame[key] = subset.groupby("name").size().reindex(base.index, fill_value=0)
    frame["last"] = history.groupby("name").date.max()
    # Normalise the cumulative count to 30 calendar days of archive coverage.
    days = (cutoff - date(2026, 9, 1)).days + 1
    frame[FEATURES[0]] = np.log1p(frame.reports * 30 / days)
    frame[FEATURES[1]] = np.log1p(frame.recent)
    for key, label in LAND.items():
        frame[label] = (
            np.log1p(base[key]) if key in ("area_km2", "waterway_m") else base[key]
        )
    return frame


def windows(base, records, rain):
    parts = []
    for offset in range(0, (LAST - FIRST).days + 1, 3):
        start = FIRST + offset * DAY
        end = start + 2 * DAY
        cutoff = start - LAG * DAY
        f = profile(base, records, cutoff)
        f[FEATURES[-1]] = np.log1p(rain[:, offset, :].sum(axis=1))
        outcome = records[records.date.between(str(start), str(end))]
        f["label"] = f.index.isin(outcome.name).astype(int)
        f["start"], f["end"], f["cutoff"] = str(start), str(end), str(cutoff)
        parts.append(f.reset_index())
    return pd.concat(parts, ignore_index=True)


def fit(frame):
    # L2 regularisation, natural prevalence. No invented controls or oversampling.
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(
        frame[FEATURES], frame.label
    )


def performance(y, p):
    return {
        "auc": float(roc_auc_score(y, p)),
        "ap": float(average_precision_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
    }


def validate(frame):
    folds = []
    for start, test in frame[frame.start >= str(EVAL_START)].groupby(
        "start", sort=True
    ):
        cutoff = test.cutoff.iloc[0]
        train = frame[frame.end <= cutoff]
        if train.empty or train.end.max() >= start:
            raise ValueError("Invalid time split")
        scores = fit(train).predict_proba(test[FEATURES])[:, 1]
        baseline = LogisticRegression(max_iter=1000).fit(
            np.log1p(train[["reports"]]), train.label
        )
        count_score = baseline.predict_proba(np.log1p(test[["reports"]]))[:, 1]
        folds.append(
            test[
                ["name", "start", "end", "cutoff", "reports", "recent", "label"]
            ].assign(model=scores, baseline=count_score, train_end=train.end.max())
        )
    results = pd.concat(folds, ignore_index=True)

    def captured(field):
        return sum(
            int(group.nlargest(int(np.ceil(len(group) / 5)), field).label.sum())
            for _, group in results.groupby("start")
        )

    evaluation = {
        "start": results.start.min(),
        "end": results.end.max(),
        "windows": results.start.nunique(),
        "samples": len(results),
        "positives": int(results.label.sum()),
        "metrics": performance(results.label, results.model),
        "baseline": performance(results.label, results.baseline),
        "captured": captured("model"),
        "baseline_captured": captured("baseline"),
    }
    return evaluation, results


def train(folder):
    base, records, rain, points = inputs(folder)
    samples = windows(base, records, rain)
    evaluation, results = validate(samples)
    model = fit(samples)
    scaler, regression = model.steps[0][1], model.steps[1][1]
    f = profile(base, records, HISTORY_END)
    f["last"] = f["last"].astype(object).where(f["last"].notna(), None)
    rows = (
        f[["corporation", "cell", "reports", "recent", "last"]]
        .reset_index()
        .to_dict("records")
    )
    for record, values in zip(rows, f[FEATURES[:-1]].to_numpy(), strict=True):
        record["inputs"] = values.tolist()
    params = {
        "features": FEATURES,
        "centre": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coefficients": regression.coef_[0].tolist(),
        "intercept": float(regression.intercept_[0]),
    }
    return {
        "algorithm": "L2 logistic regression",
        "parameters": params,
        "history_end": str(HISTORY_END),
        "training_windows": samples.start.nunique(),
        "training_samples": len(samples),
        "evaluation": evaluation,
        "observations": len(records),
        "points": points,
        "wards": rows,
        "study": {k: checksum(folder / k) for k in ARTIFACTS},
        "history_sha256": digest(BASE / "history.json"),
    }, results


if __name__ == "__main__":
    outputs = ROOT / "outputs"
    folder = outputs / json.loads((outputs / "current.json").read_text())["run"]
    fitted, results = train(folder)
    results.to_csv(BASE / "backtest.csv", index=False, lineterminator="\n")
    fitted["backtest_sha256"] = digest(BASE / "backtest.csv")
    tmp = BASE / "fit.tmp"
    tmp.write_text(
        json.dumps(fitted, allow_nan=False, ensure_ascii=False), encoding="utf8"
    )
    tmp.replace(BASE / "fit.json")
    print(fitted["evaluation"])
    print(dict(zip(FEATURES, fitted["parameters"]["coefficients"])))
