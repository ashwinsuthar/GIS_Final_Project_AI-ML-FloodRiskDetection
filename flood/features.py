"""Common 30 m grid, terrain routing and event-separated SAR proxy inventory."""

import heapq

import geopandas as gpd
import numpy as np
import rasterio as rio
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt, median_filter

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
    "rain_7d_mm",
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


def load_stack(path):
    with rio.open(path) as src:
        if src.crs != rio.crs.CRS.from_string(CRS) or list(src.descriptions) != BANDS:
            raise ValueError(f"Expected {CRS} and named bands {BANDS}")
        if (
            src.transform.b
            or src.transform.d
            or src.transform.a <= 0
            or src.transform.e != -src.transform.a
        ):
            raise ValueError("Expected a north-up square metric grid")
        return src.read(masked=True).astype("float32").filled(np.nan), src.profile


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


def prepare(source, reference, dest):
    dest.mkdir(parents=True, exist_ok=True)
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
    vv, vh = db(read("vv")), db(read("vh"))
    # Original August 2022 PB04.00 L2A product uses a -1000 DN reflectance offset.
    green, red, nir, swir = [read(b) - 1000 for b in ("B03", "B04", "B08", "B11")]

    def ndi(a, b):
        return np.clip((a - b) / np.where(a + b > 0, a + b, np.nan), -1, 1)

    scl = read("SCL")
    land = np.isin(scl, [4, 5])
    predictors = np.array(
        [
            vv,
            vh,
            vv - vh,
            ndi(nir, red),
            ndi(green, nir),
            ndi(swir, nir),
            dem,
            slope,
            np.sin(aspect),
            np.cos(aspect),
            flow,
            wetness,
            distance,
            read("rain_7d"),
        ]
    )
    predictors[:, ~land] = np.nan
    write_raster(dest / "predictors.tif", predictors, BANDS, profile)
    event, recovery = [
        median_filter(db(read(b)), size=3) for b in ("event_vv", "recovery_vv")
    ]
    valid = np.isfinite(predictors).all(axis=0) & (slope < 7)
    positive = valid & (event < -14) & (recovery - event >= 3)
    negative = (
        valid & (event > -11) & (recovery > -11) & (np.abs(event - recovery) <= 2)
    )
    labels = np.full(dem.shape, np.nan)
    labels[positive] = 1
    labels[negative] = 0
    write_raster(dest / "sar_candidates.tif", [labels], ["sar_proxy"], profile)
    # Retain all positive candidates and a deterministic sample of stable background.
    rng = np.random.default_rng(42)
    pos, neg = np.flatnonzero(positive), np.flatnonzero(negative)
    if not len(pos) or not len(neg):
        raise ValueError(
            f"Insufficient proxy classes ({len(pos)} positive, {len(neg)} negative)"
        )
    sample = np.r_[
        pos, rng.choice(neg, size=min(len(neg), len(pos) * 3), replace=False)
    ]
    rows, cols = np.unravel_index(sample, dem.shape)
    x, y = rio.transform.xy(profile["transform"], rows, cols)
    points = gpd.GeoDataFrame(
        {
            "label": labels.ravel()[sample].astype(int),
            "event": "2022-09-05",
            "source": "S1 RTC change proxy",
        },
        geometry=gpd.points_from_xy(x, y),
        crs=CRS,
    )
    points.to_crs(4326).to_file(dest / "inventory.geojson", driver="GeoJSON")
    print(
        f"Proxy inventory: {len(pos)} darkening/recovery pixels, {len(sample) - len(pos)} stable controls",
        flush=True,
    )
