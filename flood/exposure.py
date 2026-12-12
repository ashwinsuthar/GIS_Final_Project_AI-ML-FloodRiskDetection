"""Measure mapped infrastructure inside ward screening polygons in metres."""

import shutil

import geopandas as gpd

from .features import CRS


def overlays(reference, stage, wards):
    modeled = wards[wards.score.notna()]
    high = modeled[modeled.priority]
    covered = modeled.geometry.union_all()
    mask = high.geometry.union_all()
    shutil.copyfile(reference / "waterways.geojson", stage / "waterways.geojson")
    result = {
        "area_km2": covered.area / 1e6,
        "high_km2": mask.area / 1e6,
        "modeled": len(modeled),
        "total": len(wards),
        "high": len(high),
    }
    for layer in ("roads", "buildings"):
        src = gpd.read_file(reference / (layer + ".geojson")).to_crs(CRS)
        src.geometry = src.geometry.make_valid()
        frame = src.clip(covered, keep_geom_type=True)
        selected = frame.clip(mask, keep_geom_type=True)
        if layer == "roads":
            result.update(
                road_covered_km=float(frame.length.sum() / 1000),
                road_km=float(selected.length.sum() / 1000),
            )
        else:
            frame = frame[frame.area > 0]
            selected = frame[frame.id.isin(selected.loc[selected.area > 0, "id"])]
            result.update(buildings_covered=len(frame), buildings=len(selected))
        for prefix, gdf in [("", frame), ("exposed_", selected)]:
            gdf.to_crs(4326).to_file(
                stage / (prefix + layer + ".geojson"), driver="GeoJSON"
            )
    return result
