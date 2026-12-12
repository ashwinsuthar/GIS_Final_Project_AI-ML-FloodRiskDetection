"""Aggregate observed pre-month predictors over actual ward polygons."""

import heapq

import geopandas as gpd
import numpy as np
import rasterio as rio
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt

SAR = ["vv_db", "vh_db", "vv_vh_db"]
OPTICAL = ["ndvi", "ndwi", "ndbi"]
CONTEXT = [
    "elevation_m",
    "slope_deg",
    "aspect_sin",
    "aspect_cos",
    "flow_cells",
    "twi",
    "waterway_m",
    "rain_month_mm",
    "area_km2",
]
BANDS = SAR + OPTICAL + CONTEXT
GROUPS = {
    "SAR": SAR,
    "Optical": OPTICAL,
    "SAR + optical": SAR + OPTICAL,
    "Fusion": BANDS,
}
NODATA = -9999.0
CRS = "EPSG:32643"
D8 = [(r, c) for r in (-1, 0, 1) for c in (-1, 0, 1) if (r, c) != (0, 0)]


def accumulation(dem, cell):
    """Priority-flood fill and epsilon flat routing followed by steepest D8 descent."""
    h, w = dem.shape
    filled = dem.astype(float).copy()
    seen = np.zeros((h, w), dtype=bool)
    seen[[0, -1], :] = True
    seen[:, [0, -1]] = True
    queue = [(filled[r, c], int(r), int(c)) for r, c in zip(*np.where(seen))]
    heapq.heapify(queue)
    while queue:
        z, r, c = heapq.heappop(queue)
        for dr, dc in D8:
            i, j = r + dr, c + dc
            if 0 <= i < h and 0 <= j < w and not seen[i, j]:
                seen[i, j] = True
                filled[i, j] = max(filled[i, j], z + 1e-6)
                heapq.heappush(queue, (filled[i, j], i, j))
    padded = np.pad(filled, 1, constant_values=np.inf)
    best = np.zeros_like(filled)
    target = np.full((h, w), -1, dtype=int)
    index = np.arange(h * w).reshape(h, w)
    for dr, dc in D8:
        other = padded[1 + dr : 1 + dr + h, 1 + dc : 1 + dc + w]
        grade = (filled - other) / (cell * np.hypot(dr, dc))
        use = grade > best
        target[use] = index[use] + dr * w + dc
        best[use] = grade[use]
    count = np.ones(h * w)
    dest = target.ravel()
    for idx in np.argsort(filled.ravel())[::-1]:
        if dest[idx] >= 0:
            count[dest[idx]] += count[idx]
    return count.reshape(h, w)


def write_raster(path, arrays, names, profile):
    profile = {
        **profile,
        "driver": "GTiff",
        "count": len(names),
        "dtype": "float32",
        "nodata": NODATA,
        "compress": "deflate",
    }
    with rio.open(path, "w", **profile) as dst:
        for i, (band, name) in enumerate(zip(arrays, names, strict=True), 1):
            dst.write(np.where(np.isfinite(band), band, NODATA).astype("float32"), i)
            dst.set_band_description(i, name)


def db(a):
    return 10 * np.log10(np.where(a > 0, a, np.nan))


# Target month -> earlier radar and optical scenes, previous rainfall month.
DATES = {
    "2026-09": ("2026-08-22", "2026-04-22", "2026_08"),
    "2026-10": ("2026-09-27", "2026-04-22", "2026_09"),
    "2026-11": ("2026-10-21", "2026-10-29", "2026_10"),
    "2026-12": ("2026-11-14", "2026-11-23", "2026_11"),
}


def prepare(source, reference, wards):
    with rio.open(source / "dem.tif") as ds:
        profile = ds.profile.copy()

    def read(name):
        with rio.open(source / (name + ".tif")) as src:
            if any(
                src.profile[k] != profile[k]
                for k in ("transform", "crs", "width", "height")
            ):
                raise ValueError(f"Misaligned source band {name}")
            return src.read(1, masked=True).astype("float32").filled(np.nan)

    dem = read("dem")
    if not np.isfinite(dem).all():
        raise ValueError("Terrain window has missing elevations")
    cell = profile["transform"].a
    dy, dx = np.gradient(dem, cell)
    steepness = np.hypot(dx, dy)
    slope = np.degrees(np.arctan(steepness))
    aspect = np.arctan2(-dx, dy)
    flow = accumulation(dem, cell)
    wetness = np.log(flow * cell / np.maximum(steepness, 0.001))
    waterways = gpd.read_file(reference / "waterways.geojson").to_crs(CRS)
    channels = rasterize(
        waterways.geometry,
        out_shape=dem.shape,
        transform=profile["transform"],
        all_touched=True,
        fill=0,
        default_value=1,
    )
    if not channels.any():
        raise ValueError("No mapped waterway intersects this grid")
    distance = distance_transform_edt(channels == 0) * cell
    import pandas as pd

    zones = rasterize(
        ((geom, i) for i, geom in enumerate(wards.geometry, 1)),
        out_shape=dem.shape,
        transform=profile["transform"],
    )
    total = np.bincount(zones.ravel())[1:]
    if (
        len(total) != len(wards)
        or not total.all()
        or cell != 30
        or profile["crs"] != CRS
    ):
        raise ValueError("Expected complete 30 m Bengaluru UTM grid")

    def mean(grid):
        valid = np.isfinite(grid) & (zones > 0)
        zone = zones[valid]
        n = np.bincount(zone, minlength=len(total) + 1)[1:]
        sums = np.bincount(zone, weights=grid[valid], minlength=len(total) + 1)[1:]
        return np.divide(sums, n, out=np.full_like(sums, np.nan), where=n > 0)

    def ndi(a, b):
        return np.clip((a - b) / np.where(a + b > 0, a + b, np.nan), -1, 1)

    context = [
        mean(g)
        for g in [dem, slope, np.sin(aspect), np.cos(aspect), flow, wetness, distance]
    ]
    rows = []
    for month, (radar, optical, rain) in DATES.items():
        if max(radar[:7], optical[:7], rain.replace("_", "-")) >= month:
            raise ValueError("Predictors must precede target month")
        vv, vh = [db(read(radar + "_" + b)) for b in ("vv", "vh")]
        # Sentinel-2 L2A PB 05.xx, BOA_ADD_OFFSET = -1000 DN.
        green, red, nir, swir = [
            read(optical + "_" + b) - 1000 for b in ("B03", "B04", "B08", "B11")
        ]
        land = np.isin(read(optical + "_SCL"), [4, 5])
        indices = [ndi(nir, red), ndi(green, nir), ndi(swir, nir)]
        land &= np.isfinite(indices).all(axis=0)
        sar = np.isfinite(vv) & np.isfinite(vh)
        values = [mean(np.where(sar, g, np.nan)) for g in (vv, vh, vv - vh)]
        values.extend(mean(np.where(land, g, np.nan)) for g in indices)
        values.extend(
            context + [mean(read("rain_" + rain)), wards.area.to_numpy() / 1e6]
        )
        frame = pd.DataFrame(dict(zip(BANDS, values, strict=True)))
        frame["name"] = wards.name.to_numpy()
        frame["corporation"] = wards.corporation.to_numpy()
        frame["month"] = month
        frame["sar_fraction"] = mean(sar)
        frame["clear_land_fraction"] = mean(land)
        rows.append(frame)
    return (
        pd.concat(rows, ignore_index=True),
        zones,
        np.where(zones, dem, np.nan),
        profile,
    )
