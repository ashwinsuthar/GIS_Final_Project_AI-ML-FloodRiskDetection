import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Future } from "./Future";
import { Explorer } from "./Map";
import { file, fmt, names, type Report } from "./types";
import "./style.css";

function Stats({ r }: { r: Report }) {
  const e = r.exposure;
  const entries = [
    [
      "Waterlogging filings",
      fmt(r.observations.matched_reports, 0),
      "",
      "1 Sep – 6 Dec 2026 · matched records",
      "≋",
    ],
    [
      "Wards screened",
      fmt(e.modeled, 0),
      "/ " + e.total,
      fmt(e.high, 0) + " wards in the top fifth",
      "◩",
    ],
    [
      "Major roads",
      fmt(e.road_km),
      "km",
      "In top-fifth wards · " + fmt(e.road_covered_km, 0) + " km screened",
      "⌁",
    ],
    [
      "Civic & institutional buildings",
      fmt(e.buildings, 0),
      "",
      "In top-fifth wards · " + fmt(e.buildings_covered, 0) + " screened",
      "▦",
    ],
  ];
  return (
    <div className="stats">
      {entries.map(([title, value, unit, detail, icon]) => (
        <section className="stat" key={title}>
          <div className="stathead">
            {title}
            <span aria-hidden="true">{icon}</span>
          </div>
          <strong>
            {value} <small>{unit}</small>
          </strong>
          <p>{detail}</p>
        </section>
      ))}
    </div>
  );
}
function Evaluation({ r }: { r: Report }) {
  const [scheme, change] = useState<"spatial" | "random">("spatial");
  const m = r.calibrated;
  const hold = r.external_event;
  const baseline = hold.baseline.brier;
  const sorted = [...r.comparisons].sort((a, b) => b[scheme].ap - a[scheme].ap);
  return (
    <>
      <section className="panel forward">
        <span className="eyebrow">November 2026 · held out by date</span>
        <h2>
          {r.algorithm} · {hold.positives} of {hold.samples} wards had filings
        </h2>
        <p>
          Trained on September and October. November ROC AUC{" "}
          <b>{fmt(hold.metrics.auc, 3)}</b> · average precision{" "}
          <b>{fmt(hold.metrics.ap, 3)}</b> · Brier{" "}
          <b>{fmt(hold.metrics.brier, 3)}</b> versus {fmt(baseline, 3)} for a
          constant training prevalence. Lower Brier is better.
        </p>
        <p>
          Ranking by ward area alone gave AUC {fmt(hold.area_auc, 3)} and
          average precision {fmt(hold.area_ap, 3)}. Of the {hold.positives}{" "}
          wards with reports, the model’s top {hold.priority_n} included{" "}
          {hold.hits.score}. Choosing the {hold.priority_n} largest wards
          included {hold.hits.area_km2}. Larger wards have more opportunities
          for a report.
        </p>
        <p>
          At 0.5 the model flagged {hold.metrics.confusion[1][1]} wards
          correctly, missed {hold.metrics.confusion[1][0]} and flagged{" "}
          {hold.metrics.confusion[0][1]} without reports. Precision{" "}
          {fmt(hold.metrics.precision, 3)} · recall{" "}
          {fmt(hold.metrics.recall, 3)} · F1 {fmt(hold.metrics.f1, 3)}.
        </p>
        <p>
          {hold.metrics.brier >= baseline
            ? "The November scores did not improve on the constant baseline by Brier score. "
            : ""}
          December uses the same algorithm refitted on {r.refit} ward-months
          through November. These are retrospective comparisons with one later
          month.
        </p>
      </section>
      <div className="panel">
        <div className="cardhead flush">
          <div>
            <span className="eyebrow">Sensor ablation</span>
            <h2>Model comparison</h2>
          </div>
          <select
            className="auto"
            value={scheme}
            aria-label="Validation design"
            onChange={(e) => change(e.target.value as typeof scheme)}
          >
            <option value="spatial">Spatial folds</option>
            <option value="random">Random folds</option>
          </select>
        </div>
        <p>
          All 16 configurations use {r.samples} September–October ward-months.
          Each spatial fold holds out one of five city corporations. Random
          folds may include the same ward in both sets. The December model uses
          the highest spatial average precision among the four full fusion
          models. Fusion adds terrain, waterways, previous-month rainfall and
          ward area. Scores below are uncalibrated. Classification metrics use
          0.5.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Model",
                  "Inputs",
                  "ROC AUC",
                  "Avg. precision",
                  "F1",
                  "Precision",
                  "Recall",
                  "IoU",
                  "Brier",
                ].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sorted.map((row) => (
                <tr key={row.algorithm + row.sensor}>
                  <td>{row.algorithm}</td>
                  <td>{row.sensor}</td>
                  {(
                    [
                      "auc",
                      "ap",
                      "f1",
                      "precision",
                      "recall",
                      "iou",
                      "brier",
                    ] as const
                  ).map((k) => (
                    <td key={k}>{fmt(row[scheme][k], 3)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="lowergrid">
        <section className="panel">
          <span className="eyebrow">{r.algorithm} · full fusion</span>
          <h2>Spatial calibration</h2>
          <p>
            Sigmoid calibration uses only training corporations in each fold.
            These folds also informed model selection. See November above for
            independent temporal evaluation.
          </p>
          <div className="row">
            Spatial ROC AUC<b>{fmt(m.auc, 3)}</b>
          </div>
          <div className="row">
            Brier score<b>{fmt(m.brier, 3)}</b>
          </div>
          <div className="row">
            True positives / false positives
            <b>
              {m.confusion[1][1]} / {m.confusion[0][1]}
            </b>
          </div>
          <h3>Reliability by score bin</h3>
          <table>
            <thead>
              <tr>
                <th>Mean score</th>
                <th>Positive share</th>
                <th>Samples</th>
              </tr>
            </thead>
            <tbody>
              {r.reliability.map((v) => (
                <tr key={v.predicted}>
                  <td>{fmt(v.predicted, 2)}</td>
                  <td>{fmt(v.observed, 2)}</td>
                  <td>{v.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <span className="eyebrow">{r.explanation}</span>
          <h2>Feature contributions</h2>
          <p>Mean absolute contribution on held-out spatial folds.</p>
          {r.shap.slice(0, 8).map((s) => (
            <div className="barrow" key={s.feature}>
              <div>
                {names[s.feature]} <b>{fmt(s.importance, 3)}</b>
              </div>
              <div className="track">
                <span
                  style={{
                    width:
                      (100 * s.importance) / (r.shap[0].importance || 1) + "%",
                  }}
                />
              </div>
            </div>
          ))}
        </section>
      </div>
    </>
  );
}
function Sources({ r }: { r: Report }) {
  const p = r.provenance;
  return (
    <div className="lowergrid">
      <section className="panel">
        <span className="eyebrow">Study provenance</span>
        <h2>Observations and inventory</h2>
        <p>{p.title}</p>
        <p>
          From {r.observations.raw_reports} records, {r.observations.unmatched}{" "}
          lacked an exact ward and zone match and{" "}
          {r.observations.excluded_status_matched} matched records had excluded
          statuses. Filings may describe the same incident. Filing dates can
          differ from flood dates.
        </p>
        <p>
          One label per active ward-month. A positive requires a qualifying
          waterlogging filing. Zero means none recorded. No AI labels or
          inferred dry locations. {r.skipped} ward-months excluded for missing
          predictors.
        </p>
        <p>
          Radar and optical features use prior observations on a 30 m grid,
          aggregated by ward. April optical imagery supplies September and
          October. December uses 14 Nov radar, 23 Nov optical and preliminary
          November rain. Monthly products have publication delays.
        </p>
        <h3>Source catalogue</h3>
        {p.sources.map((s) => (
          <a
            className="download"
            key={s.url}
            href={s.url}
            target="_blank"
            rel="noreferrer"
          >
            {s.name}
            <span>↗</span>
          </a>
        ))}
      </section>
      <section className="panel">
        <span className="eyebrow">GIS exports</span>
        <h2>Download study outputs</h2>
        <p>
          Each raster cell carries its ward’s score and between-fold standard
          deviation. Infrastructure counts cover selected OSM features within
          top-fifth wards. They measure co-location only. News reports provide
          context and never enter model fitting.
        </p>
        {[
          ["reports.csv", "Complaint IDs, dates and exclusions", "CSV"],
          ["ward_months.csv", "Portal activity and labels", "CSV"],
          ["training.csv", "Observed predictors and labels", "CSV"],
          ["november.csv", "November holdout predictions", "CSV"],
          ["december.csv", "December ward scores", "CSV"],
          ["sources.json", "Scenes, queries and checksums", "JSON"],
          ["susceptibility.tif", "Ward scores and disagreement", "GeoTIFF"],
          ["exposed_roads.geojson", "Priority ward road segments", "GeoJSON"],
          ["exposed_buildings.geojson", "Intersecting buildings", "GeoJSON"],
          ["wards.geojson", "Ward scores and reports", "GeoJSON"],
          ["inventory.geojson", "Monthly filing counts", "GeoJSON"],
          ["report.json", "Metrics and provenance", "JSON"],
        ].map(([f, l, t]) => (
          <a className="download" href={file(r, f)} download={f} key={f}>
            {l}
            <span>{t} ↓</span>
          </a>
        ))}
      </section>
    </div>
  );
}
function App() {
  const [r, data] = useState<Report | null>(null),
    [page, show] = useState("Map explorer"),
    [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/current")
      .then(async (res) => {
        if (!res.ok)
          throw Error((await res.json()).detail || "Study unavailable");
        return res.json();
      })
      .then(data)
      .catch((e) => setError(String(e)));
  }, []);
  return (
    <>
      <header>
        <div className="brand">
          <span className="mark" aria-hidden="true">
            ≋
          </span>
          Flood Atlas
        </div>
        <div className="divider" />
        <span className="brandplace">Bengaluru</span>
        <nav aria-label="Study navigation">
          {["Map explorer", "Future Prediction", "Model evaluation", "Sources & exports"].map(
            (k) => (
              <button
                key={k}
                aria-current={page === k ? "page" : undefined}
                onClick={() => show(k)}
              >
                {k}
              </button>
            ),
          )}
        </nav>
      </header>
      <main>
        {!r ? (
          <section className="panel" role="status">
            <h2>{error ? "Study unavailable" : "Opening study…"}</h2>
            {error && (
              <>
                <p>{error}</p>
                <button onClick={() => location.reload()}>Retry</button>
              </>
            )}
          </section>
        ) : page === "Future Prediction" ? (
          <Future r={r} />
        ) : (
          <>
            <div className="heading">
              <div>
                <span className="eyebrow region">
                  <i />
                  Bengaluru, Karnataka
                </span>
                <h1>
                  {page === "Map explorer"
                    ? "Urban flood & waterlogging reports"
                    : page === "Model evaluation"
                      ? "Model evaluation"
                      : "Sources & exports"}
                </h1>
                <p>
                  {r.provenance.region} <span> / </span> Ward-level screening ·
                  December 2026
                </p>
              </div>
              <div className="event">
                <span>Archive through</span>
                <strong>
                  {new Date(
                    r.provenance.event + "T00:00:00Z",
                  ).toLocaleDateString("en-GB", {
                    day: "2-digit",
                    month: "short",
                    year: "numeric",
                    timeZone: "UTC",
                  })}
                </strong>
              </div>
            </div>
            <div className="studyNote">
              <span className="badge">{r.provenance.label_type}</span>
              {r.provenance.description}
            </div>
            {page === "Map explorer" ? (
              <>
                <Stats r={r} />
                <Explorer r={r} />
              </>
            ) : page === "Model evaluation" ? (
              <Evaluation r={r} />
            ) : (
              <Sources r={r} />
            )}
          </>
        )}
      </main>
      <footer>
        <div className="footer-brand">
          <span>Flood Atlas</span>
          <span>IIIT Bangalore · Geographic Information Systems</span>
        </div>
        <p className="footer-team">
          <strong>Team Members -</strong>{" "}
          <span>Ashwin Suthar (MT2025024),</span>{" "}
          <span>Rinku Pareta (MT2025102),</span>{" "}
          <span>Ruturaj Wairkar (MT2025108),</span>{" "}
          <span>Lanka Lakshmisivani Reddy (MT2025067)</span>
        </p>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
