export type Metric = {
  accuracy: number;
  precision: number;
  recall: number;
  f1: number;
  iou: number;
  auc: number;
  ap: number;
  brier: number;
  confusion: number[][];
};
export type Report = {
  run: string;
  bounds: [[number, number], [number, number]];
  pixel_m: number;
  block_m: number;
  thresholds: number[];
  samples: number;
  positives: number;
  block_count: number;
  calibrated: Metric;
  provenance: {
    title: string;
    region: string;
    event: string;
    label_type: string;
    description: string;
    inputs: string;
    ward_vintage: string;
    sources: { name: string; url: string }[];
  };
  comparisons: {
    algorithm: string;
    sensor: string;
    spatial: Metric;
    random: Metric;
  }[];
  shap: { feature: string; importance: number }[];
  reliability: { predicted: number; observed: number; n: number }[];
  folds: { fold: number; train_n: number; test_n: number; metrics: Metric }[];
  exposure: {
    area_km2: number;
    high_km2: number;
    coverage_pct: number;
    road_km: number;
    road_pct: number;
    buildings: number;
    building_pct: number;
    road_covered_km: number;
    buildings_covered: number;
    wards: {
      name: string;
      covered_km2: number;
      high_km2: number;
      high_pct: number;
    }[];
  };
};
export type Layer =
  | "roads"
  | "buildings"
  | "waterways"
  | "wards"
  | "inventory"
  | "exposed_roads"
  | "exposed_buildings";
export type Surface = "risk" | "spread" | "terrain";
export type Inspection = {
  covered: boolean;
  reason?: string;
  score?: number;
  spread?: number;
  drivers?: { feature: string; shap: number; value: number }[];
};
export const file = (r: Report, name: string) =>
  "/api/runs/" + r.run + "/files/" + name;
export const fmt = (v: number, n = 1) =>
  v.toLocaleString("en-IN", {
    maximumFractionDigits: n,
    minimumFractionDigits: n,
  });
export const names: Record<string, string> = {
  vv_db: "Radar VV",
  vh_db: "Radar VH",
  vv_vh_db: "VV / VH contrast",
  ndvi: "Vegetation index",
  ndwi: "Water index",
  ndbi: "Built-up index",
  elevation_m: "Elevation",
  slope_deg: "Slope",
  aspect_sin: "Aspect · sine",
  aspect_cos: "Aspect · cosine",
  flow_cells: "Flow accumulation",
  twi: "Terrain wetness",
  waterway_m: "Waterway distance",
  rain_7d_mm: "Seven-day rainfall",
};
