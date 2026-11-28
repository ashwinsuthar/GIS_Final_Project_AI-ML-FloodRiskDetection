import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  file,
  fmt,
  names,
  type Inspection,
  type Layer,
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
  inventory: {},
};
const surfaces: Record<Surface, string> = {
  risk: "Susceptibility",
  spread: "Model disagreement",
  terrain: "Elevation",
};
const labels: Record<Layer, string> = {
  roads: "Road network",
  buildings: "Building footprints",
  waterways: "Mapped waterways",
  wards: "Ward boundaries",
  exposed_roads: "High-zone roads",
  exposed_buildings: "High-zone buildings",
  inventory: "Training inventory",
};
type Props = { r: Report };
export function Explorer({ r }: Props) {
  const el = useRef<HTMLDivElement>(null),
    map = useRef<L.Map | null>(null);
  const [surface, view] = useState<Surface>("risk"),
    [opacity, setOpacity] = useState(0.77);
  const [active, toggle] = useState<Layer[]>(["roads", "waterways", "wards"]);
  const [loc, select] = useState<L.LatLng | null>(null),
    [result, inspect] = useState<Inspection | null>(null);
  const [problem, err] = useState(""),
    [pixelErr, pixelError] = useState("");
  const [busy, loading] = useState(false);
  const cache = useRef(new Map<Layer, L.GeoJSON>()),
    selected = useRef<L.CircleMarker | null>(null);
  useEffect(() => {
    const m = L.map(el.current!, {
      zoomControl: false,
      attributionControl: true,
      preferCanvas: true,
      zoomSnap: 0.25,
      maxZoom: 19,
      minZoom: 11,
    });
    map.current = m;
    m.fitBounds(r.bounds, { padding: [8, 8] });
    m.attributionControl.setPrefix(false);
    m.attributionControl.addAttribution(
      "© OpenStreetMap contributors · DataMeet",
    );
    L.control.scale({ imperial: false, position: "bottomleft" }).addTo(m);
    L.control.zoom({ position: "topleft" }).addTo(m);
    L.rectangle(r.bounds, {
      weight: 1,
      color: "#65847b",
      fill: false,
      interactive: false,
      dashArray: "4 5",
    }).addTo(m);
    m.on("click", (e) => select(e.latlng));
    const resize = new ResizeObserver(() => m.invalidateSize());
    resize.observe(el.current!);
    return () => {
      resize.disconnect();
      cache.current.clear();
      m.remove();
      map.current = null;
    };
  }, [r]);
  useEffect(() => {
    const m = map.current!;
    const image = L.imageOverlay(file(r, surface + ".png"), r.bounds, {
      opacity,
      interactive: false,
      pane: "tilePane",
    }).addTo(m);
    return () => {
      image.remove();
    };
  }, [surface, opacity, r]);
  useEffect(() => {
    const m = map.current!,
      ctrl = new AbortController();
    const loaded: L.Layer[] = [];
    err("");
    async function draw(key: Layer) {
      let geo = cache.current.get(key);
      if (!geo) {
        const res = await fetch(file(r, key + ".geojson"), {
          signal: ctrl.signal,
        });
        if (!res.ok) throw Error("Unable to load " + labels[key]);
        const data = await res.json();
        if (ctrl.signal.aborted) return;
        geo = L.geoJSON(data, {
          interactive: false,
          style: styles[key],
          pointToLayer: (f, latlng) =>
            L.circleMarker(latlng, {
              radius: 3,
              weight: 1,
              color: "#fff",
              fillColor: f.properties.label ? "#a33b29" : "#3e706f",
              fillOpacity: 0.9,
              interactive: false,
            }),
        });
        cache.current.set(key, geo);
      }
      if (!ctrl.signal.aborted) {
        geo.addTo(m);
        loaded.push(geo);
      }
    }
    Promise.all(active.map(draw)).catch((e) => {
      if (!ctrl.signal.aborted) err(String(e));
    });
    return () => {
      ctrl.abort();
      loaded.forEach((l) => l.remove());
    };
  }, [active, r]);
  useEffect(() => {
    if (!loc) return;
    const ctrl = new AbortController();
    selected.current?.remove();
    selected.current = L.circleMarker(loc, {
      radius: 7,
      weight: 3,
      color: "white",
      fillColor: "#123c38",
      fillOpacity: 1,
      interactive: false,
    }).addTo(map.current!);
    inspect(null);
    pixelError("");
    loading(true);
    fetch("/api/runs/" + r.run + "/pixel?lat=" + loc.lat + "&lon=" + loc.lng, {
      signal: ctrl.signal,
    })
      .then(async (res) => {
        if (!res.ok) throw Error("Pixel lookup failed");
        return res.json();
      })
      .then((v) => {
        if (!ctrl.signal.aborted) inspect(v);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) pixelError(String(e));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) loading(false);
      });
    return () => ctrl.abort();
  }, [loc, r]);
  return (
    <>
      <div className="mapgrid">
        <section className="mapcard">
          <div className="cardhead">
            <div>
              <span className="eyebrow">Study map</span>
              <h2>{surfaces[surface]}</h2>
            </div>
            <button
              className="quiet"
              onClick={() =>
                map.current?.fitBounds(r.bounds, { padding: [8, 8] })
              }
            >
              ⌖ Fit area
            </button>
          </div>
          <div className="mapwrap">
            <div
              className="map"
              ref={el}
              aria-label="Interactive Bengaluru flood map"
            />
            <div className="north" aria-hidden="true">
              ▲<small>N</small>
            </div>
          </div>
          <div className="legend">
            {surface === "risk" ? (
              <>
                <i className="dot low" />
                Low &lt; {r.thresholds[0]}
                <i className="dot med" />
                Moderate
                <i className="dot high" />
                High ≥ {r.thresholds[1]}
              </>
            ) : surface === "spread" ? (
              <>
                <i className="scale spread" /> Fold score SD · 0 to 0.35+
              </>
            ) : (
              <>
                <i className="scale terrain" /> Elevation · lower to higher
              </>
            )}
            <span className="muted">Blank · no coverage</span>
          </div>
        </section>
        <aside className="panel">
          <h2>Map layers</h2>
          <label className="field" htmlFor="surface">
            Raster surface
          </label>
          <select
            id="surface"
            value={surface}
            onChange={(e) => view(e.target.value as Surface)}
          >
            {Object.entries(surfaces).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <label className="field slider" htmlFor="opacity">
            Opacity <b>{Math.round(opacity * 100)}%</b>
          </label>
          <input
            id="opacity"
            type="range"
            min="0"
            max="1"
            step=".01"
            value={opacity}
            onChange={(e) => setOpacity(+e.target.value)}
          />
          <div className="rule" />
          <div className="field">Vector overlays</div>
          {Object.entries(labels).map(([key, label]) => (
            <label key={key} className="check">
              <input
                type="checkbox"
                checked={active.includes(key as Layer)}
                onChange={() =>
                  toggle((a) =>
                    a.includes(key as Layer)
                      ? a.filter((x) => x !== key)
                      : [...a, key as Layer],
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
          <span className="eyebrow">Point inspection</span>
          <h2>
            {loc
              ? fmt(loc.lat, 4) + "° N, " + fmt(loc.lng, 4) + "° E"
              : "Inspect a map cell"}
          </h2>
          <div aria-live="polite">
            {!loc ? (
              <p>
                Click the map to see a cell’s score and the features driving its
                prediction.
              </p>
            ) : busy ? (
              <p>Reading pixel…</p>
            ) : pixelErr ? (
              <p>{pixelErr}</p>
            ) : result?.covered ? (
              <>
                <p>
                  <strong>{fmt(result.score!, 3)}</strong> calibrated score ·{" "}
                  {fmt(result.spread!, 3)} fold SD
                </p>
                {result.drivers!.slice(0, 3).map((d) => (
                  <div className="row" key={d.feature}>
                    {names[d.feature]}
                    <b>
                      {d.shap > 0 ? "+" : ""}
                      {fmt(d.shap, 3)}
                    </b>
                  </div>
                ))}
                <small>Local TreeSHAP contributions in raw log-odds.</small>
              </>
            ) : (
              <p>{result?.reason}</p>
            )}
          </div>
        </section>
        <section className="panel">
          <span className="eyebrow">Exposure by ward</span>
          <h2>High-zone footprint</h2>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Ward in study area</th>
                  <th>High area</th>
                  <th>Of coverage</th>
                </tr>
              </thead>
              <tbody>
                {r.exposure.wards.map((w) => (
                  <tr key={w.name}>
                    <td>{w.name}</td>
                    <td>{fmt(w.high_km2, 3)} km²</td>
                    <td>{fmt(w.high_pct)}%</td>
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
