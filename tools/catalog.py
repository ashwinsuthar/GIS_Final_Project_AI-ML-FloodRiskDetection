"""List candidate Planetary Computer scenes without signing or downloading assets."""

import json
from urllib.parse import urlencode
from urllib.request import urlopen

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
BBOX = "77.641,12.916,77.691,12.950"


def search(collection, dates=None):
    params = {"collections": collection, "bbox": BBOX, "limit": 100}
    if dates:
        params["datetime"] = dates
    with urlopen(STAC + "/search?" + urlencode(params), timeout=45) as response:
        return json.load(response)["features"]


if __name__ == "__main__":
    for name, dates in [
        ("sentinel-1-rtc", "2022-08-01/2022-09-18"),
        ("sentinel-2-l2a", "2022-05-01/2022-09-01"),
        ("cop-dem-glo-30", None),
    ]:
        items = search(name, dates)
        print(name, len(items))
        if name == "sentinel-2-l2a":
            items.sort(key=lambda i: i["properties"]["eo:cloud_cover"])
        for item in items[:15]:
            print(
                item["id"],
                item["properties"].get("sat:relative_orbit"),
                item["properties"].get("eo:cloud_cover"),
                list(item["assets"])[:14],
            )
