import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  file,
  fmt,
  names,
  type Inspection,
  type Layer,
  type Filing,
  type Ward,
  type Report,
  type Surface,
} from "./types";

const styles: Record<Layer, L.PathOptions> = {
  roads: { color: "#63736b", weight: 1, opacity: 0.54 },
  buildings: { color: "#697269", weight: 0.5, fillOpacity: 0.26 },
  waterways: { color: "#518aa2", weight: 2, opacity: 0.88 },
  wards: { color: "#4c615c", weight: 1.4, dashArray: "5 5", fill: false },
  exposed_roads: { color: "#a53625", weight: 3 },
  exposed_buildings: {
    color: "#9f332b",
    weight: 1,
    fillColor: "#ee7451",
    fillOpacity: 0.86,
  },
};
const surfaces: Record<Surface, string> = {
  reports: "All filings · Sep–6 Dec",
  sep: "Filings · 15 Sep",
  oct: "Filings · 5–6 Oct",
  nov: "Filings · November",
  dec: "Filings · 1–6 Dec",
  risk: "Dec · report priority",
  spread: "Model disagreement",
  terrain: "Elevation",
};
const labels: Record<Layer, string> = {
  roads: "Major roads",
  buildings: "Civic & institutional buildings",
  waterways: "Mapped waterways",
  wards: "Boundary lines",
  exposed_roads: "Priority roads",
  exposed_buildings: "Priority buildings",
};
type Props = { r: Report };
const filters: Partial<Record<Surface, (f: Filing) => boolean>> = {
  reports: () => true,
  sep: (f) => f.date === "2026-09-15",
  oct: (f) => ["2026-10-05", "2026-10-06"].includes(f.date),
  nov: (f) => f.date.startsWith("2026-11"),
  dec: (f) => f.date.startsWith("2026-12"),
};
const colors = ["#d5e1da", "#84bbb7", "#388587", "#164651"];
async function get(r: Report, name: string) {
  const res = await fetch(file(r, name));
  if (!res.ok) throw Error("Could not load " + name);
  return res.json();
}
export function Explorer({ r }: Props) {
  const el = useRef<HTMLDivElement>(null),
    map = useRef<L.Map | null>(null);
  const polygons = useRef(new Map<string, L.Polygon>());
  const [surface, view] = useState<Surface>("reports"),
    [opacity, setOpacity] = useState(0.9);
  const [active, toggle] = useState<Layer[]>(["wards"]);
  const [wards, setWards] = useState<Ward[]>([]),
    [current, select] = useState("");
  const [filings, setFilings] = useState<Record<string, Filing[]>>({});
  const [details, inspect] = useState<Record<string, Inspection>>({});
  const [problem, err] = useState("");
  const filter = filters[surface];
  const list = (name: string) =>
    (filings[name] || []).filter(filter || filters.reports!);
  const selected = wards.find((w) => w.name === current);
  const ranked = wards
    .filter((w) => w.score != null)
    .sort((a, b) =>
      filter ? list(b.name).length - list(a.name).length : b.score! - a.score!,
    );
  function choose(name: string) {
    select(name);
    const poly = polygons.current.get(name);
    if (!name) map.current?.fitBounds(r.bounds);
    if (poly)
      map.current?.fitBounds(poly.getBounds(), {
        padding: [40, 40],
        maxZoom: 14,
      });
  }
  useEffect(() => {
    const m = L.map(el.current!, {
      zoomControl: false,
      preferCanvas: true,
      zoomSnap: 0.25,
      maxZoom: 18,
      minZoom: 8,
      maxBounds: L.latLngBounds(r.bounds).pad(0.25),
    });
    map.current = m;
    m.fitBounds(r.bounds);
    m.attributionControl.setPrefix(false);
    m.attributionControl.addAttribution(
      "Sahaaya 2.0 · GBA wards · © OpenStreetMap contributors",
    );
    L.control.scale({ imperial: false }).addTo(m);
    L.control.zoom().addTo(m);
    const resize = new ResizeObserver(() => m.invalidateSize());
    resize.observe(el.current!);
    let stopped = false;
    Promise.all(
      ["wards.geojson", "filings.json", "details.json"].map((f) => get(r, f)),
    )
      .then(([data, records, drivers]) => {
        if (stopped) return;
        const items: Ward[] = [];
        L.geoJSON(data, {
          onEachFeature: (f, l) => {
            const w: Ward = f.properties;
            items.push(w);
            const polygon = l as L.Polygon;
            polygons.current.set(w.name, polygon);
            polygon.on("click", () => select(w.name));
            polygon.bindTooltip(w.name, { sticky: true });
          },
        }).addTo(m);
        setFilings(records);
        inspect(drivers);
        setWards(items.sort((a, b) => a.name.localeCompare(b.name)));
      })
      .catch((e) => err(String(e)));
    return () => {
      stopped = true;
      resize.disconnect();
      polygons.current.clear();
      m.remove();
      map.current = null;
    };
  }, [r]);
  useEffect(() => {
    for (const w of wards) {
      const poly = polygons.current.get(w.name)!;
      const count = list(w.name).length;
      const shade =
        colors[count === 0 ? 0 : count === 1 ? 1 : count < 5 ? 2 : 3];
      const focus = w.name === current;
      poly.setStyle({
        color: focus ? "#102f29" : "#466158",
        weight: focus ? 3 : active.includes("wards") ? 0.7 : 0,
        opacity: focus ? 1 : 0.65,
        fillOpacity: filter && w.reports !== null ? opacity : 0,
        fillColor: shade,
      });
      poly.setTooltipContent(
        w.name +
          " · " +
          (w.score === null
            ? "Unmatched"
            : filter
              ? count + " filings"
              : "Dec score " + fmt(w.score, 3)),
      );
    }
    if (current) polygons.current.get(current)?.bringToFront();
    if (!filter) {
      const layer = L.imageOverlay(file(r, surface + ".png"), r.bounds, {
        opacity,
        pane: "tilePane",
      }).addTo(map.current!);
      return () => {
        layer.remove();
      };
    }
  }, [wards, filings, current, active, opacity, surface, r]);
  const cache = useRef(new Map<Layer, L.GeoJSON>());
  useEffect(() => {
    const layers: L.GeoJSON[] = [];
    let stop = false;
    for (const key of active) {
      if (key === "wards") continue;
      const add = async () => {
        let layer = cache.current.get(key);
        if (!layer) {
          const data = await get(r, key + ".geojson");
          if (stop) return;
          layer = L.geoJSON(data, { interactive: false, style: styles[key] });
          cache.current.set(key, layer);
        }
        layer.addTo(map.current!);
        layers.push(layer);
      };
      add().catch((e) => err(String(e)));
    }
    return () => {
      stop = true;
      layers.forEach((l) => l.remove());
    };
  }, [active, r]);
  return (
    <>
      <div className="mapgrid">
        <section className="mapcard">
          <div className="cardhead">
            <div>
              <span className="eyebrow">
                {filter ? "Municipal observations" : "Model & terrain"}
              </span>
              <h2>{surfaces[surface]}</h2>
            </div>
            <button
              className="quiet"
              onClick={() => {
                map.current?.fitBounds(r.bounds);
                select("");
              }}
            >
              ⌖ Fit area
            </button>
          </div>
          <div className="mapwrap">
            <div
              className="map"
              ref={el}
              aria-label="Interactive Bengaluru ward map"
            />
            <div className="north">
              ▲<small>N</small>
            </div>
          </div>
          <div className="legend">
            {filter ? (
              <>
                {" "}
                {["0", "1", "2–4", "5+"].map((label, i) => (
                  <span key={label}>
                    <i
                      className="dot"
                      style={{
                        background: colors[i],
                        display: "inline-block",
                        marginRight: 6,
                      }}
                    />
                    {label}
                  </span>
                ))}{" "}
                <b>
                  {wards.reduce((n, w) => n + list(w.name).length, 0)} filings
                </b>
              </>
            ) : surface === "risk" ? (
              <>
                <i className="dot low" />
                Lower 40% <i className="dot med" />
                Middle 40% <i className="dot high" />
                Top 20%
              </>
            ) : surface === "spread" ? (
              <>
                <i className="scale spread" />
                Fold SD · 0 to 0.35+
              </>
            ) : (
              <>
                <i className="scale terrain" />
                Lower to higher
              </>
            )}
            <span className="muted">Blank · no coverage</span>
          </div>
        </section>
        <aside className="panel">
          <h2>Map layers</h2>
          <label className="field" htmlFor="surface">
            Show on map
          </label>
          <select
            id="surface"
            value={surface}
            onChange={(e) => view(e.target.value as Surface)}
          >
            {Object.entries(surfaces).map(([key, label]) => (
              <option value={key} key={key}>
                {label}
              </option>
            ))}
          </select>
          <label className="field" htmlFor="ward">
            Find a ward
          </label>
          <select
            id="ward"
            value={current}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">All Bengaluru</option>
            {wards.map((w) => (
              <option key={w.name}>{w.name}</option>
            ))}
          </select>
          {selected && (
            <p>
              {selected.score === null
                ? "No matching coverage"
                : list(current).length +
                  " filings · Dec score " +
                  fmt(selected.score, 3)}
            </p>
          )}
          <label className="field slider" htmlFor="opacity">
            Opacity <b>{Math.round(opacity * 100)}%</b>
          </label>
          <input
            type="range"
            id="opacity"
            min="0"
            max="1"
            step=".01"
            value={opacity}
            onChange={(e) => setOpacity(+e.target.value)}
          />
          <div className="rule" />
          <div className="field">Infrastructure & boundaries</div>
          {Object.entries(labels).map(([key, label]) => (
            <label key={key} className="check">
              <input
                type="checkbox"
                checked={active.includes(key as Layer)}
                onChange={() =>
                  toggle((prev) =>
                    prev.includes(key as Layer)
                      ? prev.filter((x) => x !== key)
                      : [...prev, key as Layer],
                  )
                }
              />
              {label}
            </label>
          ))}
          {problem && <p role="alert">{problem}</p>}
        </aside>
      </div>
      <div className="lowergrid">
        <section className="panel">
          <span className="eyebrow">Ward inspection</span>
          <h2>{current || "Select a Bengaluru ward"}</h2>
          {!selected ? (
            <p>
              Click the map or choose a name to inspect dated complaint IDs and
              the model explanation. The 15 September and 5–6 October views
              filter by filing date. A filing may refer to an earlier incident.
            </p>
          ) : selected.score === null ? (
            <p>No matched ward-month records. Excluded from the model.</p>
          ) : (
            <>
              <p>
                {selected.corporation} · December reporting score{" "}
                <strong>{fmt(selected.score, 3)}</strong> · fold SD{" "}
                {fmt(selected.spread!, 3)}
              </p>
              {details[current]?.drivers?.slice(0, 4).map((d) => (
                <div className="row" key={d.feature}>
                  {names[d.feature]}
                  <b>
                    {d.shap > 0 ? "+" : ""}
                    {fmt(d.shap, 3)}
                  </b>
                </div>
              ))}
              <small>{r.explanation} · before calibration</small>
              <h3>
                {list(current).length} filings ·{" "}
                {filter ? surfaces[surface] : "all dates"}
              </h3>
              <div className="scroll filings">
                {list(current).map((f) => (
                  <div key={f.id} className="row">
                    <b>#{f.id}</b>
                    <span>{f.date}</span>
                    {f.status}
                  </div>
                ))}
              </div>
            </>
          )}
          <h3>Independent event reports</h3>
          <p>
            <a
              href={r.provenance.sources.at(-2)!.url}
              target="_blank"
              rel="noreferrer"
            >
              15 September 2026
            </a>{" "}
            · Waterlogging near Manyata Tech Park on the route toward Hebbal.
          </p>
          <p>
            <a
              href={r.provenance.sources.at(-1)!.url}
              target="_blank"
              rel="noreferrer"
            >
              5–6 October 2026
            </a>{" "}
            · GBA officials reported waterlogging in Hennur, Doddanekundi, ITPL
            and Indiranagar, and flooding at Hoodi and Shivananda Circle
            underpasses.
          </p>
          <small>News coverage is separate from the complaint inventory.</small>
        </section>
        <section className="panel">
          <span className="eyebrow">
            {filter ? "Reported waterlogging" : "Model ranking"}
          </span>
          <h2>
            {filter ? "Most filings in view" : "December reporting priority"}
          </h2>
          <p>
            Scores estimate relative likelihood of a filing. The November model
            identified {r.external_event.metrics.confusion[1][1]} of{" "}
            {r.external_event.positives} wards with filings at a 0.5 cutoff.
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Ward</th>
                  <th>Filings{!filter ? " · all" : ""}</th>
                  <th>Dec score</th>
                </tr>
              </thead>
              <tbody>
                {ranked
                  .filter((w) => !filter || list(w.name).length > 0)
                  .slice(0, 10)
                  .map((w) => (
                    <tr key={w.name}>
                      <td>
                        <button
                          className="ward-link"
                          onClick={() => choose(w.name)}
                        >
                          {w.name}
                        </button>
                      </td>
                      <td>{list(w.name).length}</td>
                      <td>{fmt(w.score!, 3)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </>
  );
}
