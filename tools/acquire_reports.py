"""Extract actual ward and month observations from the pinned Sahaaya archive."""

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/bengaluru"
REVISION = "d5f684c452af479ffdf577f6574873857041e0cc"
URL = f"https://raw.githubusercontent.com/Vonter/bbmp-citizen-grievances/{REVISION}/data/citizen-grievances.csv.gz"
DIGEST = "cd7c20690a52e7a64243c61dbe8125cbb384aa886be59ebe2d7c9c21a148c37d"
COLUMNS = [
    "Complaint ID",
    "Category",
    "Sub Category",
    "Grievance Date",
    "Ward Name",
    "Zone Name",
    "Grievance Status",
]
MONTHS = ["2026-09", "2026-10", "2026-11"]
CATEGORIES = [
    ("Road Maintenance(Engg)", "water stagnation"),
    ("Projects Central", "Stagnation of water on road/ Water logging"),
]


def key(values):
    return values.str.casefold().str.replace(r"[^a-z0-9]", "", regex=True)


def extract(archive, dest):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Source archive failed SHA-256 verification")
    wards = gpd.read_file(BASE / "reference/wards.geojson")
    lookup = wards[["zone", "name"]].copy()
    lookup["zone_key"] = key(lookup.zone)
    lookup["name_key"] = key(lookup.name)
    batches = []
    for chunk in pd.read_csv(
        archive,
        compression="gzip",
        chunksize=100000,
        usecols=COLUMNS,
        dtype=str,
        keep_default_na=False,
    ):
        dates = chunk["Grievance Date"]
        batches.append(chunk[(dates >= "2026-09-01") & (dates < "2026-12-07")])
    data = pd.concat(batches, ignore_index=True)
    if data["Complaint ID"].duplicated().any() or data["Complaint ID"].eq("").any():
        raise ValueError("Ambiguous complaint identifiers")
    data["month"] = pd.to_datetime(data["Grievance Date"], errors="raise").dt.strftime(
        "%Y-%m"
    )
    data["zone_key"] = key(data["Zone Name"])
    data["name_key"] = key(data["Ward Name"])
    joined = data.merge(
        lookup, on=["zone_key", "name_key"], how="left", validate="many_to_one"
    )
    rain = joined[
        pd.MultiIndex.from_frame(joined[["Category", "Sub Category"]]).isin(CATEGORIES)
    ].copy()
    rain["included"] = rain.name.notna() & ~rain["Grievance Status"].isin(
        ["Rejected", "Non Relevant"]
    )
    chosen = rain[rain.included]
    # Only ward-months with observed portal activity enter either class.
    activity = (
        joined[joined.month.isin(MONTHS)]
        .groupby(["name", "month"])
        .size()
        .rename("activity")
    )
    counts = chosen.groupby(["name", "month"]).size().rename("reports")
    frame = activity.to_frame().join(counts).fillna(0).astype(int).reset_index()
    frame["label"] = (frame.reports > 0).astype(int)
    if (
        not set(frame.month) == set(MONTHS)
        or frame.groupby("month").label.nunique().min() != 2
    ):
        raise ValueError("Need activity and both report classes each month")
    dest.mkdir(parents=True, exist_ok=True)
    frame.to_csv(dest / "ward_months.csv", index=False, lineterminator="\n")
    rain[COLUMNS + ["name", "included"]].to_csv(
        dest / "reports.csv", index=False, lineterminator="\n"
    )
    manifest = {
        "url": URL,
        "sha256": DIGEST,
        "revision": REVISION,
        "files": {
            name: hashlib.sha256((dest / name).read_bytes()).hexdigest()
            for name in ["reports.csv", "ward_months.csv"]
        },
        "first": "2026-09-01",
        "latest": data["Grievance Date"].max(),
        "categories": CATEGORIES,
        "months": MONTHS,
        "raw_reports": len(rain),
        "matched_reports": len(chosen),
        "unmatched": int(rain.name.isna().sum()),
        "excluded_status_matched": int((~rain.included & rain.name.notna()).sum()),
        "attribution": "Sahaaya 2.0 / BBMP, Bengaluru Smart City Limited & Mahiti Kanaja via Vonter, ODbL 1.0",
    }
    print(
        manifest,
        frame.groupby("month").agg(
            {"activity": "sum", "reports": "sum", "label": ["size", "sum"]}
        ),
        flush=True,
    )
    print(rain[rain.name.isna()].groupby(["Ward Name", "Zone Name"]).size().head(18))
    (dest / "sources.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    archive = ROOT / ".cache/observations/grievances.csv.gz"
    archive.parent.mkdir(exist_ok=True, parents=True)
    if not archive.exists():
        with urlopen(URL, timeout=180) as response:
            raw = response.read()
        if hashlib.sha256(raw).hexdigest() != DIGEST:
            raise ValueError("Unexpected municipal archive bytes")
        archive.write_bytes(raw)
    import argparse
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Re-extract to temporary files and compare with the shipped inventory",
    )
    if parser.parse_args().verify:
        with TemporaryDirectory(dir=archive.parent) as temp:
            extract(archive, Path(temp))
            for name in ["reports.csv", "ward_months.csv", "sources.json"]:
                if (Path(temp) / name).read_bytes().replace(b"\r\n", b"\n") != (
                    BASE / "observations" / name
                ).read_bytes().replace(b"\r\n", b"\n"):
                    raise ValueError("Re-extraction differed for " + name)
            print(
                "Verified records, ward-month table and provenance against the pinned archive."
            )
    else:
        extract(archive, BASE / "observations")
