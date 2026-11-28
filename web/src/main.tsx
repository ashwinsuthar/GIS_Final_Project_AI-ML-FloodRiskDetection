import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Explorer } from "./Map";
import { file, fmt, names, type Report } from "./types";
import "./style.css";

function Stats({ r }: { r: Report }) {
  const e = r.exposure;
  const entries = [
    [
      "Modeled land",
      fmt(e.area_km2),
      "km²",
      fmt(e.coverage_pct) + "% of study grid",
      "▧",
    ],
    [
      "High susceptibility",
      fmt(e.high_km2, 2),
      "km²",
      "Calibrated score ≥ " + r.thresholds[1],
      "◩",
    ],
    [
      "Exposed roads",
      fmt(e.road_km, 2),
      "km",
      fmt(e.road_pct) + "% of covered road length",
      "⌁",
    ],
    [
      "Exposed buildings",
      fmt(e.buildings, 0),
      "",
      fmt(e.building_pct) + "% of covered footprints",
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
  return (
    <>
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
          All eight configurations use the same {r.samples} inventory points and
          four paired folds. Fusion includes SAR, optical, terrain, drainage and
          rainfall predictors.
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
              {r.comparisons.map((row) => (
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
          <span className="eyebrow">Deployed fused XGBoost</span>
          <h2>Spatial calibration</h2>
          <p>
            Sigmoid calibration uses training blocks within each outer fold. The{" "}
            {r.block_m} m blocks keep pixels from the same block together.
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
          <span className="eyebrow">TreeSHAP</span>
          <h2>Feature contributions</h2>
          <p>
            Mean absolute contribution to raw log-odds on held-out spatial
            folds.
          </p>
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
        <p>{p.description}</p>
        <p>
          {r.positives} positive candidates and {r.samples - r.positives}{" "}
          controls across {r.block_count} occupied spatial blocks. Each map cell
          represents {r.pixel_m} m.
        </p>
        <p>
          {p.ward_vintage}. Coverage and exposure refer to the mapped pilot
          extent.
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
          Open the probability raster and vector layers together in QGIS. The
          raster includes a second band for between-fold disagreement.
        </p>
        {[
          ["susceptibility.tif", "Susceptibility and disagreement", "GeoTIFF"],
          ["exposed_roads.geojson", "High-zone road segments", "GeoJSON"],
          ["exposed_buildings.geojson", "Intersecting buildings", "GeoJSON"],
          ["wards.geojson", "Ward exposure summary", "GeoJSON"],
          ["inventory.geojson", "Training inventory", "GeoJSON"],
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
          {["Map explorer", "Model evaluation", "Sources & exports"].map(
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
                    ? "Urban flood susceptibility"
                    : page === "Model evaluation"
                      ? "Model evaluation"
                      : "Sources & exports"}
                </h1>
                <p>
                  {r.provenance.region} <span> / </span> {r.pixel_m} m study
                  grid
                </p>
              </div>
              <div className="event">
                <span>Observation date</span>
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
