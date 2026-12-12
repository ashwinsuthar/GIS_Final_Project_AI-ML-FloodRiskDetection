"""Forward-only regression checks against the pinned observations and weather forecasts."""

import unittest
from datetime import date
from unittest.mock import patch

import httpx
import numpy as np
import pandas as pd

from flood import outlook
from flood.api import app, current, run_dir
from flood.forecast import (
    FEATURES,
    HISTORY_END,
    fit,
    inputs,
    profile,
    validate,
    windows,
)
from flood.weather import BASE, DAY


class ForecastTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_id = current()["run"]
        cls.folder = run_dir(cls.run_id)
        cls.saved = outlook.fitted(cls.folder)
        cls.snapshot = outlook.read("outlook.json")
        cls.asof = date.fromisoformat(cls.snapshot["first"]) - DAY
        cls.base, cls.records, cls.rain, _ = inputs(cls.folder)
        cls.training = windows(cls.base, cls.records, cls.rain)

    def test_all_targets_reconcile_to_real_filings(self):
        self.assertEqual(len(self.training), 22 * 364)
        last = None
        for start, batch in self.training.groupby("start", sort=True):
            end = batch.end.iloc[0]
            if last:
                self.assertGreater(start, last)
            last = end
            cutoff = batch.cutoff.iloc[0]
            self.assertEqual(
                (date.fromisoformat(start) - date.fromisoformat(cutoff)).days, 8
            )
            before = self.records[self.records.date <= cutoff]
            counts = before.groupby("name").size().reindex(batch.name, fill_value=0)
            np.testing.assert_array_equal(counts, batch.reports)
            observed = self.records[self.records.date.between(start, end)]
            self.assertEqual(
                set(observed.name), set(batch.loc[batch.label == 1, "name"])
            )
        self.assertEqual(last, str(HISTORY_END))
        self.assertLess(last, self.snapshot["first"])

    def test_walk_forward_reproduction(self):
        evaluation, all_rows = validate(self.training)
        stored = pd.read_csv(BASE / "backtest.csv")
        self.assertEqual(evaluation["positives"], 69)
        self.assertEqual(evaluation["windows"], 11)
        self.assertTrue((stored.train_end <= stored.cutoff).all())
        self.assertTrue((stored.cutoff < stored.start).all())
        pd.testing.assert_frame_equal(
            all_rows, stored, check_dtype=False, check_exact=False, rtol=1e-5, atol=1e-7
        )
        self.assertAlmostEqual(
            evaluation["metrics"]["auc"],
            self.saved["evaluation"]["metrics"]["auc"],
            places=5,
        )

    def test_inference_matches_refit_and_grid(self):
        result = outlook.predict(self.saved, self.snapshot, self.asof)
        self.assertEqual(result["status"], "upcoming")
        self.assertEqual(result["end"], str(self.asof + 3 * DAY))
        names = [w["name"] for w in result["rows"]]
        self.assertEqual(names, list(self.base.index))
        self.assertEqual(sum(w["reports"] for w in result["rows"]), 545)
        self.assertEqual(sum(w["reports"] > 0 for w in result["rows"]), 183)
        frame = profile(self.base, self.records, HISTORY_END)
        frame[FEATURES[-1]] = np.log1p([sum(row["rain_mm"]) for row in result["rows"]])
        expected = fit(self.training).predict_proba(frame[FEATURES])[:, 1]
        np.testing.assert_allclose(
            [row["score"] for row in result["rows"]], expected, rtol=1e-5, atol=1e-7
        )
        for row in result["rows"]:
            self.assertEqual(
                row["rain_mm"], self.snapshot["cells"][row["cell"]]["mm"][0]
            )
            self.assertTrue(row["last"] is None or row["last"] <= result["history_end"])

    def test_stale_or_missing_weather(self):
        with self.assertRaises(ValueError):
            outlook.predict(
                self.saved,
                {**self.snapshot, "cells": self.snapshot["cells"][:-1]},
                self.asof,
            )
        for offset, expected in [(1, "in_progress"), (4, "expired")]:
            old = outlook.predict(self.saved, self.snapshot, self.asof + offset * DAY)
            self.assertEqual(old["status"], expected)
            self.assertEqual(old["start"], self.snapshot["first"])

    async def test_http_offline_refresh_and_unchanged_existing_routes(self):
        path = "/api/runs/" + self.run_id
        with (
            patch.object(outlook, "download", side_effect=TimeoutError),
            patch.object(outlook, "_last_request", None),
            patch.object(outlook, "_failure", ""),
            patch.object(outlook, "_snapshot", self.snapshot),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://atlas"
            ) as client:
                data = await client.get(path + "/forecast?refresh=true")
                self.assertEqual(data.status_code, 200)
                self.assertIn("unavailable", data.json()["notice"])
                self.assertEqual(data.json()["start"], self.snapshot["first"])
                self.assertEqual(
                    (await client.get(path + "/forecast/backtest.csv")).content,
                    (BASE / "backtest.csv").read_bytes(),
                )
                self.assertEqual((await client.get("/api/current")).json(), current())
                self.assertEqual(
                    (await client.get(path + "/files/reports.csv")).status_code, 200
                )
                self.assertEqual(
                    (await client.get("/api/runs/unknown/forecast")).status_code, 404
                )
                self.assertEqual(
                    (await client.get(path + "/forecast?refresh=maybe")).status_code,
                    422,
                )
