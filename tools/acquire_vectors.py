"""Download fixed, event-appropriate Bengaluru data without publishing personal fields."""

import hashlib
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import geopandas as gpd
from shapely.geometry import LineString, Polygon

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "bengaluru"
WARD_URL = "https://raw.githubusercontent.com/urbanmorph/notf/4962a36a8ea106bacc1187c7a551a6bbf126ac89/website/public/assets/data/boundaries/bengaluru-wards.geojson"
OVERPASS = "https://overpass-api.de/api/interpreter"
EXTENT = "12.82,77.44,13.16,77.80"
FILTERS = {
    "waterways": ("2026-08-31", '["waterway"~"^(drain|canal|stream|river|ditch)$"]'),
    "roads": (
        "2026-12-01",
        '["highway"~"^(motorway|trunk|primary|secondary)(_link)?$"]',
    ),
    "buildings": (
        "2026-12-01",
        '["building"~"^(school|hospital|university|college|kindergarten|public|civic|government)$"]',
    ),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    dest = BASE / "reference"
    dest.mkdir(exist_ok=True, parents=True)
    with urlopen(WARD_URL, timeout=90) as response:
        raw = response.read()
    wards = gpd.read_file(raw)
    if len(wards) != 369 or wards.ward_name.nunique() != 369:
        raise ValueError("Unexpected final GBA ward geography")
    wards = wards[
        ["ward_name", "Corporation", "ward_id", "zone_name", "geometry"]
    ].rename(
        columns={"ward_name": "name", "Corporation": "corporation", "zone_name": "zone"}
    )
    wards.geometry = wards.geometry.make_valid()
    wards.to_crs(4326).to_file(dest / "wards.geojson", driver="GeoJSON")
    metadata = {"wards": {"url": WARD_URL, "sha256": sha(raw), "count": len(wards)}}
    for layer, (date, selector) in FILTERS.items():
        query = f'[out:json][timeout:160][date:"{date}T00:00:00Z"];way{selector}({EXTENT});out geom;'
        cache = ROOT / ".cache/observations" / (sha(query.encode()) + ".json")
        cache.parent.mkdir(parents=True, exist_ok=True)
        if cache.exists():
            raw = cache.read_bytes()
        else:
            req = Request(
                OVERPASS + "?" + urlencode({"data": query}),
                headers={"User-Agent": "Bengaluru-GIS-study/2"},
            )
            for attempt in range(4):
                try:
                    with urlopen(req, timeout=200) as response:
                        raw = response.read()
                    break
                except HTTPError as exc:
                    if exc.code not in (429, 502, 503, 504) or attempt == 3:
                        raise
                    time.sleep(15 * (attempt + 1))
        data = json.loads(raw)
        if data.get("remark") or not data.get("elements"):
            raise ValueError(data.get("remark", "No OSM ways"))
        cache.write_bytes(raw)
        features = []
        for way in data["elements"]:
            coords = [(p["lon"], p["lat"]) for p in way["geometry"]]
            tags = way["tags"]
            if layer == "buildings":
                if len(coords) < 4 or coords[0] != coords[-1]:
                    continue
                geometry = Polygon(coords)
            else:
                if tags.get("area") == "yes" or len(coords) < 2:
                    continue
                geometry = LineString(coords)
            features.append(
                {
                    "id": str(way["id"]),
                    "name": tags.get("name", ""),
                    "kind": tags[
                        {
                            "roads": "highway",
                            "waterways": "waterway",
                            "buildings": "building",
                        }[layer]
                    ],
                    "geometry": geometry,
                }
            )
        frame = gpd.GeoDataFrame(features, crs=4326)
        frame.geometry = frame.geometry.make_valid()
        frame = frame.clip(wards.geometry.union_all(), keep_geom_type=True).sort_values(
            "id"
        )
        frame.to_file(dest / (layer + ".geojson"), driver="GeoJSON")
        metadata[layer] = {
            "query": query,
            "endpoint": OVERPASS,
            "date": date,
            "ways": len(frame),
            "response_sha256": sha(raw),
        }
        print(layer, len(frame), flush=True)
    for key, record in metadata.items():
        record["file_sha256"] = sha((dest / (key + ".geojson")).read_bytes())
    (dest / "sources.json").write_text(json.dumps(metadata, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
