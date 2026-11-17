import maplibregl, { type MapGeoJSONFeature, type MapMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Protocol } from "pmtiles";
import { allowed, fmtRange, getter, KINDS, LEVELS, metricOf, numeric, RAMPS, scenarioOf, tick, value, type Layer, type Level } from "./catalog";
import { compute, LIVE_MB, loadRegions, plan, sum, type RegionEntry, type Regions } from "./data";
import { addLayers, BASEMAPS, circle, CHORO, HEX_FADE, hexOpacity, nativeId, paintMetric, pointColor, pointFilter, setBasemap } from "./layers";
import type { Assumptions } from "./model";
import { infraTypes, render, restoreOpen, saveOpen, type Selection, type View } from "./stats";
import { AVAILABILITY, COLORS, colorOf, INFRASTRUCTURE, label } from "./vocab";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const STYLE = "https://tiles.openfreemap.org/styles/positron";
const FILTERS: Record<string, string> = { source: "Source", feature_type: "Feature type", availability: "Availability", jmp_class: "JMP class" };

const state = {
  layer: "hybrid",
  metric: {} as Record<string, string>, // per layer
  scenario: {} as Record<string, string>,
  level: {} as Record<string, Level>,
  opacity: 0.75,
  basemap: "map",
  colorBy: "availability",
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

const map = new maplibregl.Map({ container: "map", style: STYLE, center: [20, 2], zoom: 3, hash: true, attributionControl: { compact: true }, boxZoom: false }); // shift-click selects, not box zoom
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
// compass, shown only while the map is rotated or tilted (ctrl + drag); a click turns it back north and flat
map.addControl(new maplibregl.NavigationControl({ showZoom: false, visualizePitch: true }), "bottom-right");
const northUp = () => document.body.classList.toggle("north-up", Math.abs(map.getBearing()) < 0.1 && map.getPitch() < 0.1);
map.on("rotate", northUp);
map.on("pitch", northUp);
map.on("load", northUp);

let data: Regions;
let rowOf: Map<string, number>; // adm1 id -> region row of the chunk files
let statsSeq = 0;
let liveTimer = 0;

// ---- the active layer
const layerOf = (id = state.layer): Layer => data.meta.layers.find((l) => l.id === id)!;
// the level the active metric is drawn at: the chosen one if the metric is defined there, else the layer's default,
// else the metric's first
function levelOf(l: Layer): Level {
  const m = metricOf(l, state.metric[l.id]), want = state.level[l.id] ?? l.level;
  return allowed(m, want) ? want : allowed(m, l.level) ? l.level : m.levels[0];
}
function view(): View {
  const layer = layerOf();
  const scenarios = Object.fromEntries(data.meta.layers.map((l) => [l.id, scenarioOf(l, state.scenario[l.id])]));
  return { layer, metric: metricOf(layer, state.metric[layer.id]), scenarios, level: selectionLevel(), labels: Object.fromEntries(data.meta.layers.map((l) => [l.id, l.label])) };
}

function buildLayerList() {
  $("layer-list").innerHTML = (Object.keys(KINDS) as (keyof typeof KINDS)[]).map((k) => `<div class="lgroup ${k}">
    <h3>${KINDS[k]}</h3>
    ${data.meta.layers.filter((l) => l.kind === k).map((l) => `
      <label class="lrow"><input type="radio" name="layer" value="${l.id}" ${l.id === state.layer ? "checked" : ""} /> ${l.label}</label>
      <div class="lctl" data-for="${l.id}"></div>`).join("")}</div>`).join("");
  $("layer-list").addEventListener("change", (e) => {
    const t = e.target as HTMLInputElement | HTMLSelectElement;
    if (t.name === "layer") { state.layer = t.value; layerControls(); applyLayer(); updateStats(); }
    else if (t.dataset.k === "metric") { state.metric[state.layer] = t.value; layerControls(); applyLayer(); updateStats(); }
  });
  $("layer-list").addEventListener("input", (e) => {
    const t = e.target as HTMLInputElement;
    if (t.dataset.k !== "opacity") return;
    state.opacity = Number(t.value);
    opacity();
  });
  $("layer-list").addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-k]");
    if (!b) return;
    if (b.dataset.k === "scenario") state.scenario[state.layer] = b.dataset.v!;
    else state.level[state.layer] = b.dataset.v as Level;
    layerControls();
    applyLayer();
    if (b.dataset.k === "scenario") updateStats();
  });
  layerControls();
}

function opacity() {
  map.setPaintProperty("hex", "fill-opacity", hexOpacity(state.opacity));
  for (const l of ["choro-countries", "choro-adm1"]) map.setPaintProperty(l, "fill-opacity", state.opacity);
  for (const l of data.meta.layers.filter((x) => x.native)) map.setPaintProperty(nativeId(l), "raster-opacity", state.opacity);
}

// the card of the active layer: metric, scenario, the levels the metric is defined at, opacity, about, and its own
// settings (.lset[data-layer], kept in #layer-settings while their layer is not active)
function layerControls() {
  const l = layerOf(), m = metricOf(l, state.metric[l.id]), s = scenarioOf(l, state.scenario[l.id]), lv = levelOf(l);
  document.querySelectorAll(".lset").forEach((el) => $("layer-settings").appendChild(el));
  document.querySelectorAll<HTMLElement>(".lctl").forEach((el) => {
    if (el.dataset.for !== l.id) { el.innerHTML = ""; el.hidden = true; return; }
    const seg = (k: string, items: Record<string, string>, on: string) =>
      `<div class="seg small">${Object.entries(items).map(([v, t]) => `<button data-k="${k}" data-v="${v}" class="${v === on ? "on" : ""}">${t}</button>`).join("")}</div>`;
    const levels = Object.fromEntries(m.levels.map((x) => [x, x === "native" ? l.native!.label : LEVELS[x]]));
    const name = (id: string) => data.meta.layers.find((x) => x.id === id)?.label ?? id;
    const origin = l.kind === "model" ? `Combines ${(l.inputs ?? []).map(name).join(", ")}.` : `${[l.source, l.resolution].filter(Boolean).join(", ")}.`;
    el.hidden = false;
    el.innerHTML = `${l.metrics.length > 1 ? `<select data-k="metric" aria-label="Metric">${l.metrics.map((x) => `<option value="${x.id}" ${x.id === m.id ? "selected" : ""}>${x.label}</option>`).join("")}</select>` : `<b class="one">${m.label}</b>`}
      ${l.scenarios ? seg("scenario", l.scenarios, s) : ""}
      ${seg("level", levels, lv)}
      <label class="row">Opacity <input type="range" data-k="opacity" min="0" max="1" step="0.05" value="${state.opacity}" /></label>
      <details class="about" data-key="about"><summary>About</summary><div class="about-body"><p>${origin}</p><p>${l.description}</p>${m.note ? `<p>${m.label}: ${m.note}.</p>` : ""}</div></details>`;
    document.querySelectorAll(`.lset[data-layer="${l.id}"]`).forEach((x) => el.appendChild(x));
    restoreOpen(el);
  });
}

function applyLayer() {
  const v = view(), s = v.scenarios[v.layer.id], lv = levelOf(v.layer);
  paintMetric(map, v.metric, s);
  const shown = lv === "native" ? nativeId(v.layer) : lv === "hex" ? "hex" : `choro-${lv}`;
  for (const id of [...CHORO, ...data.meta.layers.filter((l) => l.native).map(nativeId)]) map.setLayoutProperty(id, "visibility", id === shown ? "visible" : "none");
  if (lv === "adm1" || lv === "countries") {
    const table = lv === "countries" ? data.countries : data.adm1;
    for (const [iso, e] of Object.entries(table)) {
      const x = value(v.metric, s, getter(e));
      map.setFeatureState({ source: "regions", sourceLayer: lv, id: iso }, { v: Number.isFinite(x) ? x : null });
    }
  }
  legend();
}

// ---- point filters
function filterValues(regions: Regions): Record<string, string[]> {
  return { source: regions.meta.sources, feature_type: Object.keys(COLORS.feature_type), availability: AVAILABILITY, jmp_class: Object.keys(COLORS.jmp_class) };
}

function buildFilters(regions: Regions) {
  const box = $("filters");
  for (const [attr, values] of Object.entries(filterValues(regions))) {
    state.filters[attr] = new Set(values);
    const items = values
      .map((v) => `<label class="chip"><input type="checkbox" data-attr="${attr}" value="${v}" checked /><i style="background:${colorOf(attr, v)}"></i>${label(v)}${attr === "feature_type" && INFRASTRUCTURE.has(v) ? " ·i" : ""}</label>`)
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
  const z = map.getZoom(), v = view(), m = v.metric, lv = levelOf(v.layer);
  const parts: string[] = [];
  const sl = v.layer.scenarios?.[v.scenarios[v.layer.id]];
  const head = `<h4>${m.label}${sl && sl !== Object.values(v.layer.scenarios!)[0] ? ` (${sl.toLowerCase()})` : ""}</h4>`;
  if (m.categories) parts.push(head + m.categories.map(([t, c]) => `<div class="li"><i class="sq" style="background:${c}"></i>${t}</div>`).join(""));
  else if (lv === "native") {
    const r = data.meta.population_ramp;
    parts.push(head + `<div class="ramp" style="background:linear-gradient(90deg,${r.map(([, c]) => c).join(",")})"></div><div class="ticks">${r.map(([d]) => `<span>${d >= 1000 ? `${d / 1000}k` : d}</span>`).join("")}</div>`);
  } else if (lv !== "hex" || z < HEX_FADE[1]) {
    parts.push(head + `<div class="ramp" style="background:linear-gradient(90deg,${RAMPS[m.ramp].join(",")})"></div><div class="ticks">${m.stops.map((s) => `<span>${tick(m, s)}</span>`).join("")}</div>`);
  }
  if ($<HTMLInputElement>("lyr-points").checked && z >= HEX_FADE[0]) {
    const items = Object.entries(COLORS[state.colorBy]).filter(([v]) => state.colorBy !== "source" || data.meta.sources.includes(v));
    parts.push(`<h4>Water points: ${label(state.colorBy)}</h4>` + items.map(([v, c]) => `<div class="li"><i class="dot" style="background:${c}"></i>${label(v)}</div>`).join(""));
  }
  $("legend").innerHTML = parts.join("") || "<h4>No layer</h4>";
}

// ---- selection
// sub: the sub-units of the ranking: adm1 of one country, else countries (none for adm1 and radius selections)
type Sel = Selection & { bbox: number[]; regions: number[]; sub?: { level: "countries" | "adm1"; ids: string[] } };
const union = (boxes: number[][]) => [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...boxes.map((b) => b[k])));
const FIELDS = () => [...data.meta.fields, "area_km2"];

function regionSelection(): Sel {
  const table = state.regionLayer === "countries" ? data.countries : data.adm1;
  const ids = [...state.regions].filter((id) => table[id]);
  if (!ids.length) {
    const area_km2 = Object.values(data.countries).reduce((a, c) => a + c.area_km2, 0);
    return { title: `All of ${label(data.meta.area).replace(/^./, (c) => c.toUpperCase())}`, detail: "", prompt: "Click a country to select it, shift-click to add more; admin regions from zoom 5.", stats: { ...data.meta.totals, area_km2 }, bbox: data.meta.bounds, regions: [...rowOf.values()], sub: { level: "countries", ids: Object.keys(data.countries) } };
  }
  const names = ids.map((id) => table[id].name);
  const set = new Set(ids);
  const adm1 = Object.keys(data.adm1).filter((iso) => set.has(state.regionLayer === "countries" ? data.adm1[iso].country! : iso));
  return {
    title: names.length > 3 ? `${names.slice(0, 3).join(", ")} +${names.length - 3}` : names.join(", "),
    detail: ids.length > 3 ? `${ids.length} ${state.regionLayer === "countries" ? "countries" : "admin regions"}` : "",
    stats: sum(ids.map((id) => table[id]), FIELDS()),
    bbox: union(ids.map((id) => table[id].bbox)),
    regions: adm1.map((iso) => rowOf.get(iso)!),
    sub: state.regionLayer === "adm1" ? undefined : ids.length > 1 ? { level: "countries", ids } : { level: "adm1", ids: adm1 },
  };
}

function radiusSelection([lng, lat]: [number, number]): Sel {
  const d = state.radiusKm / 111.19, dl = d / Math.cos((lat * Math.PI) / 180);
  return { title: `${state.radiusKm} km around ${lat.toFixed(3)}, ${lng.toFixed(3)}`, detail: "", stats: {}, bbox: [lng - dl, lat - d, lng + dl, lat + d], regions: [] };
}

// the level of the current selection: whole countries (or the whole area), admin 1 regions, or a circle (cells)
const selectionLevel = (): Level => (state.mode === "radius" ? "hex" : state.regionLayer === "adm1" && state.regions.size ? "adm1" : "countries");

const isDefault = () => JSON.stringify(state.assumptions) === JSON.stringify(data.meta.assumptions);
const LEGACY = /^pop_((within|served)_(ap|inf)|d\d+_(ap|inf))_/; // fields of the nearest-point model (v1)

function ranking(sub: Sel["sub"]): Selection["ranking"] {
  if (!sub) return undefined;
  const table: Record<string, RegionEntry> = sub.level === "adm1" ? data.adm1 : data.countries;
  const note = !isDefault() && state.layer === "legacy" ? "Precomputed with the default assumptions." : undefined;
  return { title: sub.level === "adm1" ? "Admin regions" : "Countries", level: sub.level, rows: sub.ids.map((id) => ({ name: table[id].name, stats: table[id] })), note };
}

// region selections: precomputed (default assumptions), else the nearest-point model (v1) recomputed in the worker
// when the data it needs is small enough; the radius tool: v1 and the point counts computed in the worker
function updateStats() {
  const el = $("stats");
  const seq = ++statsSeq;
  clearTimeout(liveTimer);
  const v = view(), a = state.assumptions;
  const show = (sel: Selection) => { el.classList.remove("loading"); render(el, data.meta, sel, v, a); };
  const center = state.mode === "radius" ? state.center : null;
  const sel = center ? radiusSelection(center) : regionSelection();
  sel.ranking = ranking(sel.sub);
  if (!center && isDefault()) return show(sel);
  const { chunks, mb } = plan(data.meta, sel.bbox, a);
  const size = `${mb.toFixed(mb < 10 ? 1 : 0)} MB of data`;
  if (mb > LIVE_MB) {
    el.classList.remove("loading");
    if (center) el.innerHTML = `<h2>${sel.title}</h2><p class="hint">Too large to compute in the browser (${size}, limit ${LIVE_MB} MB): lower the radius or the assumed radii.</p>`;
    else show({ ...sel, note: `Nearest point (v1) precomputed with the default assumptions: recomputing this selection would need ${size} (limit ${LIVE_MB} MB).` });
    return;
  }
  el.classList.add("loading");
  liveTimer = window.setTimeout(async () => {
    const req = { meta: data.meta, chunks, assumptions: a, scenario: v.scenarios.legacy };
    const reply = await compute(center ? { ...req, circle: [...center, state.radiusKm] } : { ...req, regions: sel.regions });
    if (seq !== statsSeq) return;
    if (!reply.stats) { el.classList.remove("loading"); el.innerHTML = `<p class="error">Could not compute the selection: ${reply.error}</p>`; return; }
    // region selections keep the precomputed fields but those of v1, whose other scenario and urban part are not computed
    const blank = Object.fromEntries(data.meta.fields.filter((f) => LEGACY.test(f)).map((f) => [f, NaN]));
    const how = isDefault() ? "default assumptions" : "your assumptions";
    show({
      ...sel,
      stats: center ? reply.stats : { ...sel.stats, ...blank, ...reply.stats },
      detail: sel.detail,
      note: center
        ? `Radius selections compute the nearest-point model (v1, ${how}) and the point counts in your browser (${size}); the other layers need a region selection.`
        : `Nearest point (v1) computed in your browser with ${how} (${size}).`,
    });
  }, 300);
}

function buildAssumptions() {
  const { meta } = data;
  const defaults = meta.assumptions;
  const rows = [...meta.ap_classes, ...infraTypes(meta).filter((t) => defaults[t])];
  const box = $("assumptions");
  const input = (t: string, k: string, max = "") => `<input type="number" min="0" ${max} step="50" data-t="${t}" data-k="${k}" />`;
  box.innerHTML = `<colgroup><col class="c-name" /><col class="c-on" /><col /><col /></colgroup><tr><th></th><th>on</th><th>m</th><th>people</th></tr>` + rows.map((t) => {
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
    updateStats();
  });
  $("assumptions-reset").onclick = () => { state.assumptions = structuredClone(defaults); sync(); updateStats(); };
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
  modeHint();
  updateStats();
}

function popup(f: MapGeoJSONFeature, e: MapMouseEvent) {
  const p = f.properties as Record<string, string | number | undefined>;
  const id = String(p.feature_id ?? "");
  const osmLink = (x: string) => {
    const o = x.match(/^osm:(node|way|relation)\/(\d+)$/);
    return o ? `<a href="https://www.openstreetmap.org/${o[1]}/${o[2]}" target="_blank" rel="noopener">${x}</a>` : `<code>${x}</code>`;
  };
  const row = (k: string, v: unknown) => (v === undefined || v === "" ? "" : `<tr><th>${k}</th><td>${typeof v === "string" ? label(v) : v}</td></tr>`);
  const members = p.members ? String(p.members).split(";") : [];
  const memberHtml = members.length ? `<div class="members"><b>Merged duplicates (${members.length})</b>${members.map((m) => `<div>${osmLink(m)}</div>`).join("")}</div>` : "";
  const mwater = [id, ...members].filter((m) => m.startsWith("mwater:"));
  const html = `<div class="pop"><h4>${p.name ? String(p.name).replace(/</g, "&lt;") : label(String(p.feature_type))}</h4>
    <div class="pid">${osmLink(id)}</div><table>
    ${row("type", p.feature_type)}${row("source", p.source)}${row("availability", p.availability)}${row("JMP class", p.jmp_class)}
    ${row("potable", p.potable)}${row("observed", p.observed)}${row("capacity (assumed)", p.capacity)}</table>${memberHtml}
    ${mwater.length ? `<div class="vlm muted">Photo check…</div>` : ""}</div>`;
  const pop = new maplibregl.Popup({ maxWidth: "320px" }).setLngLat(e.lngLat).setHTML(html).addTo(map);
  if (mwater.length) vlmFor(mwater).then((hit) => {
    const box = pop.getElement()?.querySelector(".vlm");
    if (box) box.outerHTML = hit ? vlmHtml(hit[0], hit[1], hit[0] !== id) : `<div class="vlm muted">No photo check for this point.</div>`;
  });
}

// VLM photo checks (scripts/vlm_shards.py): vlm/<first 2 chars of the mWater _id>.json, fetched on the first click
type Vlm = {
  img?: string; shows?: string; shows_conf?: number; shows_2nd?: string; shows_2nd_conf?: number; photo_ok?: boolean;
  legit?: boolean; subtype?: string; subtype_ok?: string; confidence?: string; reason?: string; model?: string; checked?: string;
};
const vlmShards = new Map<string, Promise<Record<string, Vlm>>>();
const vlmShard = (key: string) => {
  let s = vlmShards.get(key);
  if (!s) {
    s = fetch(new URL(`vlm/${key}.json`, document.baseURI).href).then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    vlmShards.set(key, s);
  }
  return s;
};
async function vlmFor(ids: string[]): Promise<[string, Vlm] | undefined> {
  for (const fid of ids) {
    const _id = fid.slice("mwater:".length);
    const v = (await vlmShard(_id.slice(0, 2).toLowerCase()))[_id];
    if (v) return [fid, v];
  }
  return undefined;
}
const esc = (s: unknown) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const pct = (x?: number) => (x === undefined ? "" : ` (${Math.round(x * 100)}%)`);
function vlmHtml(fid: string, v: Vlm, viaMember: boolean) {
  const img = v.img && /^[0-9a-f]+$/i.test(v.img) ? `https://api.mwater.co/v3/images/${v.img}` : v.img;
  const sized = (h: number) => (img!.includes("?") ? img! : `${img}?h=${h}`);
  const tr = (k: string, val?: string) => (val ? `<tr><th>${k}</th><td>${val}</td></tr>` : "");
  const verdict = v.legit === undefined ? "" : `<span class="badge ${v.legit ? "ok" : "bad"}">${v.legit ? "legit" : "suspicious"}</span>`;
  return `<div class="vlm"><b>Photo check</b> ${verdict}
    ${img ? `<a href="${esc(sized(1280))}" target="_blank" rel="noopener"><img src="${esc(sized(320))}" alt="mWater photo" loading="lazy"></a>` : ""}
    <table>${tr("shows", v.shows && esc(v.shows) + pct(v.shows_conf))}
    ${tr("2nd guess", v.shows_2nd && v.shows_2nd_conf ? esc(v.shows_2nd) + pct(v.shows_2nd_conf) : undefined)}
    ${tr("valid photo", v.photo_ok === undefined ? undefined : v.photo_ok ? "yes" : "no")}
    ${tr("subtype matches", v.subtype_ok && esc(v.subtype_ok) + (v.subtype ? ` (${esc(v.subtype)})` : ""))}
    ${tr("confidence", v.confidence && esc(v.confidence))}</table>
    ${v.reason ? `<p class="reason">${esc(v.reason)}</p>` : ""}
    <div class="muted">${[v.model?.split("/").pop(), v.checked, viaMember ? fid : ""].filter(Boolean).map((x) => (x === fid ? `via ${esc(x)}` : esc(x))).join(" · ")}</div></div>`;
}

function wireControls() {
  const vis = (layers: string[], on: boolean) => layers.forEach((l) => map.setLayoutProperty(l, "visibility", on ? "visible" : "none"));
  // overlays: each one's settings show only while it is on
  const settings = () => document.querySelectorAll<HTMLElement>(".ovl-settings").forEach((el) => (el.hidden = !$<HTMLInputElement>(el.dataset.for!).checked));
  const toggles: Record<string, string[]> = { "lyr-points": ["points"], "lyr-admin": ["countries-line", "adm1-line"] };
  for (const [id, layers] of Object.entries(toggles)) $<HTMLInputElement>(id).onchange = (e) => { vis(layers, (e.target as HTMLInputElement).checked); settings(); legend(); };
  settings();
  // the Layers button: map type and overlays
  const menu = $("overlays-menu"), btn = $("overlays-btn");
  const open = (on: boolean) => { menu.hidden = !on; btn.setAttribute("aria-expanded", String(on)); };
  btn.onclick = () => open(menu.hidden);
  document.addEventListener("click", (e) => { if (!menu.hidden && !$("overlays").contains(e.target as Node)) open(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") open(false); });
  const thumb = (k: string) => (BASEMAPS[k].thumb ? `background-image:url(${BASEMAPS[k].thumb})` : "");
  $("basemaps").innerHTML = Object.entries(BASEMAPS).map(([k, b]) => `<button data-v="${k}" class="${k === state.basemap ? "on" : ""}"><span class="thumb ${b.thumb ? "" : "vector"}" style="${thumb(k)}"></span>${b.label}</button>`).join("");
  const pickBase = (k: string) => {
    state.basemap = k;
    setBasemap(map, k);
    $("basemaps").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x.dataset.v === k));
    // the button previews the map type one would switch to (as Google Maps does)
    const next = k === "map" ? "satellite" : "map";
    $("overlays-thumb").className = `thumb ${BASEMAPS[next].thumb ? "" : "vector"}`;
    $("overlays-thumb").setAttribute("style", thumb(next));
  };
  $("basemaps").addEventListener("click", (e) => { const b = (e.target as HTMLElement).closest("button"); if (b) pickBase(b.dataset.v!); });
  pickBase(state.basemap);
  // the side panels; the map follows their size
  const side = (k: "left" | "right") => {
    const off = document.body.classList.toggle(`no-${k}`);
    const b = $(`toggle-${k}`);
    b.textContent = (k === "left") === off ? "›" : "‹";
    b.title = `${off ? "Show" : "Hide"} the ${k === "left" ? "layer panel" : "statistics"}`;
    b.setAttribute("aria-label", b.title);
  };
  $("toggle-left").onclick = () => side("left");
  $("toggle-right").onclick = () => side("right");
  if (window.innerWidth < 640) side("left");
  new ResizeObserver(() => map.resize()).observe($("map"));
  $<HTMLSelectElement>("color-by").onchange = (e) => { state.colorBy = (e.target as HTMLSelectElement).value; map.setPaintProperty("points", "circle-color", pointColor(state.colorBy)); legend(); };
  $("mode").addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest("button");
    if (!b) return;
    $("mode").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    state.mode = b.dataset.v as typeof state.mode;
    modeHint();
    select();
  });
  $<HTMLInputElement>("radius").oninput = (e) => {
    state.radiusKm = Number((e.target as HTMLInputElement).value);
    $("radius-km").textContent = `${state.radiusKm} km`;
    select();
  };
  $("clear").onclick = () => { state.regions.clear(); state.center = null; select(); };
}

function modeHint() {
  const region = state.mode === "region", some = region ? state.regions.size > 0 : state.center !== null;
  $("radius-row").hidden = region;
  $("clear").hidden = !some;
}

// drag the inner edge of a panel to resize it (width kept per viewer)
function grips() {
  const root = document.documentElement, key = (side: string) => `water-map:width:${side}`;
  for (const side of ["left", "right"]) {
    try { const w = Number(localStorage.getItem(key(side))); if (w) root.style.setProperty(`--${side[0]}w-open`, `${w}px`); } catch { /* no storage */ }
    const grip = $(`grip-${side}`);
    grip.onpointerdown = (e) => {
      grip.setPointerCapture(e.pointerId);
      document.body.classList.add("resizing");
      let w = 0;
      grip.onpointermove = (ev) => {
        w = Math.round(Math.min(Math.max(side === "left" ? ev.clientX : window.innerWidth - ev.clientX, 220), Math.min(680, window.innerWidth * 0.45)));
        root.style.setProperty(`--${side[0]}w-open`, `${w}px`);
      };
      grip.onpointerup = () => {
        grip.onpointermove = null;
        document.body.classList.remove("resizing");
        if (w) try { localStorage.setItem(key(side), String(w)); } catch { /* no storage */ }
        updateStats(); // charts take the panel's width
      };
    };
  }
}

// the active metric under the cursor: hexagon properties, or the region's precomputed stats
function tooltip(e: MapMouseEvent) {
  const tip = $("tooltip"), v = view(), s = v.scenarios[v.layer.id], lv = levelOf(v.layer);
  if (lv === "native" || !numeric(v.metric)) { tip.hidden = true; return; }
  let stats: Record<string, number> | undefined, name = "";
  if (lv === "hex") {
    const f = map.getZoom() < HEX_FADE[1] - 0.5 ? map.queryRenderedFeatures(e.point, { layers: ["hex"] })[0] : undefined;
    stats = f?.properties as Record<string, number> | undefined;
  } else {
    const f = map.queryRenderedFeatures(e.point, { layers: [`choro-${lv}`] })[0];
    const entry = f && (lv === "countries" ? data.countries : data.adm1)[f.properties.iso as string];
    if (entry) { stats = entry; name = `<b>${entry.name}</b> · `; }
  }
  if (!stats) { tip.hidden = true; return; }
  tip.innerHTML = `${name}${v.metric.label}: <b>${fmtRange(v.metric, s, getter(stats))}</b><br>${Math.round(stats.pop ?? 0).toLocaleString("en")} people`;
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
  if (!meta.layers) throw new Error("regions.json has no layer catalogue: rerun ui_pipeline");
  if (!location.hash) map.fitBounds(meta.bounds, { padding: 20, duration: 0 });
  rowOf = new Map(meta.regions.map((iso, i) => [iso, i]));
  restoreOpen(document);
  document.addEventListener("toggle", saveOpen, true); // toggle does not bubble
  addLayers(map, meta.layers);
  buildLayerList();
  buildFilters(data);
  buildAssumptions();
  wireControls();
  grips();
  modeHint();
  applyLayer();
  applyFilters();
  select();
  map.on("click", onClick);
  map.on("mousemove", tooltip);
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
