"""Regression checks for the shipped run, spatial measurements, and the normal HTTP API."""

import asyncio
import json
import unittest

import geopandas as gpd
import httpx
import numpy as np
import pandas as pd
import rasterio as rio
from pyproj import Transformer

from flood.api import app, current, run_dir
from flood.features import BANDS, DATES
from flood.model import metrics, splits
from flood.pipeline import ROOT, digest, inventory


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = current()
        cls.folder = run_dir(cls.report["run"])

    def test_filing_traceability(self):
        data = ROOT / "data/bengaluru"
        records, labels = inventory(data, self.report["observations"])
        ids = records.set_index("Complaint ID")
        self.assertEqual(len(records), 545)
        self.assertEqual(labels.reports.sum(), 541)
        self.assertEqual(labels.label.sum(), 288)
        self.assertEqual(len(labels), 1092)
        self.assertEqual(ids.loc["21258281", "name"], "Shivajinagar")
        self.assertEqual(ids.loc["21274604", "name"], "Hennur")
        self.assertEqual(ids.loc["21274993", "name"], "Indiranagar")
        self.assertEqual((records.date == "2026-09-15").sum(), 31)
        self.assertEqual(records.date.isin(["2026-10-05", "2026-10-06"]).sum(), 69)
        self.assertFalse(
            records["Grievance Status"].isin(["Non Relevant", "Rejected"]).any()
        )
        self.assertFalse(
            set(BANDS)
            & {"reports", "label", "activity", "name", "month", "corporation"}
        )
        self.assertEqual(set(labels.month), {"2026-09", "2026-10", "2026-11"})
        self.assertTrue(labels.activity.gt(0).all())
        self.assertEqual(
            digest(self.folder / "reports.csv"),
            digest(data / "observations/reports.csv"),
        )

    def test_sources_and_no_future_predictors(self):
        manifest = json.loads((self.folder / "sources.json").read_text(encoding="utf8"))
        self.assertEqual(len(manifest["source"]), 28)
        for name, record in manifest["source"].items():
            self.assertEqual(
                digest(ROOT / "data/bengaluru/source" / (name + ".tif")),
                record["sha256"],
            )
        for month, (radar, optical, rain) in DATES.items():
            self.assertLess(max(radar[:7], optical[:7], rain.replace("_", "-")), month)
            for band in ("_vv", "_vh"):
                self.assertEqual(
                    manifest["source"][radar + band]["source"]["date"], radar
                )
            self.assertIn("rain_" + rain, manifest["source"])
            self.assertEqual(
                manifest["source"][optical + "_SCL"]["source"]["date"], optical
            )

    def test_spatial_and_later_month_evaluation(self):
        r = self.report
        self.assertEqual(len(r["comparisons"]), 16)
        best = max(
            (m for m in r["comparisons"] if m["sensor"] == "Fusion"),
            key=lambda m: m["spatial"]["ap"],
        )
        self.assertEqual(r["algorithm"], best["algorithm"])
        self.assertEqual(sum(f["test_n"] for f in r["folds"]), 728)
        self.assertEqual(
            sorted(f["test_blocks"][0] for f in r["folds"]),
            ["Central", "East", "North", "South", "West"],
        )
        labeled = pd.read_csv(self.folder / "training.csv")
        train = labeled[labeled.month < "2026-11"]
        for a, b in splits(train.label.to_numpy(), train.corporation.to_numpy(str), 3):
            self.assertFalse(set(train.name.iloc[a]) & set(train.name.iloc[b]))
        hold = pd.read_csv(self.folder / "november.csv")
        self.assertEqual(set(hold.month), {"2026-11"})
        self.assertEqual(len(hold), 364)
        for k, v in metrics(hold.label.to_numpy(), hold.score.to_numpy()).items():
            np.testing.assert_allclose(v, r["external_event"]["metrics"][k])
        forecast = pd.read_csv(self.folder / "december.csv")
        self.assertEqual(set(forecast.month), {"2026-12"})
        self.assertNotIn("label", forecast)
        self.assertTrue(np.isfinite(forecast[BANDS].to_numpy()).all())

    def test_model_and_exposure(self):
        r = self.report
        wards = gpd.read_file(self.folder / "wards.geojson").to_crs(32643)
        self.assertEqual(len(wards), 369)
        self.assertEqual(wards.score.count(), 364)
        self.assertEqual(wards.priority.sum(), 73)
        self.assertEqual(wards.reports.sum(), 545)
        with rio.open(self.folder / "susceptibility.tif") as src:
            band = src.read(1, masked=True)
            self.assertTrue(np.all((0 <= band.compressed()) & (band.compressed() <= 1)))
            self.assertEqual(len(np.unique(band.compressed())), wards.score.nunique())
            self.assertTrue(band.mask[0, 0])
        self.assertAlmostEqual(
            wards[wards.priority].geometry.union_all().area / 1e6,
            r["exposure"]["high_km2"],
            places=4,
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
                    "filings.json",
                    "details.json",
                    "sources.json",
                    "training.csv",
                    "reports.csv",
                    "november.csv",
                    "december.csv",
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
                margin = point["base"] + sum(v["shap"] for v in point["drivers"])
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
