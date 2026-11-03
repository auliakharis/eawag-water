import maplibregl, { type MapGeoJSONFeature, type MapMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Protocol } from "pmtiles";
import { compute, LIVE_MB, loadRegions, plan, sum, type Regions } from "./data";
import { addLayers, circle, fieldNames, hexColor, hexOpacity, HEX_FADE, infCount, METRICS, pointColor, pointFilter, RAMP } from "./layers";
import type { Assumptions } from "./model";
import { enabledInfra, infraTypes, render, restoreOpen, saveOpen, type Selection } from "./stats";
import { AVAILABILITY, COLORS, colorOf, INFRASTRUCTURE, label } from "./vocab";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const STYLE = "https://tiles.openfreemap.org/styles/positron";
const FILTERS: Record<string, string> = { source: "Source", feature_type: "Feature type", availability: "Availability", jmp_class: "JMP class" };

const state = {
  scenario: "excl_nf",
  colorBy: "availability",
  metric: "density",
  mode: "region" as "region" | "radius",
  regions: new Set<string>(),
  regionLayer: "countries" as "countries" | "adm1",
  center: null as [number, number] | null,
  radiusKm: 10,
  filters: {} as Record<string, Set<string>>,
  assumptions: {} as Assumptions,
};
const MAX_RADIUS = { ap: 10000, inf: 20000 }; // m, keeps the data a selection needs bounded

const protocol = new Protocol();
maplibregl.addProtocol("pmtiles", protocol.tile);

const map = new maplibregl.Map({ container: "map", style: STYLE, center: [20, 2], zoom: 3, hash: true, attributionControl: { compact: true } });
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");

let data: Regions;
let rowOf: Map<string, number>; // adm1 id -> region row of the chunk files
let statsSeq = 0;
let liveTimer = 0;

function filterValues(regions: Regions): Record<string, string[]> {
  return {
    source: regions.meta.sources,
    feature_type: Object.keys(COLORS.feature_type),
    availability: AVAILABILITY,
    jmp_class: Object.keys(COLORS.jmp_class),
  };
}

function buildFilters(regions: Regions) {
  const box = $("filters");
  for (const [attr, values] of Object.entries(filterValues(regions))) {
    const shown = values.filter((v) => !(attr === "availability" && v === "non_functional" && state.scenario === "excl_nf"));
    state.filters[attr] = new Set(shown);
    const items = values
      .map((v) => `<label class="chip"><input type="checkbox" data-attr="${attr}" value="${v}" ${shown.includes(v) ? "checked" : ""} /><i style="background:${colorOf(attr, v)}"></i>${label(v)}${attr === "feature_type" && INFRASTRUCTURE.has(v) ? " ·i" : ""}</label>`)
      .join("");
    box.insertAdjacentHTML("beforeend", `<details><summary>${FILTERS[attr]} <span class="count" data-count="${attr}"></span></summary><div class="chips">${items}<button class="link" data-all="${attr}">all / none</button></div></details>`);
  }
  box.addEventListener("change", (e) => {
    const input = e.target as HTMLInputElement;
    const set = state.filters[input.dataset.attr!];
    input.checked ? set.add(input.value) : set.delete(input.value);
    applyFilters();
  });
  box.addEventListener("click", (e) => {
    const attr = (e.target as HTMLElement).dataset.all;
    if (!attr) return;
    const inputs = box.querySelectorAll<HTMLInputElement>(`input[data-attr="${attr}"]`);
    const on = state.filters[attr].size === 0;
    inputs.forEach((i) => { i.checked = on; on ? state.filters[attr].add(i.value) : state.filters[attr].delete(i.value); });
    applyFilters();
  });
}

function applyFilters() {
  map.setFilter("points", pointFilter(state.filters));
  const all = filterValues(data);
  for (const [attr, set] of Object.entries(state.filters)) {
    const el = document.querySelector<HTMLElement>(`[data-count="${attr}"]`);
    if (el) el.textContent = set.size === all[attr].length ? "" : `${set.size}/${all[attr].length}`;
  }
}

function legend() {
  const z = map.getZoom();
  const parts: string[] = [];
  if ($<HTMLInputElement>("lyr-points").checked && z >= HEX_FADE[0]) {
    const items = Object.entries(COLORS[state.colorBy]).filter(([v]) => state.colorBy !== "source" || data.meta.sources.includes(v));
    parts.push(`<h4>Points: ${label(state.colorBy)}</h4>` + items.map(([v, c]) => `<div class="li"><i class="dot" style="background:${c}"></i>${label(v)}</div>`).join(""));
  }
  if ($<HTMLInputElement>("lyr-hex").checked && z < HEX_FADE[1]) {
    const m = METRICS[state.metric];
    const unit = m.unit;
    parts.push(`<h4>${m.label}</h4><div class="ramp" style="background:linear-gradient(90deg,${RAMP.join(",")})"></div><div class="ticks">${m.stops.map((s) => `<span>${s}${unit}</span>`).join("")}</div>`);
  }
  if ($<HTMLInputElement>("lyr-pop").checked) {
    const r = data.meta.population_ramp;
    parts.push(`<h4>Population per km²</h4><div class="ramp" style="background:linear-gradient(90deg,${r.map(([, c]) => c).join(",")})"></div><div class="ticks">${r.map(([d]) => `<span>${d >= 1000 ? `${d / 1000}k` : d}</span>`).join("")}</div>`);
  }
  $("legend").innerHTML = parts.join("") || "<h4>No layer</h4>";
}

function setHexStyle() {
  map.setPaintProperty("hex", "fill-color", hexColor(state.metric, state.scenario, enabledInfra(data.meta, state.assumptions)));
  legend();
}

// sub: the sub-units of the ranking: adm1 of one country, else countries (none for adm1 and radius selections)
type Sel = Selection & { bbox: number[]; regions: number[]; sub?: { level: "countries" | "adm1"; ids: string[] } };
const union = (boxes: number[][]) => [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...boxes.map((b) => b[k])));

function regionSelection(): Sel {
  const table = state.regionLayer === "countries" ? data.countries : data.adm1;
  const ids = [...state.regions].filter((id) => table[id]);
  if (!ids.length) return { title: `All of ${label(data.meta.area)}`, detail: "whole area", stats: data.meta.totals, bbox: data.meta.bounds, regions: [...rowOf.values()], sub: { level: "countries", ids: Object.keys(data.countries) } };
  const names = ids.map((id) => table[id].name);
  const set = new Set(ids);
  const adm1 = Object.keys(data.adm1).filter((iso) => set.has(state.regionLayer === "countries" ? data.adm1[iso].country! : iso));
  return {
    title: names.length > 3 ? `${names.slice(0, 3).join(", ")} +${names.length - 3}` : names.join(", "),
    detail: `${ids.length} ${state.regionLayer === "countries" ? "countr" + (ids.length > 1 ? "ies" : "y") : "admin region" + (ids.length > 1 ? "s" : "")}`,
    stats: sum(ids.map((id) => table[id]), data.meta.fields),
    bbox: union(ids.map((id) => table[id].bbox)),
    regions: adm1.map((iso) => rowOf.get(iso)!),
    sub: state.regionLayer === "adm1" ? undefined : ids.length > 1 ? { level: "countries", ids } : { level: "adm1", ids: adm1 },
  };
}

function radiusSelection([lng, lat]: [number, number]): Sel {
  const d = state.radiusKm / 111.19, dl = d / Math.cos((lat * Math.PI) / 180);
  return { title: `${state.radiusKm} km around ${lat.toFixed(3)}, ${lng.toFixed(3)}`, detail: "", stats: {}, bbox: [lng - dl, lat - d, lng + dl, lat + d], regions: [] };
}

const isDefault = () => JSON.stringify(state.assumptions) === JSON.stringify(data.meta.assumptions);

// the ranking's rows: precomputed (defaults), or sums of the live run per region row (it covers every sub-unit)
function ranking(sub: Sel["sub"], byRegion?: Record<number, [number, number]>): Selection["ranking"] {
  if (!sub) return undefined;
  const f = fieldNames(state.scenario), table = sub.level === "adm1" ? data.adm1 : data.countries;
  const rows = new Map(sub.ids.map((id) => [id, { name: table[id].name, pop: table[id].pop, served: table[id][f.served] + table[id][f.servedInf] }]));
  if (byRegion) {
    rows.forEach((r) => { r.pop = 0; r.served = 0; });
    for (const [row, [pop, served]] of Object.entries(byRegion)) {
      const iso = data.meta.regions[Number(row)], r = rows.get(sub.level === "adm1" ? iso : data.adm1[iso]?.country ?? "");
      if (r) { r.pop += pop; r.served += served; }
    }
  }
  const note = byRegion || isDefault() ? undefined : "Precomputed with the default assumptions.";
  return { title: sub.level === "adm1" ? "Admin regions" : "Countries", rows: [...rows.values()], note };
}

// region selections: precomputed (default assumptions), else recomputed in the worker when the data it needs is small
// enough; the radius tool: always computed in the worker (population cells and points in the circle)
function updateStats() {
  const el = $("stats");
  const seq = ++statsSeq;
  clearTimeout(liveTimer);
  const show = (sel: Selection) => { el.classList.remove("loading"); render(el, data.meta, sel, state.scenario, state.assumptions); };
  const center = state.mode === "radius" ? state.center : null;
  const sel = center ? radiusSelection(center) : regionSelection();
  sel.ranking = ranking(sel.sub);
  if (!center && isDefault()) return show(sel);
  const { chunks, mb } = plan(data.meta, sel.bbox, state.assumptions);
  const size = `${mb.toFixed(mb < 10 ? 1 : 0)} MB of data`;
  if (mb > LIVE_MB) {
    el.classList.remove("loading");
    if (center) el.innerHTML = `<h2>${sel.title}</h2><p class="hint">Too large to compute in the browser (${size}, limit ${LIVE_MB} MB): lower the radius or the assumed radii.</p>`;
    else show({ ...sel, note: `Precomputed with the default assumptions: recomputing this selection would need ${size} (limit ${LIVE_MB} MB). Select fewer or smaller regions to use your assumptions.` });
    return;
  }
  el.classList.add("loading");
  liveTimer = window.setTimeout(async () => {
    const req = { meta: data.meta, chunks, assumptions: state.assumptions, scenario: state.scenario };
    const reply = await compute(center ? { ...req, circle: [...center, state.radiusKm] } : { ...req, regions: sel.regions });
    if (seq !== statsSeq) return;
    if (!reply.stats) { el.classList.remove("loading"); el.innerHTML = `<p class="error">Could not compute the selection: ${reply.error}</p>`; return; }
    // region selections keep the precomputed counts; population fields of the other scenario are not computed
    const blank = Object.fromEntries(data.meta.fields.filter((f) => f.startsWith("pop_")).map((f) => [f, NaN]));
    const how = isDefault() ? "default assumptions" : "your assumptions";
    show({
      ...sel,
      stats: center ? reply.stats : { ...sel.stats, ...blank, ...reply.stats },
      detail: center ? `${fmtInt(reply.stats.cells)} H3 res-${data.meta.pop_res} cells` : sel.detail,
      note: `Computed in your browser with ${how} (${size}).`,
      ranking: ranking(sel.sub, reply.byRegion),
    });
  }, 300);
}

const fmtInt = (v: number) => Math.round(v).toLocaleString("en");

function buildAssumptions() {
  const { meta } = data;
  const defaults = meta.assumptions;
  const rows = [...meta.ap_classes, ...infraTypes(meta).filter((t) => defaults[t])];
  const box = $("assumptions");
  const input = (t: string, k: string, max = "") => `<input type="number" min="0" ${max} step="50" data-t="${t}" data-k="${k}" />`;
  box.innerHTML = `<tr><th></th><th>on</th><th>radius (m)</th><th>capacity</th></tr>` + rows.map((t) => {
    const inf = !meta.ap_classes.includes(t);
    const on = inf ? `<input type="checkbox" data-t="${t}" data-k="on" />` : "";
    return `${t === rows[meta.ap_classes.length] ? `<tr><th colspan="4">Infrastructure</th></tr>` : t === rows[0] ? `<tr><th colspan="4">Access points</th></tr>` : ""}
      <tr><td>${label(t)}</td><td>${on}</td><td>${input(t, "radius", `max="${inf ? MAX_RADIUS.inf : MAX_RADIUS.ap}"`)}</td><td>${input(t, "cap")}</td></tr>`;
  }).join("");
  const inputs = [...box.querySelectorAll<HTMLInputElement>("input")];
  const mark = () => {
    for (const i of inputs) {
      const a = state.assumptions[i.dataset.t!], d = defaults[i.dataset.t!], k = i.dataset.k as "radius" | "cap" | "on";
      i.classList.toggle("changed", a[k] !== d[k]);
    }
    $("assumptions-changed").textContent = isDefault() ? "" : "changed";
  };
  const sync = () => {
    for (const i of inputs) {
      const a = state.assumptions[i.dataset.t!];
      if (i.dataset.k === "on") i.checked = a.on;
      else i.value = String(a[i.dataset.k as "radius" | "cap"]);
    }
    mark();
  };
  box.addEventListener("input", (e) => {
    const i = e.target as HTMLInputElement, a = state.assumptions[i.dataset.t!];
    if (i.dataset.k === "on") a.on = i.checked;
    else {
      const v = Number(i.value);
      if (i.value === "" || !Number.isFinite(v) || v < 0) return;
      a[i.dataset.k as "radius" | "cap"] = i.max ? Math.min(v, Number(i.max)) : v;
    }
    mark();
    if (i.dataset.k === "on") setHexStyle();
    updateStats();
  });
  $("assumptions-reset").onclick = () => { state.assumptions = structuredClone(defaults); sync(); setHexStyle(); updateStats(); };
  $("live-mb").textContent = String(LIVE_MB);
  state.assumptions = structuredClone(defaults);
  sync();
}

function highlight() {
  for (const layer of ["countries", "adm1"]) {
    const ids = state.mode === "region" && layer === state.regionLayer ? [...state.regions] : [];
    const f: maplibregl.FilterSpecification = ["in", ["get", "iso"], ["literal", ids]];
    map.setFilter(`${layer}-sel`, f);
    map.setFilter(`${layer}-sel-line`, f);
  }
  const src = map.getSource<maplibregl.GeoJSONSource>("radius")!;
  src.setData(state.mode === "radius" && state.center ? circle(...state.center, state.radiusKm) : { type: "FeatureCollection", features: [] });
}

function select() {
  highlight();
  updateStats();
}

function popup(f: MapGeoJSONFeature, e: MapMouseEvent) {
  const p = f.properties as Record<string, string | number | undefined>;
  const id = String(p.feature_id ?? "");
  const osm = id.match(/^osm:(node|way|relation)\/(\d+)$/);
  const link = osm ? `<a href="https://www.openstreetmap.org/${osm[1]}/${osm[2]}" target="_blank" rel="noopener">${id}</a>` : `<code>${id}</code>`;
  const row = (k: string, v: unknown) => (v === undefined || v === "" ? "" : `<tr><th>${k}</th><td>${typeof v === "string" ? label(v) : v}</td></tr>`);
  const members = p.members ? String(p.members).split(";") : [];
  const memberHtml = members.length
    ? `<div class="members"><b>Merged duplicates (${members.length})</b>${members.map((m) => {
        const o = m.match(/^osm:(node|way|relation)\/(\d+)$/);
        return `<div>${o ? `<a href="https://www.openstreetmap.org/${o[1]}/${o[2]}" target="_blank" rel="noopener">${m}</a>` : `<code>${m}</code>`}</div>`;
      }).join("")}</div>`
    : "";
  const html = `<div class="pop"><h4>${p.name ? String(p.name).replace(/</g, "&lt;") : label(String(p.feature_type))}</h4>
    <div class="pid">${link}</div><table>
    ${row("type", p.feature_type)}${row("source", p.source)}${row("availability", p.availability)}${row("JMP class", p.jmp_class)}
    ${row("potable", p.potable)}${row("observed", p.observed)}${row("capacity (assumed)", p.capacity)}</table>${memberHtml}</div>`;
  new maplibregl.Popup({ maxWidth: "320px" }).setLngLat(e.lngLat).setHTML(html).addTo(map);
}

function wireControls() {
  const vis = (layers: string[], on: boolean) => layers.forEach((l) => map.setLayoutProperty(l, "visibility", on ? "visible" : "none"));
  const toggles: Record<string, string[]> = {
    "lyr-points": ["points"], "lyr-hex": ["hex"], "lyr-pop": ["population"], "lyr-admin": ["countries-line", "adm1-line"],
  };
  for (const [id, layers] of Object.entries(toggles)) $<HTMLInputElement>(id).onchange = (e) => { vis(layers, (e.target as HTMLInputElement).checked); legend(); };
  $<HTMLInputElement>("pop-opacity").oninput = (e) => map.setPaintProperty("population", "raster-opacity", Number((e.target as HTMLInputElement).value));
  $<HTMLInputElement>("hex-opacity").oninput = (e) => map.setPaintProperty("hex", "fill-opacity", hexOpacity(Number((e.target as HTMLInputElement).value)));
  $<HTMLSelectElement>("color-by").onchange = (e) => { state.colorBy = (e.target as HTMLSelectElement).value; map.setPaintProperty("points", "circle-color", pointColor(state.colorBy)); legend(); };
  $<HTMLSelectElement>("hex-metric").onchange = (e) => { state.metric = (e.target as HTMLSelectElement).value; setHexStyle(); };
  const seg = (id: string, onPick: (v: string) => void) => {
    $(id).addEventListener("click", (e) => {
      const b = (e.target as HTMLElement).closest("button");
      if (!b) return;
      $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      onPick(b.dataset.v!);
    });
  };
  seg("scenario", (v) => {
    state.scenario = v;
    const nf = document.querySelector<HTMLInputElement>('input[data-attr="availability"][value="non_functional"]')!;
    nf.checked = v === "all"; // the points follow the scenario
    nf.dispatchEvent(new Event("change", { bubbles: true }));
    setHexStyle();
    updateStats();
  });
  seg("mode", (v) => { state.mode = v as typeof state.mode; modeHint(); select(); });
  $<HTMLInputElement>("radius").oninput = (e) => {
    state.radiusKm = Number((e.target as HTMLInputElement).value);
    $("radius-km").textContent = `${state.radiusKm} km`;
    select();
  };
  $("clear").onclick = () => { state.regions.clear(); state.center = null; select(); };
  $("toggle").onclick = () => document.body.classList.toggle("collapsed");
}

function modeHint() {
  $("radius-row").hidden = state.mode !== "radius";
  $("mode-hint").textContent = state.mode === "region"
    ? "Click a country (adm1 regions from zoom 5); shift-click adds to the selection."
    : "Click the map to set the centre; stats are computed in your browser from the population cells whose centre lies in the circle and the points in it.";
}

function hexTooltip(e: MapMouseEvent) {
  const tip = $("tooltip");
  const f = map.getZoom() < HEX_FADE[1] - 0.5 && $<HTMLInputElement>("lyr-hex").checked ? map.queryRenderedFeatures(e.point, { layers: ["hex"] })[0] : undefined;
  if (!f) { tip.hidden = true; return; }
  const p = f.properties as Record<string, number>;
  const all = state.scenario === "all";
  const n = (p.n ?? 0) - (all ? 0 : p.n_av_non_functional ?? 0);
  const inf = enabledInfra(data.meta, state.assumptions).reduce((a, t) => a + infCount(p, state.scenario, t), 0);
  const fn = fieldNames(state.scenario);
  const pop = p.pop ?? 0;
  const pc = (v: number) => (pop > 0 ? `${((100 * v) / pop).toFixed(0)} %` : "–");
  const [served, servedInf] = [p[fn.served] ?? 0, p[fn.servedInf] ?? 0];
  tip.innerHTML = `<b>${n.toLocaleString("en")}</b> access points · <b>${inf.toLocaleString("en")}</b> infrastructure · <b>${Math.round(pop).toLocaleString("en")}</b> people<br>
    within reach of an access point ${pc(p[fn.within] ?? 0)} · served ${pc(served + servedInf)} (access points ${pc(served)}, infrastructure ${pc(servedInf)})`;
  tip.style.left = `${e.originalEvent.clientX + 12}px`;
  tip.style.top = `${e.originalEvent.clientY + 12}px`;
  tip.hidden = false;
}

function onClick(e: MapMouseEvent) {
  const pts = map.getLayoutProperty("points", "visibility") !== "none" && map.getZoom() >= HEX_FADE[0] + 0.5
    ? map.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: ["points"] })
    : [];
  if (pts.length) return popup(pts[0], e);
  if (state.mode === "radius") {
    state.center = [e.lngLat.lng, e.lngLat.lat];
    return select();
  }
  const layer = map.getZoom() >= 5 ? "adm1" : "countries";
  const f = map.queryRenderedFeatures(e.point, { layers: [`${layer}-hit`] })[0];
  if (layer !== state.regionLayer) { state.regions.clear(); state.regionLayer = layer; }
  const id = f?.properties?.iso as string | undefined;
  if (!e.originalEvent.shiftKey) {
    const only = id !== undefined && state.regions.size === 1 && state.regions.has(id);
    state.regions.clear();
    if (id && !only) state.regions.add(id);
  } else if (id) {
    state.regions.has(id) ? state.regions.delete(id) : state.regions.add(id);
  }
  select();
}

async function start() {
  const [regions] = await Promise.all([loadRegions(), map.once("load")]);
  data = regions;
  const { meta } = data;
  $("subtitle").textContent = `${label(meta.area)} · ${meta.totals.n.toLocaleString("en")} access points · built ${meta.generated}`;
  if (!location.hash) map.fitBounds(meta.bounds, { padding: 20, duration: 0 });
  rowOf = new Map(meta.regions.map((iso, i) => [iso, i]));
  restoreOpen(document);
  document.addEventListener("toggle", saveOpen, true); // toggle does not bubble
  addLayers(map);
  buildFilters(data);
  buildAssumptions();
  wireControls();
  modeHint();
  setHexStyle();
  applyFilters();
  select();
  map.on("click", onClick);
  map.on("mousemove", hexTooltip);
  map.on("mouseout", () => ($("tooltip").hidden = true));
  map.on("zoomend", legend);
  for (const l of ["points", "countries-hit", "adm1-hit"]) {
    map.on("mouseenter", l, () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", l, () => (map.getCanvas().style.cursor = ""));
  }
}

start().catch((err) => {
  $("stats").innerHTML = `<p class="error">Could not load the data: ${err}. Is <code>data/</code> (ui_pipeline output) next to index.html?</p>`;
  console.error(err);
});
