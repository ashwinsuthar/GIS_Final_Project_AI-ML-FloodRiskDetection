"""Render matched web overlays in Web Mercator with a transparent nodata channel."""

import numpy as np
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import array_bounds
from rasterio.warp import calculate_default_transform, reproject, transform_bounds


def render(dest, bands, profile, thresholds):
    LOW, HIGH = thresholds
    prob, disagreement, dem = bands
    bounds = array_bounds(*prob.shape, profile["transform"])
    transform, w, h = calculate_default_transform(
        profile["crs"], 3857, prob.shape[1], prob.shape[0], *bounds
    )

    def warp(a):
        out = np.full((h, w), np.nan, dtype="float32")
        reproject(
            a.astype("float32"),
            out,
            src_transform=profile["transform"],
            src_crs=profile["crs"],
            dst_transform=transform,
            dst_crs=3857,
            src_nodata=np.nan,
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
        return out

    def image(name, values, colors, stops):
        grid = warp(values)
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        for i in range(3):
            rgba[:, :, i] = np.interp(
                np.nan_to_num(grid), stops, [c[i] for c in colors]
            ).astype("uint8")
        rgba[:, :, 3] = np.isfinite(grid) * 255
        Image.fromarray(rgba).save(dest / (name + ".png"))

    # Hard class breaks match the exposure calculations.
    classes = np.where(prob < LOW, 0.0, np.where(prob < HIGH, 1.0, 2.0))
    classes[~np.isfinite(prob)] = np.nan
    image("risk", classes, [(86, 167, 153), (240, 186, 89), (211, 83, 53)], [0, 1, 2])
    image(
        "spread",
        disagreement,
        [(239, 235, 214), (159, 137, 185), (74, 54, 118)],
        [0, 0.15, 0.35],
    )
    image(
        "terrain",
        dem,
        [(181, 202, 176), (226, 226, 196), (163, 145, 110)],
        np.nanpercentile(dem, [0, 50, 100]),
    )
    left, bottom, right, top = transform_bounds(
        3857, 4326, *array_bounds(h, w, transform)
    )
    return [[bottom, left], [top, right]]
