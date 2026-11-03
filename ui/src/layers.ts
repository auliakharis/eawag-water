// Sources, layers and style expressions of the map.
import type { ExpressionSpecification, FilterSpecification, Map as MlMap } from "maplibre-gl";
import type { FeatureCollection } from "geojson";
import { dataUrl } from "./data";
import { COLORS } from "./vocab";

export const HEX_FADE: [number, number] = [7.5, 9]; // hexagons fade out, points in
const HEX_KM2: Record<number, number> = { 4: 1770.3, 5: 252.9, 6: 36.13 }; // mean H3 cell area

export const RAMP = ["#f7fcf0", "#ccebc5", "#7bccc4", "#43a2ca", "#0868ac", "#084081"];
export const METRICS: Record<string, { label: string; stops: number[]; unit: string }> = {
  density: { label: "Access points per 100 km²", stops: [0.1, 0.5, 2, 10, 50, 200], unit: "" },
  per1000: { label: "Access points per 1,000 people", stops: [0.05, 0.25, 0.5, 1, 2, 4], unit: "" },
  inf_density: { label: "Infrastructure per 100 km²", stops: [0.01, 0.05, 0.2, 1, 5, 20], unit: "" },
  within: { label: "Population within reach of an access point", stops: [0, 20, 40, 60, 80, 100], unit: "%" },
  served: { label: "Population served by access points", stops: [0, 20, 40, 60, 80, 100], unit: "%" },
  served_total: { label: "Population served (access points + infrastructure)", stops: [0, 20, 40, 60, 80, 100], unit: "%" },
};

const get = (f: string): ExpressionSpecification => ["coalesce", ["get", f], 0];

export const fieldNames = (scenario: string) => ({
  within: `pop_within_ap_${scenario}`,
  served: `pop_served_ap_${scenario}`,
  withinInf: `pop_within_inf_${scenario}`,
  servedInf: `pop_served_inf_${scenario}`,
});

// number of access points / infrastructure facilities of the scenario
export const pointsExpr = (scenario: string): ExpressionSpecification =>
  scenario === "all" ? get("n") : ["-", get("n"), get("n_av_non_functional")];
// infrastructure of the enabled types only
const infField = (t: string, scenario: string) => (scenario === "all" ? [`n_inf_${t}`] : [`n_inf_${t}`, `n_inf_nf_${t}`]);
const infExpr = (scenario: string, types: string[]): ExpressionSpecification =>
  ["+", 0, ...types.map((t): ExpressionSpecification => {
    const [n, nf] = infField(t, scenario);
    return nf ? ["-", get(n), get(nf)] : get(n);
  })] as ExpressionSpecification;
export const infCount = (s: Record<string, number | undefined>, scenario: string, t: string) =>
  infField(t, scenario).reduce((a, f, i) => a + (i ? -1 : 1) * (s[f] ?? 0), 0);

// infra: the enabled infrastructure types
export function metricExpr(metric: string, scenario: string, infra: string[] = []): ExpressionSpecification {
  const f = fieldNames(scenario);
  const pop = get("pop");
  const perPop = (num: ExpressionSpecification, k: number): ExpressionSpecification => [
    "case", [">", pop, 0], ["*", k, ["/", num, pop]], -1,
  ];
  const perArea = (num: ExpressionSpecification): ExpressionSpecification =>
    ["*", 100, ["/", num, ["match", ["get", "res"], 4, HEX_KM2[4], 5, HEX_KM2[5], HEX_KM2[6]]]];
  switch (metric) {
    case "per1000": return perPop(pointsExpr(scenario), 1000);
    case "inf_density": return perArea(infExpr(scenario, infra));
    case "within": return perPop(get(f.within), 100);
    case "served": return perPop(get(f.served), 100);
    case "served_total": return perPop(["+", get(f.served), get(f.servedInf)], 100);
    default: return perArea(pointsExpr(scenario));
  }
}

// transparent where there is nothing to show: no points (counts) or no population (shares)
export function hexColor(metric: string, scenario: string, infra: string[] = []): ExpressionSpecification {
  const stops = METRICS[metric].stops.flatMap((s, i) => [s, RAMP[i]]);
  const v = metricExpr(metric, scenario, infra);
  const empty: ExpressionSpecification = METRICS[metric].unit === "%" ? ["<", v, 0] : ["<=", v, 0];
  return ["case", empty, "rgba(0,0,0,0)", ["interpolate", ["linear"], v, ...stops] as ExpressionSpecification];
}

export const hexOpacity = (max: number): ExpressionSpecification => ["interpolate", ["linear"], ["zoom"], HEX_FADE[0], max, HEX_FADE[1], 0];

export function pointColor(attr: string): ExpressionSpecification {
  const pairs = Object.entries(COLORS[attr]).flat();
  return ["match", ["get", attr], ...pairs, "#9ca3af"] as unknown as ExpressionSpecification;
}

export function pointFilter(selected: Record<string, Set<string>>): FilterSpecification {
  return ["all", ...Object.entries(selected).map(
    ([attr, values]) => ["in", ["get", attr], ["literal", [...values]]] as ExpressionSpecification,
  )] as FilterSpecification;
}

const fadeIn: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], HEX_FADE[0] + 0.4, 0, HEX_FADE[1], 1];

export function addLayers(map: MlMap) {
  const pm = (f: string) => `pmtiles://${dataUrl(f)}`;
  map.addSource("population", { type: "raster", url: pm("population.pmtiles"), tileSize: 256 });
  map.addSource("hex", { type: "vector", url: pm("hex.pmtiles") });
  map.addSource("regions", { type: "vector", url: pm("regions.pmtiles") });
  map.addSource("water", { type: "vector", url: pm("water.pmtiles") });
  map.addSource("radius", { type: "geojson", data: { type: "FeatureCollection", features: [] } });

  const below = map.getStyle().layers.find((l) => l.type === "symbol")?.id; // keep basemap labels on top
  map.addLayer({ id: "population", type: "raster", source: "population", paint: { "raster-opacity": 0.6, "raster-resampling": "linear" } }, below);
  map.addLayer({
    id: "hex", type: "fill", source: "hex", "source-layer": "hex", maxzoom: HEX_FADE[1],
    paint: { "fill-color": hexColor("density", "excl_nf"), "fill-opacity": hexOpacity(0.7) },
  }, below);
  for (const [layer, minzoom] of [["countries", 0], ["adm1", 4]] as const) {
    map.addLayer({ id: `${layer}-hit`, type: "fill", source: "regions", "source-layer": layer, minzoom, paint: { "fill-color": "#000", "fill-opacity": 0 } });
    map.addLayer({
      id: `${layer}-sel`, type: "fill", source: "regions", "source-layer": layer, filter: ["in", ["get", "iso"], ["literal", []]],
      paint: { "fill-color": "#f97316", "fill-opacity": 0.12 },
    });
    map.addLayer({
      id: `${layer}-sel-line`, type: "line", source: "regions", "source-layer": layer, filter: ["in", ["get", "iso"], ["literal", []]],
      paint: { "line-color": "#ea580c", "line-width": 2.5 },
    });
  }
  map.addLayer({ id: "adm1-line", type: "line", source: "regions", "source-layer": "adm1", minzoom: 4, paint: { "line-color": "#64748b", "line-width": 0.6, "line-opacity": 0.6 } });
  map.addLayer({ id: "countries-line", type: "line", source: "regions", "source-layer": "countries", paint: { "line-color": "#334155", "line-width": ["interpolate", ["linear"], ["zoom"], 2, 0.6, 8, 1.6] } });
  map.addLayer({
    id: "points", type: "circle", source: "water", "source-layer": "points",
    paint: {
      "circle-color": pointColor("availability"),
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 1.6, 12, 3.5, 16, 7],
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 10, 0, 13, 1],
      "circle-opacity": fadeIn,
      "circle-stroke-opacity": fadeIn,
    },
  });
  map.addLayer({ id: "radius-fill", type: "fill", source: "radius", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#f97316", "fill-opacity": 0.1 } });
  map.addLayer({ id: "radius-line", type: "line", source: "radius", filter: ["==", ["geometry-type"], "Polygon"], paint: { "line-color": "#ea580c", "line-width": 2, "line-dasharray": [2, 1] } });
  map.addLayer({ id: "radius-center", type: "circle", source: "radius", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 5, "circle-color": "#ea580c", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
}

export function circle(lng: number, lat: number, km: number): FeatureCollection {
  const ring: [number, number][] = [];
  const d = km / 6371.0088;
  const [la, lo] = [(lat * Math.PI) / 180, (lng * Math.PI) / 180];
  for (let i = 0; i <= 96; i++) {
    const b = (2 * Math.PI * i) / 96;
    const lat2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(b));
    const lng2 = lo + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(lat2));
    ring.push([(lng2 * 180) / Math.PI, (lat2 * 180) / Math.PI]);
  }
  return {
    type: "FeatureCollection",
    features: [
      { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } },
      { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [lng, lat] } },
    ],
  };
}
