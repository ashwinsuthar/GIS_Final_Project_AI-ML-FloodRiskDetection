"""Serve only dated, validated three-day forecasts for the matching ward study."""

import json
import math
from datetime import date, datetime
from http.client import HTTPException
from threading import Lock
from time import monotonic

import numpy as np

from .weather import BASE, DAY, IST, MODEL, checksum, download, endpoint

_lock = Lock()
_snapshot = None
_last_request = None
_failure = ""


def read(name):
    return json.loads((BASE / name).read_text(encoding="utf8"))


def fitted(folder):
    fit = read("fit.json")
    # Do not attach one study's scores to another run even when names match.
    for key in ("reports.csv", "training.csv", "wards.geojson", "filings.json"):
        if checksum(folder / key) != fit["study"][key]:
            raise ValueError("Mismatched forecast inputs")
    for key in ("history", "backtest"):
        name = "backtest.csv" if key == "backtest" else "history.json"
        if checksum(BASE / name) != fit[key + "_sha256"]:
            raise ValueError("Forecast audit files changed")
    return fit


def check_weather(snapshot, fit, today):
    start = date.fromisoformat(snapshot["first"])
    issued = datetime.fromisoformat(snapshot["fetched"])
    if (
        issued.tzinfo is None
        or issued.astimezone(IST).date() != start - DAY
        or start > today + DAY
        or date.fromisoformat(fit["history_end"]) >= start - DAY
        or snapshot["last"] != str(start)
        or snapshot["model"] != MODEL
        or snapshot["url"] != endpoint(start, start)
    ):
        raise ValueError("Invalid forecast issue or time window")
    cells = snapshot["cells"]
    if [[c["longitude"], c["latitude"]] for c in cells] != fit["points"]:
        raise ValueError("Incompatible weather grid")
    values = np.asarray([c["mm"] for c in cells], float)
    if (
        values.shape != (len(fit["points"]), 1, 3)
        or not np.isfinite(values).all()
        or (values < 0).any()
    ):
        raise ValueError("Missing or invalid forecast rain")
    return start, values[:, 0, :]


def weather(fit, today, refresh):
    """One shared refresh across HTTP requests. Never move stale values to new dates."""
    global _snapshot, _last_request, _failure
    with _lock:
        if _snapshot is None:
            _snapshot = read("outlook.json")
        latest = str(today + DAY)
        if (_snapshot["first"] != latest or refresh) and (
            _last_request is None or monotonic() - _last_request >= 60
        ):
            _last_request = monotonic()
            try:
                fresh = download(today + DAY, today + DAY, timeout=12)
                check_weather(fresh, fit, today)
            except (
                HTTPException,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                IndexError,
            ):
                _failure = "Weather refresh unavailable. Showing the last complete dated snapshot."
            else:
                _snapshot = fresh
                _failure = ""
        return _snapshot, _failure


def predict(fit, snapshot, today, notice=""):
    start, mm = check_weather(snapshot, fit, today)
    end = start + 2 * DAY
    status = (
        "upcoming" if start > today else "in_progress" if today <= end else "expired"
    )
    lag = (start - date.fromisoformat(fit["history_end"])).days
    if lag > 8:
        notice += (
            " The filing history is frozen through "
            + fit["history_end"]
            + ". The gap is longer than the eight days tested. Only rainfall updates."
        )
    params = fit["parameters"]
    features = params["features"]
    weights = np.asarray(params["coefficients"], float)
    centre = np.asarray(params["centre"], float)
    scale = np.asarray(params["scale"], float)
    if np.any(scale <= 0) or len(weights) != len(features):
        raise ValueError("Invalid feature scales")
    rows = []
    for ward in fit["wards"]:
        rain = mm[ward["cell"]]
        x = np.array([*ward["inputs"], np.log1p(rain.sum())])
        effects = weights * ((x - centre) / scale)
        margin = params["intercept"] + float(effects.sum())
        if not np.isfinite(margin):
            raise ValueError("Invalid forecast")
        # Numerically stable inverse logit.
        score = math.exp(-float(np.logaddexp(0.0, -margin)))
        drivers = sorted(
            (
                {"label": label, "effect": float(v)}
                for label, v in zip(features, effects, strict=True)
            ),
            key=lambda item: -abs(item["effect"]),
        )[:3]
        rows.append(
            {**ward, "score": score, "rain_mm": rain.tolist(), "drivers": drivers}
        )
    return {
        **{key: value for key, value in fit.items() if key != "wards"},
        "today": str(today),
        "issued": snapshot["fetched"],
        "start": str(start),
        "end": str(end),
        "status": status,
        "notice": notice.strip(),
        "rows": rows,
        "weather_source": "ECMWF IFS via Open-Meteo · previous runs",
        "weather_url": "https://open-meteo.com/en/docs/previous-runs-api",
        "weather_request": snapshot["url"],
        "weather_sha256": snapshot["sha256_response"],
    }


def forecast(folder, refresh=False):
    fit = fitted(folder)
    today = datetime.now(IST).date()
    snapshot, notice = weather(fit, today, refresh)
    return predict(fit, snapshot, datetime.now(IST).date(), notice)
