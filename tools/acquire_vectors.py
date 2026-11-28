"""Fetch an event-vintage OSM subset and retain its attribution and timestamp."""

import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BBOX = "12.910,77.635,12.956,77.697"
DATE = "2022-09-05T00:00:00Z"


def main():
    dest = ROOT / "data/reference"
    dest.mkdir(parents=True, exist_ok=True)
    ward_url = "https://raw.githubusercontent.com/datameet/Municipal_Spatial_Data/master/Bangalore/BBMP.geojson"
    with urlopen(ward_url, timeout=60) as response:
        wards = response.read()
    ward_features = json.loads(wards)["features"]
    if (
        len(ward_features) != 243
        or "KGISWardName" not in ward_features[0]["properties"]
    ):
        raise ValueError(
            "Upstream ward vintage changed. Use the bundled 243-ward reference."
        )
    (dest / "wards.geojson").write_bytes(wards)
    for tag, layer in [
        ("highway", "roads"),
        ("building", "buildings"),
        ("waterway", "waterways"),
    ]:
        query = f'[out:json][timeout:90][date:"{DATE}"];way["{tag}"]({BBOX});out geom;'
        url = "https://overpass-api.de/api/interpreter?" + urlencode({"data": query})
        with urlopen(
            Request(url, headers={"User-Agent": "IIITB-Flood-Atlas/1.0"}), timeout=120
        ) as r:
            source = json.load(r)
        if source.get("remark"):
            raise ValueError(source["remark"])
        features = []
        for way in source["elements"]:
            coords = [[p["lon"], p["lat"]] for p in way["geometry"]]
            if layer == "buildings" and (len(coords) < 4 or coords[0] != coords[-1]):
                continue
            tags = way["tags"]
            geometry = (
                {"type": "Polygon", "coordinates": [coords]}
                if layer == "buildings"
                else {"type": "LineString", "coordinates": coords}
            )
            features.append(
                {
                    "type": "Feature",
                    "geometry": geometry,
                    "properties": {
                        "id": str(way["id"]),
                        "name": tags.get("name", ""),
                        "kind": tags[tag],
                    },
                }
            )
        if not features:
            raise ValueError(f"Empty OSM layer: {layer}")
        (dest / f"{layer}.geojson").write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "source": "© OpenStreetMap contributors, ODbL 1.0",
                    "snapshot": DATE,
                    "features": features,
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        print(layer, len(features), flush=True)


if __name__ == "__main__":
    main()
