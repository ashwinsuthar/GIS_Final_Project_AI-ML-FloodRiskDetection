"""Regression checks for the shipped run, spatial measurements, and the normal HTTP API."""

import asyncio
import unittest

import geopandas as gpd
import httpx
import numpy as np
import rasterio as rio
from pyproj import Transformer

from flood.api import app, current, run_dir
from flood.exposure import HIGH
from flood.features import BANDS, accumulation
from flood.model import splits


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = current()
        cls.folder = run_dir(cls.report["run"])

    def test_block_splits(self):
        y = np.tile([0, 1], 40)
        group = np.repeat(np.arange(20), 4)
        folds = splits(y, group, 4)
        np.testing.assert_array_equal(
            np.sort(np.concatenate([b for _, b in folds])), np.arange(len(y))
        )
        for a, b in folds:
            self.assertFalse(set(group[a]) & set(group[b]))

    def test_flow_routes_to_outlet(self):
        dem = np.array([[5, 4, 3], [4, 3, 2], [3, 2, 1]], dtype=float)
        self.assertEqual(accumulation(dem, 30)[2, 2], 9)

    def test_model_and_exposure(self):
        r = self.report
        self.assertEqual(len(r["comparisons"]), 8)
        self.assertEqual(sum(f["test_n"] for f in r["folds"]), r["samples"])
        blocks = [g for f in r["folds"] for g in f["test_blocks"]]
        self.assertEqual(len(set(blocks)), len(blocks))
        with rio.open(self.folder / "susceptibility.tif") as src:
            band = src.read(1, masked=True)
            self.assertTrue(np.all((0 <= band.compressed()) & (band.compressed() <= 1)))
            area = src.res[0] * src.res[1] / 1e6
            self.assertAlmostEqual(
                float((band >= HIGH).sum()) * area, r["exposure"]["high_km2"]
            )
            self.assertAlmostEqual(
                float(band.count()) * area, r["exposure"]["area_km2"]
            )
        roads = gpd.read_file(self.folder / "exposed_roads.geojson").to_crs(32643)
        self.assertAlmostEqual(
            roads.length.sum() / 1000, r["exposure"]["road_km"], places=5
        )
        buildings = gpd.read_file(self.folder / "exposed_buildings.geojson")
        self.assertEqual(buildings.id.nunique(), r["exposure"]["buildings"])

    def test_http_and_explanations(self):
        with rio.open(self.folder / "susceptibility.tif") as src:
            a = src.read(1, masked=True)
            i, j = np.argwhere(~np.ma.getmaskarray(a))[0]
            lon, lat = Transformer.from_crs(src.crs, 4326, always_xy=True).transform(
                *src.xy(i, j)
            )
            expected = float(a[i, j])

        async def check():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://atlas"
            ) as client:
                path = "/api/runs/" + self.report["run"]
                self.assertEqual((await client.get("/")).status_code, 200)
                self.assertEqual(
                    (await client.get("/api/current")).json()["run"], self.report["run"]
                )
                for name in (
                    "risk.png",
                    "terrain.png",
                    "spread.png",
                    "report.json",
                    "wards.geojson",
                    "susceptibility.tif",
                ):
                    self.assertEqual(
                        (await client.get(path + "/files/" + name)).status_code, 200
                    )
                point = (
                    await client.get(path + "/pixel", params={"lon": lon, "lat": lat})
                ).json()
                self.assertAlmostEqual(point["score"], expected)
                self.assertEqual(len(point["drivers"]), len(BANDS))
                import joblib

                model = joblib.load(self.folder / "model.joblib")
                margin = point["base_margin"] + sum(v["shap"] for v in point["drivers"])
                self.assertAlmostEqual(
                    model["calibrator"].predict_proba([[margin]])[0, 1],
                    expected,
                    places=5,
                )
                outside = (
                    await client.get(path + "/pixel", params={"lon": 77, "lat": 12})
                ).json()
                self.assertFalse(outside["covered"])
                self.assertEqual(
                    (
                        await client.get(path + "/pixel", params={"lon": 77, "lat": 91})
                    ).status_code,
                    422,
                )

        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
