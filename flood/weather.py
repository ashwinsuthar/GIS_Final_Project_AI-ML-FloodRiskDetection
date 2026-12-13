"""Bengaluru ECMWF IFS prior-run precipitation, with fixed leads for replay."""

import argparse
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np

IST = timezone(timedelta(hours=5, minutes=30))
DAY = timedelta(days=1)
BASE = Path(__file__).resolve().parents[1] / "data" / "bengaluru" / "forecast"
URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODEL = "ecmwf_ifs"
# Sample the forecast grid across the study extent. These are query locations,
# never observation labels. Use the actual grid centres returned by ECMWF.
POINTS = [
    (lat, lon)
    for lat in [12.86, 12.94, 13.02, 13.10]
    for lon in [77.48, 77.56, 77.64, 77.72, 77.80]
]
FIELDS = [f"precipitation_previous_day{n}" for n in (2, 3, 4)]
FIRST = date(2026, 10, 1)
LAST = date(2026, 12, 3)


def endpoint(first, last):
    return (
        URL
        + "?"
        + urlencode(
            {
                "latitude": ",".join(str(y) for y, x in POINTS),
                "longitude": ",".join(str(x) for y, x in POINTS),
                "hourly": ",".join(FIELDS),
                "timezone": "Asia/Kolkata",
                "models": MODEL,
                "cell_selection": "nearest",
                "start_date": first.isoformat(),
                "end_date": (last + 3 * DAY).isoformat(),
            }
        )
    )


def aggregate(items, first, last):
    if not isinstance(items, list) or len(items) != len(POINTS):
        raise ValueError("Missing forecast grid cells")
    n = (last - first).days + 1
    hours = [
        (datetime.combine(first, datetime.min.time()) + timedelta(hours=h)).isoformat(
            timespec="minutes"
        )
        for h in range(24 * (n + 3))
    ]
    cells = {}
    for item in items:
        hourly = item["hourly"]
        if (
            hourly["time"] != hours
            or item["utc_offset_seconds"] != 19800
            or any(item["hourly_units"][f] != "mm" for f in FIELDS)
        ):
            raise ValueError("Invalid time axis or rainfall units")
        key = (float(item["latitude"]), float(item["longitude"]))
        if not (12.73 < key[0] < 13.25 and 77.35 < key[1] < 77.91):
            raise ValueError("Unexpected weather location")
        daily = []
        for i, field in enumerate(FIELDS):
            # Precipitation at 01:00 covers the preceding hour. Include midnight at end.
            values = np.asarray(
                hourly[field][1 + 24 * i : 1 + 24 * (i + n)], float
            ).reshape(n, 24)
            if not np.isfinite(values).all() or np.min(values) < 0:
                missing = np.where((~np.isfinite(values) | (values < 0)).any(axis=1))[0]
                raise ValueError(
                    f"Missing {field} for {key}: {[str(first + int(j) * DAY) for j in missing[:10]]}"
                )
            daily.append(values.sum(axis=1))
        cells[key] = np.round(np.stack(daily, axis=1), 3)
    return [
        {"latitude": lat, "longitude": lon, "mm": values.tolist()}
        for (lat, lon), values in sorted(cells.items())
    ]


def download(first, last, timeout=20):
    url = endpoint(first, last)
    with urlopen(url, timeout=timeout) as response:
        raw = response.read()
    cells = aggregate(json.loads(raw), first, last)
    return {
        "fetched": datetime.now(IST).isoformat(timespec="seconds"),
        "url": url,
        "model": MODEL,
        "sha256_response": hashlib.sha256(raw).hexdigest(),
        "first": str(first),
        "last": str(last),
        "cells": cells,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--outlook-only",
        action="store_true",
        help="Refresh just the offline forecast, leaving the training archive untouched.",
    )
    args = parser.parse_args()
    BASE.mkdir(exist_ok=True, parents=True)
    today = datetime.now(IST).date()
    for name, first, last in [
        ("history", FIRST, LAST),
        ("outlook", today + DAY, today + DAY),
    ]:
        if name == "history" and args.outlook_only:
            continue
        data = download(first, last, 90)
        if name == "outlook" and (BASE / "fit.json").is_file():
            from .outlook import check_weather

            check_weather(
                data, json.loads((BASE / "fit.json").read_text(encoding="utf8")), today
            )
        print(
            name,
            data["fetched"],
            len(data["cells"]),
            np.percentile([c["mm"] for c in data["cells"]], [0, 50, 90, 100]),
            flush=True,
        )
        temporary = BASE / (name + ".tmp")
        temporary.write_text(
            json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf8"
        )
        temporary.replace(BASE / (name + ".json"))


def checksum(path):
    """Hash text consistently for both Windows and Unix git checkouts."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


if __name__ == "__main__":
    main()
