"""Acquire actual satellite, terrain and rainfall data on one Bengaluru UTM grid."""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import certifi
import numpy as np
import rasterio as rio
from catalog import BBOX, scene, search
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import reproject, transform_bounds

DEST = Path(__file__).resolve().parents[1] / "data/bengaluru/source"
CRS = "EPSG:32643"
WEST, SOUTH, EAST, NORTH = transform_bounds(4326, CRS, *map(float, BBOX.split(",")))
TRANSFORM = from_origin(np.floor(WEST / 30) * 30, np.ceil(NORTH / 30) * 30, 30, 30)
SHAPE = (
    int(np.ceil((TRANSFORM.f - SOUTH) / 30)),
    int(np.ceil((EAST - TRANSFORM.c) / 30)),
)
CHC = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/"
SAR = ["2026-08-22", "2026-09-27", "2026-10-21", "2026-11-14"]
OPTICAL = ["2026-04-22", "2026-10-29", "2026-11-23"]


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


def remote(item, band):
    href = item["assets"][band]["href"]
    url = "https://planetarycomputer.microsoft.com/api/sas/v1/sign?" + urlencode(
        {"href": href}
    )
    with urlopen(url, timeout=45) as r:
        signed = json.load(r)["href"]
    with (
        rio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            GDAL_HTTP_TIMEOUT="65",
            GDAL_HTTP_MAX_RETRY="2",
            CURL_CA_BUNDLE=certifi.where(),
        ),
        rio.open(signed) as src,
    ):
        return grid(src, Resampling.nearest if band == "SCL" else Resampling.average)


def fetch(name, metadata, read):
    path = DEST / (name + ".tif")
    saved = DEST / (name + ".json")
    if path.exists() and saved.exists():
        stored = json.loads(saved.read_text())
        if (
            stored.get("source") == metadata
            and stored["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            return stored
    for attempt in range(3):
        try:
            array = read()
            if not np.isfinite(array).any():
                raise ValueError("No valid observations for " + name)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(4)
    tmp = path.with_suffix(".partial")
    with rio.open(
        tmp,
        "w",
        driver="GTiff",
        count=1,
        crs=CRS,
        transform=TRANSFORM,
        width=SHAPE[1],
        height=SHAPE[0],
        dtype="float32",
        nodata=-9999,
        compress="deflate",
        predictor=3,
    ) as dst:
        dst.write(np.where(np.isfinite(array), array, -9999).astype("float32"), 1)
        dst.set_band_description(1, name)
    tmp.replace(path)
    record = {
        "source": metadata,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    saved.write_text(json.dumps(record, indent=2))
    print(name, np.nanpercentile(array, [5, 95]), flush=True)
    return record


def rainfall(url):
    with urlopen(url, timeout=90) as r, MemoryFile(r.read()) as mem, mem.open() as src:
        return grid(src, Resampling.nearest)


def main():
    DEST.mkdir(exist_ok=True, parents=True)
    jobs = {}
    with ThreadPoolExecutor(3) as pool:
        for date in SAR + OPTICAL:
            radar = date in SAR
            item = scene("sentinel-1-rtc" if radar else "sentinel-2-l2a", date)
            for band in ["vv", "vh"] if radar else ["B03", "B04", "B08", "B11", "SCL"]:
                name = date + "_" + band
                meta = {
                    "date": date,
                    "item": item["id"],
                    "collection": item["collection"],
                    "band": band,
                    "asset": item["assets"][band]["href"],
                    "metadata": item["assets"][band].get("raster:bands"),
                }
                jobs[name] = pool.submit(
                    fetch, name, meta, lambda i=item, b=band: remote(i, b)
                )
        dem = sorted(search("cop-dem-glo-30"), key=lambda i: i["id"])

        def mosaic():
            return np.fmax.reduce([remote(i, "data") for i in dem])

        jobs["dem"] = pool.submit(
            fetch,
            "dem",
            {"collection": "cop-dem-glo-30", "items": [i["id"] for i in dem]},
            mosaic,
        )
        for month in ["08", "09", "10", "11"]:
            name = "rain_2026_" + month
            base = (
                "monthly/global/tifs/"
                if month != "11"
                else "prelim/monthly/global/tifs/"
            )
            url = CHC + base + "chirps-v3.0.2026." + month + ".tif"
            jobs[name] = pool.submit(
                fetch,
                name,
                {"url": url, "units": "mm", "preliminary": month == "11"},
                lambda u=url: rainfall(u),
            )
    records = {k: v.result() for k, v in jobs.items()}
    (DEST / "sources.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
