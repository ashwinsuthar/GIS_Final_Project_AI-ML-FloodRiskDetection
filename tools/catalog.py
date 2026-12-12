"""Select the exact pre-period acquisitions for the Bengaluru ward study."""

import json
from datetime import date, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
BBOX = "77.44,12.82,77.80,13.16"


def search(collection, day=None):
    query = {"collections": collection, "bbox": BBOX, "limit": 100}
    if day:
        start = date.fromisoformat(day)
        query["datetime"] = f"{start}/{start + timedelta(days=1)}"
    with urlopen(STAC + "/search?" + urlencode(query), timeout=60) as response:
        return json.load(response)["features"]


def scene(collection, day):
    options = [
        item for item in search(collection, day) if day.replace("-", "") in item["id"]
    ]
    if collection == "sentinel-2-l2a":
        options = [item for item in options if "_T43PGQ_" in item["id"]]
    else:
        options = [
            item for item in options if item["properties"]["sat:relative_orbit"] == 165
        ]
    if len(options) != 1:
        raise ValueError(
            f"Expected one scene, found {[item['id'] for item in options]} for {day}"
        )
    return options[0]
