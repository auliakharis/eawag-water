// Sources and layers of the map: the active catalogue layer as a native raster (its own tiles), or a choropleth
// (hexagons from hex.pmtiles, admin regions coloured by feature-state from regions.json); overlays (points, outlines);
// selection; map types.
import type { ExpressionSpecification, FilterSpecification, Map as MlMap } from "maplibre-gl";
import type { FeatureCollection } from "geojson";
import { color, expr, numeric, stateValue, type Layer, type Metric } from "./catalog";
import { dataUrl } from "./data";
import { COLORS, MISSING } from "./vocab";

export const HEX_FADE: [number, number] = [7.5, 9]; // hexagons fade out, points in
export const CHORO = ["hex", "choro-countries", "choro-adm1"];

// map types: the vector basemap (style), or a raster one laid over it below the data. Thumbnail: a z5 tile at Nairobi.
export const BASEMAPS: Record<string, { label: string; thumb: string; tiles?: string[]; maxzoom?: number; attribution?: string; labels?: boolean }> = {
  map: { label: "Map", thumb: "" },
  satellite: {
    label: "Satellite", thumb: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/5/16/19",
    tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"], maxzoom: 19,
    attribution: "Imagery © Esri, Maxar, Earthstar Geographics, GIS User Community", labels: true,
  },
  terrain: {
    label: "Terrain", thumb: "https://a.tile.opentopomap.org/5/19/16.png",
    tiles: ["a", "b", "c"].map((s) => `https://${s}.tile.opentopomap.org/{z}/{x}/{y}.png`), maxzoom: 17,
    attribution: '© <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA), SRTM', labels: false,
  },
};
let styleLayers: string[] = []; // the vector basemap's own layers

export function setBasemap(map: MlMap, id: string) {
  for (const k of Object.keys(BASEMAPS)) if (BASEMAPS[k].tiles) map.setLayoutProperty(`base-${k}`, "visibility", k === id ? "visible" : "none");
  map.setLayoutProperty("water", "visibility", BASEMAPS[id].tiles ? "none" : "visible"); // above the data (addLayers): would hide the raster
  const labels = BASEMAPS[id].labels ?? true; // the raster has its own labels: hide the style's
  for (const l of styleLayers) if (map.getLayer(l)?.type === "symbol") map.setLayoutProperty(l, "visibility", labels ? "visible" : "none");
}

export const hexOpacity = (max: number): ExpressionSpecification => ["interpolate", ["linear"], ["zoom"], HEX_FADE[0], max, HEX_FADE[1], 0];

// a point's value of attr; a property the point lacks (no photo check) reads as MISSING[attr]
const prop = (attr: string): ExpressionSpecification => (MISSING[attr] ? ["coalesce", ["get", attr], MISSING[attr]] : ["get", attr]);

export function pointColor(attr: string): ExpressionSpecification {
  const pairs = Object.entries(COLORS[attr]).flat();
  return ["match", prop(attr), ...pairs, "#9ca3af"] as unknown as ExpressionSpecification;
}

export function pointFilter(selected: Record<string, Set<string>>): FilterSpecification {
  return ["all", ...Object.entries(selected).map(
    ([attr, values]) => ["in", prop(attr), ["literal", [...values]]] as ExpressionSpecification,
  )] as FilterSpecification;
}

// paint the active metric on the hexagons (from their properties) and the region layers (from feature-state)
export function paintMetric(map: MlMap, m: Metric, s: string) {
  if (!numeric(m)) return;
  map.setPaintProperty("hex", "fill-color", color(m, expr(m, s)));
  for (const l of ["choro-countries", "choro-adm1"]) map.setPaintProperty(l, "fill-color", color(m, stateValue));
}

const fadeIn: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], HEX_FADE[0] + 0.4, 0, HEX_FADE[1], 1];

export const nativeId = (layer: Layer) => `native-${layer.id}`;

export function addLayers(map: MlMap, catalog: Layer[]) {
  const pm = (f: string) => `pmtiles://${dataUrl(f)}`;
  map.addSource("hex", { type: "vector", url: pm("hex.pmtiles") });
  map.addSource("regions", { type: "vector", url: pm("regions.pmtiles"), promoteId: { countries: "iso", adm1: "iso" } });
  map.addSource("water", { type: "vector", url: pm("water.pmtiles") });
  map.addSource("radius", { type: "geojson", data: { type: "FeatureCollection", features: [] } });

  styleLayers = map.getStyle().layers.map((l) => l.id);
  const below = map.getStyle().layers.find((l) => l.type === "symbol")?.id; // keep basemap labels on top
  for (const [k, b] of Object.entries(BASEMAPS)) {
    if (!b.tiles) continue;
    map.addSource(`base-${k}`, { type: "raster", tiles: b.tiles, tileSize: 256, maxzoom: b.maxzoom, attribution: b.attribution });
    map.addLayer({ id: `base-${k}`, type: "raster", source: `base-${k}`, layout: { visibility: "none" } }, below);
  }
  for (const l of catalog.filter((x) => x.native)) {
    map.addSource(nativeId(l), { type: "raster", url: pm(l.native!.tiles), tileSize: 256 });
    map.addLayer({ id: nativeId(l), type: "raster", source: nativeId(l), layout: { visibility: "none" }, paint: { "raster-opacity": 0.75, "raster-resampling": l.metrics.some((m) => m.categories) ? "nearest" : "linear" } }, below);
  }
  map.addLayer({ id: "hex", type: "fill", source: "hex", "source-layer": "hex", maxzoom: HEX_FADE[1], paint: { "fill-opacity": hexOpacity(0.75) } }, below);
  for (const layer of ["countries", "adm1"]) {
    map.addLayer({ id: `choro-${layer}`, type: "fill", source: "regions", "source-layer": layer, layout: { visibility: "none" }, paint: { "fill-opacity": 0.75 } }, below);
  }
  map.addLayer({ id: "adm1-line", type: "line", source: "regions", "source-layer": "adm1", minzoom: 4, paint: { "line-color": "#64748b", "line-width": 0.6, "line-opacity": 0.6 } }, below);
  map.addLayer({ id: "countries-line", type: "line", source: "regions", "source-layer": "countries", paint: { "line-color": "#334155", "line-width": ["interpolate", ["linear"], ["zoom"], 2, 0.6, 8, 1.6] } }, below);
  // the basemap's sea and lakes over the data: hexagons and regions (with their territorial waters) end at the coast
  map.moveLayer("water", below);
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
  // the water point shown in the right panel
  map.addSource("point-sel", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({ id: "point-sel", type: "circle", source: "point-sel", paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 6, 16, 12], "circle-color": "rgba(0, 0, 0, 0)", "circle-stroke-color": "#ea580c", "circle-stroke-width": 3 } });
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
