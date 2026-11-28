"""Exact vector intersections with the modeled and high-susceptibility pixel footprints."""

import json

import geopandas as gpd
import numpy as np
import shapely
from rasterio.features import shapes
from shapely.geometry import box, shape

from .features import CRS

HIGH = 0.65
LOW = 0.35


def footprint(mask, transform):
    return shapely.union_all(
        [
            shape(g)
            for g, _ in shapes(mask.astype("uint8"), mask=mask, transform=transform)
        ]
    )


def export(frame, path):
    path.write_text(frame.to_crs(4326).to_json(drop_id=True), encoding="utf8")


def overlays(reference, dest, prob, profile):
    transform = profile["transform"]
    h, w = prob.shape
    boundary = box(
        *[min(x) for x in zip(transform * (0, 0), transform * (w, h))],
        *[max(x) for x in zip(transform * (0, 0), transform * (w, h))],
    )
    valid = footprint(np.isfinite(prob), transform)
    high = footprint(prob >= HIGH, transform)
    base = {
        "area_km2": valid.area / 1e6,
        "high_km2": high.area / 1e6,
        "coverage_pct": 100 * valid.area / boundary.area,
    }
    for layer in ("roads", "buildings", "waterways"):
        frame = gpd.read_file(reference / (layer + ".geojson")).to_crs(CRS)
        frame.geometry = frame.geometry.make_valid()
        frame = frame.clip(boundary, keep_geom_type=True).copy()
        if frame.empty:
            raise ValueError(f"Empty clipped {layer}")
        export(frame, dest / (layer + ".geojson"))
        if layer == "waterways":
            continue
        covered = frame.geometry.intersection(valid)
        cut = frame.geometry.intersection(high)
        if layer == "roads":
            km = float(cut.length.sum() / 1000)
            total = float(covered.length.sum() / 1000)
            base.update(
                road_km=km,
                road_covered_km=total,
                road_all_km=float(frame.length.sum() / 1000),
                road_pct=100 * km / total if total else None,
            )
            exposed = frame.set_geometry(cut)
            exposed = exposed.explode(index_parts=False)
            exposed = exposed[exposed.geom_type.eq("LineString") & (exposed.length > 0)]
        else:
            use = cut.area > 0
            n = int(use.sum())
            total = int((covered.area > 0).sum())
            base.update(
                buildings=n,
                buildings_covered=total,
                buildings_all=len(frame),
                building_pct=100 * n / total if total else None,
            )
            exposed = frame.loc[use]
        export(exposed, dest / ("exposed_" + layer + ".geojson"))
    wards = gpd.read_file(reference / "wards.geojson").to_crs(CRS)
    if "KGISWardName" in wards:
        wards = wards.rename(columns={"KGISWardName": "name"})
    if "name" not in wards:
        raise ValueError("Ward polygons need a name field")
    wards = wards[["name", "geometry"]].clip(boundary, keep_geom_type=True).copy()
    wards["covered_km2"] = wards.geometry.intersection(valid).area / 1e6
    wards["high_km2"] = wards.geometry.intersection(high).area / 1e6
    wards["high_pct"] = np.divide(
        100 * wards.high_km2,
        wards.covered_km2,
        out=np.zeros(len(wards)),
        where=wards.covered_km2 > 0,
    )
    export(wards, dest / "wards.geojson")
    base["wards"] = json.loads(
        wards.drop(columns="geometry")
        .sort_values("high_km2", ascending=False)
        .to_json(orient="records")
    )
    return base
