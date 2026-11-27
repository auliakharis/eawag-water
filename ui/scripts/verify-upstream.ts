// Capture unchanged upstream render/model interfaces for comparison with the upstream commit.
// Bundled with esbuild; arguments: default catalogue JSON, existing regions.json, output snapshot JSON.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
Object.assign(globalThis, { document: { baseURI: "http://localhost/" }, Worker: class {} });
const { value, expr, getter, metricOf, scenarioOf } = await import("../src/catalog");
const { render } = await import("../src/stats");
const { addLayers } = await import("../src/layers");
const { pointHtml } = await import("../src/point");
const { checksOf, model } = await import("../src/vlm");
const layers = JSON.parse(readFileSync(process.argv[2], "utf8"));
const doc = JSON.parse(readFileSync(process.argv[3], "utf8"));
const meta = { ...doc.meta, layers }; delete meta.walking;
const stats = doc.countries.KE;
const scenarios = Object.fromEntries(layers.map((l: any) => [l.id, scenarioOf(l)]));
const controls: Record<string, any> = {};
const el = { clientWidth: 320, innerHTML: "", querySelectorAll: () => [], querySelector: (id: string) => controls[id] ??= {} };
const rendered: Record<string, string> = {};
for (const layer of layers) {
  render(el as any, meta, { title: "Kenya", stats }, { layer, metric: metricOf(layer), level: "countries", scenarios, labels: {} }, meta.assumptions);
  // Whitespace between tags has no rendered effect.
  rendered[layer.id] = el.innerHTML.replace(/>\s+</g, "><").trim();
  assert.equal(typeof controls["#csv"].onclick, "function");
}
const sources: Record<string, any> = {}, mapLayers: Record<string, any> = {};
addLayers({getStyle: () => ({layers: []}), addSource: (id: string, s: any) => {sources[id]=s;}, addLayer: (l: any) => {mapLayers[l.id]=l;}} as any, layers);
assert.ok(sources["point-sel"] && mapLayers["countries-hit"] && mapLayers["adm1-hit"]);
const check = {id:"mwater:fixture", photo:"https://example.invalid/photo.jpg", shows:"handpump", shows_pct:95, photo_ok:true};
const point = pointHtml({feature_id:check.id, feature_type:"water_well", photo_refined:"feature_type", source:"mwater"},[36.82,-1.3],"Kenya",[check],"fixture-model");
assert.match(point,/point-back/); assert.match(point,/filled from photo/); assert.match(point,/handpump/);
let requests = 0;
Object.assign(globalThis, { fetch: async (url: string) => { requests++; return { ok:true, json:async () => url.endsWith("meta.json") ? {shards:1,models:["fixture-model"],checked:[]} : { [check.id]:[check] } }; } });
assert.deepEqual(await checksOf(check.id),[check]);
assert.deepEqual(await checksOf(check.id),[check]);
assert.equal(requests,2); assert.equal(await model(),"fixture-model");
const metrics = layers.flatMap((l:any) => l.metrics.filter((m:any) => !m.categories).map((m:any) => [l.id,m.id,value(m,scenarios[l.id],getter(stats)),expr(m,scenarios[l.id])]));
writeFileSync(process.argv[4], JSON.stringify({rendered,sources,mapLayers,point,metrics}));
console.log("Upstream UI snapshot passed: panel renders, CSV handler, map/selection layers, photo rendering and lazy VLM cache.");
