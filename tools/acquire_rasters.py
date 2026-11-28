"""Retrieve the matched scene windows and seven antecedent CHIRPS daily fields."""

import datetime as dt
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import certifi
import numpy as np
import rasterio as rio
from catalog import BBOX, search
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import reproject, transform_bounds

DEST = Path(__file__).resolve().parents[1] / "data/source"
CRS = "EPSG:32643"
WEST, SOUTH, EAST, NORTH = transform_bounds(
    "EPSG:4326", CRS, *map(float, BBOX.split(","))
)
TRANSFORM = from_origin(np.floor(WEST / 30) * 30, np.ceil(NORTH / 30) * 30, 30, 30)
SHAPE = (
    int(np.ceil((TRANSFORM.f - SOUTH) / 30)),
    int(np.ceil((EAST - TRANSFORM.c) / 30)),
)


def save(name, array):
    with rio.open(
        DEST / (name + ".tif"),
        "w",
        driver="GTiff",
        dtype="float32",
        count=1,
        height=SHAPE[0],
        width=SHAPE[1],
        crs=CRS,
        transform=TRANSFORM,
        compress="deflate",
        nodata=-9999,
    ) as dst:
        dst.write(np.where(np.isfinite(array), array, -9999).astype("float32"), 1)


def grid(src, method):
    out = np.full(SHAPE, np.nan, dtype="float32")
    reproject(
        rio.band(src, 1),
        out,
        dst_transform=TRANSFORM,
        dst_crs=CRS,
        src_nodata=src.nodata,
        dst_nodata=np.nan,
        resampling=method,
    )
    return out


def fetch_asset(item, band, name, method):
    asset = item["assets"][band]
    url = "https://planetarycomputer.microsoft.com/api/sas/v1/sign?" + urlencode(
        {"href": asset["href"]}
    )
    with urlopen(url, timeout=40) as r:
        signed = json.load(r)["href"]
    with (
        rio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            GDAL_HTTP_MAX_RETRY="2",
            GDAL_HTTP_TIMEOUT="45",
            CURL_CA_BUNDLE=certifi.where(),
        ),
        rio.open(signed) as src,
    ):
        out = grid(src, method)
    if not np.isfinite(out).any():
        raise ValueError("No coverage for " + name)
    save(name, out)
    print(name, np.nanpercentile(out, [5, 95]), flush=True)


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    sar = search("sentinel-1-rtc", "2022-08-01/2022-09-18")
    optical = search("sentinel-2-l2a", "2022-08-16/2022-08-17")
    before, event, after = [
        next(i for i in sar if date in i["id"])
        for date in ["20220812", "20220905", "20220917"]
    ]
    opt = next(i for i in optical if i["id"].endswith("20220816T195118"))
    dem = search("cop-dem-glo-30")[0]
    scenes = [
        (before, "vv", "vv"),
        (before, "vh", "vh"),
        (event, "vv", "event_vv"),
        (after, "vv", "recovery_vv"),
        (dem, "data", "dem"),
    ]
    scenes.extend((opt, b, b) for b in ["B03", "B04", "B08", "B11", "SCL"])
    provenance = {}
    for item, band, name in scenes:
        provenance[name] = {
            "collection": item["collection"],
            "item": item["id"],
            "asset": band,
            "asset_metadata": item["assets"][band].get("raster:bands"),
        }
        if not (DEST / (name + ".tif")).exists():
            fetch_asset(
                item,
                band,
                name,
                Resampling.nearest if band == "SCL" else Resampling.average,
            )
    rain = np.zeros(SHAPE, dtype="float32")
    urls = []
    for day in range(7):
        date = dt.date(2022, 9, 4) - dt.timedelta(days=day)
        url = (
            "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/sat/"
            + f"{date.year}/chirps-v3.0.sat.{date:%Y.%m.%d}.tif"
        )
        urls.append(url)
        with (
            urlopen(url, timeout=60) as r,
            MemoryFile(r.read()) as mem,
            mem.open() as src,
        ):
            rain += grid(src, Resampling.nearest)
    save("rain_7d", rain)
    provenance["rain_7d"] = {"urls": urls, "units": "mm", "native_resolution_deg": 0.05}
    (DEST / "sources.json").write_text(json.dumps(provenance, indent=2))
    print("Saved scene provenance and antecedent rainfall", flush=True)


if __name__ == "__main__":
    main()
