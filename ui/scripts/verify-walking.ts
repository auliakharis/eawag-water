// Focused checks for adjusted Hybrid values, selection statistics and the existing layer UI.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { getter, value, expr, type Layer } from "../src/catalog";
import { walkingStats, type View } from "../src/stats";
import type { Meta } from "../src/data";
// the catalogue: a JSON file of layers given as argument, else the served bundle's meta.layers
const catalog = (process.argv[2] ? JSON.parse(readFileSync(process.argv[2], "utf8"))
  : JSON.parse(readFileSync("public/data/regions.json", "utf8")).meta.layers) as Layer[];
const layer = catalog.find(l => l.id === "walking")!;
const metric = layer.metrics.find(m => m.id === "covered")!;
assert.ok(layer);
const meta = { walking: { model: "hybrid-v2-restricted" } } as Meta;
const view: View = { layer, metric, level: "countries", scenarios: { walking: "main" }, labels: {} };
const stats = { pop_jmp: 100, pop_prem: 40, pop_h_off_main: 30, pop_hw_off_main: 15,
  pop_h_off_upper: 40, pop_hw_off_upper: 20, jmp_pop: 200, jmp_basal: 140, jmp_lim: 20, jmp_lim_pop: 200 };
assert.equal(value(metric, "main", getter(stats)), 55);
assert.ok(Number.isNaN(value(metric, "main", getter({}))));
const country = walkingStats(meta, view, stats);
assert.match(country, /55 %/); assert.match(country, /70 %/); assert.match(country, /140 people/);
assert.match(country, /On premises \(unchanged\)/);
assert.match(country, /Limited service \(lim_t\)/); assert.match(country, /10 %/);
assert.doesNotMatch(country, /HRSL denominator|15 minutes each way|queueing and capacity are not modelled/);
assert.match(walkingStats(meta, { ...view, scenarios: { walking: "upper" } }, stats), /60 %/);
const region = walkingStats(meta, { ...view, level: "adm1" }, stats);
assert.doesNotMatch(region, /140 people/); assert.match(region, /whole countries only/);
assert.equal(walkingStats(meta, { ...view, level: "hex" }, stats), "");
assert.equal(walkingStats({} as Meta, view, stats), "");
assert.match(walkingStats(meta, view, { ...stats, pop_jmp: 0 }), /No comparable Hybrid estimate/);
// Raw integer components remain unchanged. Both coverage ratios stay bounded under display rounding.
const original = { ...metric, num: ["pop_prem", "pop_h_off_{s}"] };
for (let prem = 0; prem <= 16; prem++) for (let off = 0; off <= 16-prem; off++) {
  const rounded = {pop_jmp: 15, pop_prem: prem, pop_h_off_main: off, pop_hw_off_main: off/2};
  const adjusted = value(metric, "main", getter(rounded)), base = value(original, "main", getter(rounded));
  assert.ok(0 <= adjusted && adjusted <= base && base <= 100);
}
assert.match(JSON.stringify(expr(metric,"main")), /"min",100/);
assert.equal(walkingStats(meta, { ...view, layer: { ...layer, id: "hybrid" } }, stats), "");
Object.assign(globalThis, { document: { baseURI: "http://localhost/" }, Worker: class {} });
const { addLayers } = await import("../src/layers");
const sources: Record<string, any> = {}, layers: Record<string, any> = {};
const map = {getStyle: () => ({layers: []}), addSource: (id: string,s: any) => {sources[id]=s;}, addLayer: (l: any) => {layers[l.id]=l;}};
addLayers(map as any, [layer], "hex-walking-hybrid-test.pmtiles");
assert.equal(sources.hex.url, "pmtiles://http://localhost/data/hex-walking-hybrid-test.pmtiles");
assert.equal(sources["walking-coverage"], undefined); assert.equal(layers["walking-hex"], undefined);
assert.ok(layers.hex && layers.points && layers["countries-hit"] && layers["adm1-hit"]);
assert.ok(sources["point-sel"]); // upstream clicked-point highlighting survives
const html = readFileSync("index.html", "utf8");
assert.doesNotMatch(html, /lyr-walking|walking-mode|accessibility-legend/);
console.log("Adjusted Hybrid UI checks passed: bounds, matched scenarios, unchanged prem, regional/JMP comparisons, selectable layer and no overlay.");
