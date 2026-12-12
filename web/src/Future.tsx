import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import type { FeatureCollection } from "geojson";
import "leaflet/dist/leaflet.css";
import { file, fmt, type Filing, type Report } from "./types";
import "./future.css";

type WardOutlook = {
  name: string;
  corporation: string;
  score: number;
  rain_mm: number[];
  reports: number;
  recent: number;
  last: string | null;
  drivers: { label: string; effect: number }[];
};
type RankedWard = WardOutlook & { rank: number };
type Performance = { auc: number; ap: number; brier: number };
type Outlook = {
  issued: string;
  today: string;
  start: string;
  end: string;
  history_end: string;
  status: "upcoming" | "in_progress" | "expired";
  notice: string;
  algorithm: string;
  weather_source: string;
  weather_url: string;
  training_windows: number;
  training_samples: number;
  observations: number;
  rows: WardOutlook[];
  evaluation: {
    start: string;
    end: string;
    windows: number;
    samples: number;
    positives: number;
    metrics: Performance;
    baseline: Performance;
    captured: number;
    baseline_captured: number;
  };
};
type Bundle = {
  outlook: Outlook;
  geometry: FeatureCollection;
  filings: Record<string, Filing[]>;
};

function day(iso: string, includeYear = true) {
  return new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    year: includeYear ? "numeric" : undefined,
  });
}

function range(start: string, end: string) {
  return day(start, start.slice(0, 4) !== end.slice(0, 4)) + " – " + day(end);
}

function issueTime(iso: string) {
  return (
    new Date(iso).toLocaleString("en-GB", {
      timeZone: "Asia/Kolkata",
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }) + " IST"
  );
}

function rainDates(start: string) {
  const date = new Date(start + "T00:00:00Z");
  return [0, 1, 2].map((i) =>
    new Date(date.getTime() + i * 86400000).toISOString().slice(0, 10),
  );
}

function percent(p: number) {
  return p > 0 && p < 0.0001 ? "<0.01%" : fmt(p * 100, 2) + "%";
}

async function request<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw Error(
      typeof body?.detail === "string"
        ? body.detail
        : "The forecast data could not be loaded.",
    );
  }
  return response.json();
}

function exportData(data: Outlook, ranked: RankedWard[], type: "csv" | "json") {
  const rows = [
    [
      "start_ist",
      "end_ist",
      "issued",
      "history_through",
      "rank",
      "ward",
      "corporation",
      "filing_probability",
      "prior_filings",
      "prior_21d",
      "last_filing",
      ...rainDates(data.start).map((d) => "forecast_mm_" + d),
    ],
    ...ranked.map((w) => [
      data.start,
      data.end,
      data.issued,
      data.history_end,
      w.rank,
      w.name,
      w.corporation,
      w.score,
      w.reports,
      w.recent,
      w.last ?? "",
      ...w.rain_mm,
    ]),
  ];
  const csv = rows
    .map((row) =>
      row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(","),
    )
    .join("\r\n");
  const blob =
    type === "csv"
      ? new Blob([csv], { type: "text/csv;charset=utf-8" })
      : new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "bengaluru-filing-forecast-" + data.start + "." + type;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

const bands = [
  { label: "Top 20%", color: "#13534b" },
  { label: "Next 30%", color: "#60aaa0" },
  { label: "Lower 50%", color: "#c7ddd0" },
  { label: "Unscored", color: "#f9faf7" },
];

function WardMap({
  bounds,
  geometry,
  ranked,
  selected,
  choose,
}: {
  bounds: Report["bounds"];
  geometry: FeatureCollection;
  ranked: RankedWard[];
  selected: string;
  choose: (name: string) => void;
}) {
  const target = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const shapes = useRef(new Map<string, L.Polygon | L.FeatureGroup>());
  useEffect(() => {
    const m = L.map(target.current!, {
      preferCanvas: true,
      zoomSnap: 0.25,
      maxZoom: 16,
      minZoom: 8,
      maxBounds: L.latLngBounds(bounds).pad(0.25),
    });
    map.current = m;
    m.fitBounds(bounds);
    m.attributionControl.setPrefix(false);
    m.attributionControl.addAttribution("GBA wards · Sahaaya 2.0");
    L.control.scale({ imperial: false }).addTo(m);
    const byName = new Map(ranked.map((w) => [w.name, w]));
    L.geoJSON(geometry, {
      onEachFeature: (feature, layer) => {
        const name = feature.properties.name;
        const w = byName.get(name);
        const band = !w
          ? 3
          : w.rank <= Math.ceil(ranked.length / 5)
            ? 0
            : w.rank <= Math.ceil(ranked.length / 2)
              ? 1
              : 2;
        const shape = layer as L.Polygon | L.FeatureGroup;
        shape.setStyle({ fillColor: bands[band].color, fillOpacity: 0.96 });
        const tooltip = document.createElement("span");
        tooltip.textContent =
          name +
          (w ? " · " + percent(w.score) + " filing likelihood" : " · Unscored");
        shape.bindTooltip(tooltip, { sticky: true });
        if (w) shape.on("click", () => choose(name));
        shapes.current.set(name, shape);
      },
    }).addTo(m);
    const resize = new ResizeObserver(() => m.invalidateSize());
    resize.observe(target.current!);
    return () => {
      resize.disconnect();
      shapes.current.clear();
      m.remove();
      map.current = null;
    };
  }, [bounds, geometry, ranked, choose]);

  useEffect(() => {
    for (const [name, layer] of shapes.current) {
      const active = name === selected;
      layer.setStyle({
        color: active ? "#ed962e" : "#446a60",
        weight: active ? 3 : 0.7,
        opacity: active ? 1 : 0.75,
      });
    }
    const focus = shapes.current.get(selected);
    if (focus && map.current) {
      focus.bringToFront();
      if (!map.current.getBounds().contains(focus.getBounds())) {
        map.current.fitBounds(focus.getBounds(), {
          padding: [28, 28],
          maxZoom: 13,
        });
      }
    }
  }, [ranked, selected]);

  return (
    <section className="mapcard future-map">
      <div className="cardhead">
        <div>
          <span className="eyebrow">Relative rank · {ranked.length} wards</span>
          <h2>Filing likelihood</h2>
        </div>
        <button
          className="quiet"
          onClick={() => map.current?.fitBounds(bounds)}
        >
          Fit Bengaluru
        </button>
      </div>
      <div
        ref={target}
        className="map"
        aria-label="Bengaluru ward rankings for waterlogging reports"
      />
      <div className="legend">
        {bands.map((b) => (
          <span key={b.label}>
            <i className="dot" style={{ background: b.color }} /> {b.label}
          </span>
        ))}
        <span className="muted">Shading shows relative rank only.</span>
      </div>
    </section>
  );
}

function WardDetail({
  data,
  current,
  reports,
  choose,
}: {
  data: Outlook;
  current: RankedWard;
  reports: Filing[];
  choose: (name: string) => void;
}) {
  const options = useMemo(
    () => [...data.rows].sort((a, b) => a.name.localeCompare(b.name)),
    [data],
  );
  const dates = rainDates(data.start);
  return (
    <aside className="panel future-detail">
      <label htmlFor="outlook-ward" className="eyebrow">
        Inspect a ward
      </label>
      <select
        id="outlook-ward"
        value={current.name}
        onChange={(e) => choose(e.target.value)}
      >
        {options.map((w) => (
          <option key={w.name}>{w.name}</option>
        ))}
      </select>
      <div className="future-score" aria-live="polite">
        <div className="stathead">
          {current.corporation} corporation{" "}
          <b>
            Rank {current.rank} / {data.rows.length}
          </b>
        </div>
        <strong>{percent(current.score)}</strong>
        <div>Estimated chance of at least one filing in three days</div>
      </div>
      <h3>
        Forecast rain <span className="muted">· mm</span>
      </h3>
      <div className="future-rain">
        {current.rain_mm.map((n, i) => (
          <div key={dates[i]}>
            <span>{day(dates[i], false)}</span>
            <b>{fmt(n, 1)}</b>
          </div>
        ))}
      </div>
      <small>
        {current.rain_mm.every((value) => value === 0)
          ? "The grid forecasts no rain. Delayed reports of earlier incidents can still be filed."
          : "Weather grid cells may cover several wards."}
      </small>
      <h3>Earlier waterlogging filings</h3>
      <div className="future-history">
        <div>
          <b>{current.reports}</b> in the archive
        </div>
        <div>
          <b>{current.recent}</b> in the final 21 archive days
        </div>
      </div>
      <small>
        Through {day(data.history_end)}
        {current.last ? " · Latest filing " + day(current.last, false) : ""}
      </small>
      {reports.length > 0 && (
        <details key={current.name} className="future-records">
          <summary>View complaint IDs</summary>
          <div className="scroll filings">
            {reports.map((f) => (
              <div key={f.id} className="row">
                <strong>#{f.id}</strong>
                <span>{day(f.date, false)}</span>
                <span>{f.status}</span>
              </div>
            ))}
          </div>
        </details>
      )}
      {current.drivers.length > 0 && (
        <>
          <h3>Largest model contributions</h3>
          {current.drivers.map((d) => (
            <div className="row" key={d.label}>
              {d.label}{" "}
              <b>
                {d.effect > 0 ? "+" : ""}
                {fmt(d.effect, 3)}
              </b>
            </div>
          ))}
          <small>
            Positive values raise the model’s log-odds of a filing. These
            associations do not establish causes.
          </small>
        </>
      )}
    </aside>
  );
}

function Ranking({
  ranked,
  selected,
  choose,
}: {
  ranked: RankedWard[];
  selected: string;
  choose: (name: string) => void;
}) {
  const [previous, setPrevious] = useState(false);
  const [query, search] = useState("");
  const filtered = ranked.filter(
    (w) =>
      (!previous || w.reports > 0) &&
      w.name.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <section className="panel future-ranking">
      <span className="eyebrow">Compare wards</span>
      <h2>Three-day ranking</h2>
      <div className="future-filters">
        <input
          type="search"
          className="quiet"
          aria-label="Filter rankings by ward name"
          placeholder="Search ward names"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        <label className="check">
          <input
            type="checkbox"
            checked={previous}
            onChange={(e) => setPrevious(e.target.checked)}
          />
          Only wards with earlier filings
        </label>
      </div>
      <small>
        {filtered.length} of {ranked.length} wards · Select a ward to see its
        details above.
      </small>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Ward</th>
              <th>Rank</th>
              <th>Prior filings</th>
              <th>Likelihood</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((w) => (
              <tr key={w.name} className={selected === w.name ? "picked" : ""}>
                <td>
                  <button
                    className="ward-link"
                    aria-pressed={selected === w.name}
                    onClick={() => {
                      choose(w.name);
                      document
                        .getElementById("outlook-ward")
                        ?.focus({ preventScroll: true });
                      document
                        .getElementById("outlook-ward")
                        ?.scrollIntoView({ block: "center" });
                    }}
                  >
                    {w.name}
                  </button>
                </td>
                <td>{w.rank}</td>
                <td>{w.reports}</td>
                <td>
                  <strong>{percent(w.score)}</strong>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!filtered.length && (
          <p>No matching wards. Adjust the filters above.</p>
        )}
      </div>
    </section>
  );
}

function Evaluation({
  data,
  ranked,
  r,
}: {
  data: Outlook;
  ranked: RankedWard[];
  r: Report;
}) {
  const e = data.evaluation;
  return (
    <section className="panel future-evaluation">
      <span className="eyebrow">
        Later observations · {range(e.start, e.end)}
      </span>
      <h2>How well did this forecast work?</h2>
      <p>
        Each three-day period was predicted from earlier records and archived
        ECMWF IFS rain forecasts. Across {e.windows} separate periods,{" "}
        {fmt(e.positives, 0)} of {fmt(e.samples, 0)} observations across wards
        included a waterlogging filing. The baseline uses only earlier filing
        counts. Each model was refit with an eight-day gap between the filing
        cutoff and the first forecast day.
      </p>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Measure</th>
              <th>Model</th>
              <th>Baseline</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>ROC AUC</td>
              <td>{fmt(e.metrics.auc, 3)}</td>
              <td>{fmt(e.baseline.auc, 3)}</td>
            </tr>
            <tr>
              <td>Average precision</td>
              <td>{fmt(e.metrics.ap, 3)}</td>
              <td>{fmt(e.baseline.ap, 3)}</td>
            </tr>
            <tr>
              <td>Brier score</td>
              <td>{fmt(e.metrics.brier, 4)}</td>
              <td>{fmt(e.baseline.brier, 4)}</td>
            </tr>
            <tr>
              <td>Positives in top fifth</td>
              <td>
                {e.captured} / {e.positives}
              </td>
              <td>
                {e.baseline_captured} / {e.positives}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <small>
        Lower Brier scores are better. The other measures favour higher values.
        Short histories limit how well this test represents other seasons.
      </small>
      <h3>Training and sources</h3>
      <p>
        {data.algorithm} · {fmt(data.training_samples, 0)} training observations
        across {data.training_windows} three-day periods. The inputs combine
        prior filing frequency, Sentinel radar and optical data, terrain, ward
        area, waterway distance and forecast rainfall. The target is a Sahaaya
        filing. Repeated reports, delays and differences in reporting rates may
        affect the rankings.
      </p>
      <a
        href={data.weather_url}
        target="_blank"
        rel="noreferrer"
        className="download"
      >
        {data.weather_source}
        <span>↗</span>
      </a>
      <a
        href={file(r, "reports.csv")}
        download="reports.csv"
        className="download"
      >
        Original filings and exclusions<span>CSV ↓</span>
      </a>
      <a
        href={"/api/runs/" + r.run + "/forecast/backtest.csv"}
        download="backtest.csv"
        className="download"
      >
        Dated validation results<span>CSV ↓</span>
      </a>
      <div className="future-downloads">
        <button
          className="quiet"
          onClick={() => exportData(data, ranked, "csv")}
        >
          Ward scores ↓ CSV
        </button>
        <button
          className="quiet"
          onClick={() => exportData(data, ranked, "json")}
        >
          Full forecast ↓ JSON
        </button>
      </div>
    </section>
  );
}

function Results({ r, bundle }: { r: Report; bundle: Bundle }) {
  const { outlook, geometry, filings } = bundle;
  // Use the same deterministic tie break as the model's evaluation.
  const ranked = useMemo(
    () =>
      [...outlook.rows]
        .sort(
          (a, b) =>
            b.score - a.score ||
            (a.name < b.name ? -1 : a.name > b.name ? 1 : 0),
        )
        .map((w, i) => ({ ...w, rank: i + 1 })),
    [outlook],
  );
  const [selected, choose] = useState("");
  const current = ranked.find((w) => w.name === selected) ?? ranked[0];
  const reports = (filings[current.name] ?? []).filter(
    (f) => f.date <= outlook.history_end,
  );
  const stale = outlook.status !== "upcoming";
  return (
    <>
      <div className={"future-window" + (stale ? " stale" : "")} role="status">
        <div>
          <span className="eyebrow">
            {stale
              ? outlook.status === "in_progress"
                ? "Window already in progress"
                : "Expired forecast"
              : "Forecast window · IST"}
          </span>
          <h2>{range(outlook.start, outlook.end)}</h2>
        </div>
        <div>
          <b>{fmt(outlook.observations, 0)} Sahaaya filings</b> through{" "}
          {day(outlook.history_end)}
          <small>Weather snapshot retrieved {issueTime(outlook.issued)}</small>
        </div>
      </div>
      {(stale || outlook.notice) && (
        <div role="alert" className="future-warning">
          {stale && (
            <strong>
              Archived outlook. This period is no longer entirely in the
              future.{" "}
            </strong>
          )}
          {outlook.notice}
        </div>
      )}
      <div className="studyNote">
        <span className="badge">Experimental</span>
        The model estimates the likelihood of a waterlogging report. A ward can
        flood without a filing. This map cannot verify inundation and provides
        no official flood warning.
      </div>
      <div className="future-overview">
        <WardMap
          bounds={r.bounds}
          geometry={geometry}
          ranked={ranked}
          selected={current.name}
          choose={choose}
        />
        <WardDetail
          data={outlook}
          current={current}
          reports={reports}
          choose={choose}
        />
      </div>
      <div className="future-analysis">
        <Ranking ranked={ranked} selected={current.name} choose={choose} />
        <Evaluation data={outlook} ranked={ranked} r={r} />
      </div>
    </>
  );
}

export function Future({ r }: { r: Report }) {
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [attempt, retry] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    // A tab left open overnight must never keep yesterday’s "upcoming" label.
    const calendar = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
    });
    let currentDay = calendar.format(new Date());
    function checkDate() {
      const now = calendar.format(new Date());
      if (currentDay === now) return;
      currentDay = now;
      setBusy(true);
      setBundle(null);
      retry((n) => n + 1);
    }
    const clock = window.setInterval(checkDate, 60000);
    document.addEventListener("visibilitychange", checkDate);
    return () => {
      window.clearInterval(clock);
      document.removeEventListener("visibilitychange", checkDate);
    };
  }, []);
  useEffect(() => {
    const ctrl = new AbortController();
    const { signal } = ctrl;
    const base = "/api/runs/" + r.run + "/forecast";
    setBusy(true);
    setError("");
    Promise.all([
      request<Outlook>(base + (attempt ? "?refresh=true" : ""), signal),
      request<FeatureCollection>(file(r, "wards.geojson"), signal),
      request<Record<string, Filing[]>>(file(r, "filings.json"), signal),
    ])
      .then(([outlook, geometry, filings]) => {
        if (signal.aborted) return;
        if (
          !outlook.rows?.length ||
          outlook.rows.some(
            (w) =>
              !Number.isFinite(w.score) ||
              w.score < 0 ||
              w.score > 1 ||
              w.rain_mm?.length !== 3 ||
              w.rain_mm.some((mm) => !Number.isFinite(mm) || mm < 0),
          )
        )
          throw Error("The forecast has incomplete scores or rain values.");
        setBundle({ outlook, geometry, filings });
      })
      .catch((reason: unknown) => {
        if (signal.aborted) return;
        setBundle(null);
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not load the outlook.",
        );
      })
      .finally(() => {
        if (!signal.aborted) setBusy(false);
      });
    return () => ctrl.abort();
  }, [attempt, r]);

  return (
    <div className="future">
      <div className="heading">
        <div>
          <span className="eyebrow region">
            <i />
            Bengaluru, Karnataka
          </span>
          <h1>Future Prediction</h1>
          <p>Three-day waterlogging filing risk by ward</p>
        </div>
        <button
          className="quiet"
          onClick={() => retry((n) => n + 1)}
          disabled={busy}
        >
          {busy
            ? "Checking forecast…"
            : error
              ? "Retry forecast"
              : "Refresh forecast"}
        </button>
      </div>
      {error && (
        <section className="panel" role="alert">
          <h2>Forecast unavailable</h2>
          <p>{error}</p>
        </section>
      )}
      {busy && !bundle && (
        <section className="panel" role="status">
          Loading the forecast and ward observations…
        </section>
      )}
      {bundle && <Results r={r} bundle={bundle} />}
    </div>
  );
}
