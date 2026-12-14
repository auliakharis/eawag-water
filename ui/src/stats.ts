// Selection stats: the active layer's value, the access estimates compared (models and JMP data, each only at the levels
// it is defined), the active layer's ladder, distance curve (nearest point v1), ranking of sub-regions by the active
// metric, collapsible details (mapped points, method), CSV.
import { coverage, distance, ranking, SERIES } from "./charts";
import { allowed, fmt as fmtMetric, fmtRange, getter, metricOf, numeric, scenarioName, scenarioOf, sum, value, type Layer, type Level, type Metric } from "./catalog";
import type { Meta, Stats } from "./data";
import type { Assumptions } from "./model";
import { AVAILABILITY, colorOf, INFRASTRUCTURE, JMP, label } from "./vocab";

const fmt = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const pct = (a: number, b: number) => (b > 0 && Number.isFinite(a) ? `${((100 * a) / b).toFixed(0)} %` : "–");

export interface Selection {
  title: string;
  detail: string;
  stats: Stats;
  note?: string; // how the figures were obtained
  prompt?: string; // what to do (nothing selected)
  ranking?: { title: string; level: Level; rows: { name: string; stats: Stats }[]; note?: string }; // sub-regions
}
// the active layer and metric, the chosen scenario of every layer, the selection's level (whole countries, admin 1,
// cells of a circle), layer labels
export interface View { layer: Layer; metric: Metric; scenarios: Record<string, string>; level: Level; labels: Record<string, string> }
const WHY: Partial<Record<Level, string>> = { adm1: "select whole countries", hex: "select whole countries" };

const scen = (v: View, l: Layer) => scenarioOf(l, v.scenarios[l.id]);
const scenLabel = (l: Layer, s: string) => (l.scenarios ? l.scenarios[s] : "");

// one row per compared layer: its metric if defined at the selection's level, else its finer one (compare_fine), else
// "–"; JMP also its own urban / rural (national definitions)
function compareTable(meta: Meta, v: View, s: Stats): string {
  const rows = meta.layers.filter((l) => l.compare).map((l) => {
    const sc = scen(v, l);
    const main = metricOf(l, l.compare), fine = l.compare_fine ? metricOf(l, l.compare_fine) : undefined;
    const m = allowed(main, v.level) ? main : fine && allowed(fine, v.level) ? fine : undefined;
    const name = m && m !== main ? `${l.label}, ${m.label.toLowerCase()}` : l.label;
    const row = (label: string, x: string, cls = "") => `<tr class="${cls}"><th>${label}</th><td>${x}</td></tr>`;
    const out = [row(name, m ? fmtRange(m, sc, getter(s)) : "–", l.id === v.layer.id ? "on" : "")];
    if (l.kind === "data" && m) for (const [k, t] of [["_u", "urban"], ["_r", "rural"]]) out.push(row(t, fmtMetric(m, value(m, sc, getter(s, k))), "part"));
    return out.join("");
  }).join("");
  return `<table class="cmp">${rows}</table>`;
}

function ladder(v: View, s: Stats, w: number): string {
  const parts = v.layer.ladder?.filter((p) => p.levels.includes(v.level));
  if (!parts?.length) return "";
  const sc = scen(v, v.layer), get = getter(s);
  const values = parts.map((p, i) => ({ label: p.label, color: p.color, value: Math.max(0, sum(p.terms, sc, get)), dark: i === 0 }));
  const total = values.reduce((a, p) => a + p.value, 0);
  if (!Number.isFinite(total)) return "";
  const whole = parts.length === v.layer.ladder!.length;
  const title = v.layer.ladder_title ?? (whole ? "Population by service level" : "People without water on premises");
  return `<h3>${title} · ${v.layer.label}</h3>${coverage(w, `${v.layer.label}: ${title.toLowerCase()}`, values, total)}`;
}

function bars(title: string, attr: string, prefix: string, values: string[], s: Stats): string {
  const total = values.reduce((a, v) => a + (s[`${prefix}_${v}`] ?? 0), 0);
  const rows = values
    .map((v) => {
      const n = s[`${prefix}_${v}`] ?? 0;
      const w = total > 0 ? (100 * n) / total : 0;
      return `<div class="bar"><span class="bl">${label(v)}</span><span class="bt"><i style="width:${w}%;background:${colorOf(attr, v)}"></i></span><span class="bn">${fmt.format(n)}</span></div>`;
    })
    .join("");
  return `<h3>${title}</h3>${rows}`;
}

// the walking-adjusted hybrid next to the hybrid and, for whole countries, JMP's at least basic and limited service
// (improved, but more than 30 minutes round trip); region selections only (precomputed)
export function walkingStats(meta: Meta, v: View, s: Stats): string {
  if (v.layer.id !== "walking" || !meta.walking || !["countries", "adm1"].includes(v.level)) return "";
  const total = s.pop_jmp;
  if (!(total > 0)) return '<h3>Walking-adjusted Hybrid</h3><p class="callout">No comparable Hybrid estimate for this selection.</p>';
  const scenario = v.scenarios.walking || "main";
  const row = (title: string, n: number, den = total) => `<tr><th>${title}</th><td>${pct(Math.min(n, den), den)}<br><span class="rng">${fmt.format(n)} people</span></td></tr>`;
  return `<h3>Walking-adjusted Hybrid</h3><table class="cmp">
    ${row("Adjusted coverage", s.pop_prem + s[`pop_hw_off_${scenario}`])}
    ${row("Original Hybrid coverage", s.pop_prem + s[`pop_h_off_${scenario}`])}
    ${row("On premises (unchanged)", s.pop_prem)}</table>
    ${v.level === "countries" && s.jmp_pop > 0 ? `<h3>JMP 2025 · country estimates</h3><table class="cmp">
      ${row("At least basic", s.jmp_basal, s.jmp_pop)}
      ${s.jmp_lim_pop > 0 ? row("Limited service (over 30 min)", s.jmp_lim, s.jmp_lim_pop) : ""}</table>`
      : '<p class="detail">JMP comparisons are available for whole countries only.</p>'}`;
}

export function assumptionsText(meta: Meta, a: Assumptions): string {
  const one = (t: string) => `${label(t)} ${fmt.format(a[t].radius)} m / ${fmt.format(a[t].cap)}`;
  const inf = infraTypes(meta).filter((t) => a[t]);
  const off = inf.filter((t) => !a[t].on);
  return `Access points (radius / capacity): ${meta.ap_classes.map(one).join(", ")}; spring boxes count as other.
    Infrastructure (placeholders, not Sphere): ${inf.filter((t) => a[t].on).map(one).join(", ") || "none"}${off.length ? `; off: ${off.map(label).join(", ")}` : ""}.`;
}

export const infraTypes = (meta: Meta) => meta.types.filter((t) => !meta.ap_classes.includes(meta.as_class[t] ?? t));

function method(meta: Meta, v: View, a: Assumptions, s: Stats): string {
  const l = v.layer, h = meta.hybrid;
  let extra = "";
  if (l.id === "hybrid") {
    const reach = Object.entries(h.reach_m).map(([s, r]) => `${scenLabel(l, s).toLowerCase()} ${fmt.format(r)} m`).join(", ");
    const ds = h.downscaling, bands = ds.by_density.map(([e, x], i) => `${i ? `${fmt.format(ds.by_density[i - 1][0]!)}${e ? `–${fmt.format(e)}` : "+"}` : `<${e}`}: ${x ?? "–"} %`).join(", ");
    extra = `On premises: JMP's national share along 1 km population density, logistic with steepness ${ds.b.toFixed(2)} per tenfold
      density (range ${ds.b_lo.toFixed(2)}–${ds.b_hi.toFixed(2)}: fits within ${ds.tolerance}× the best); it reproduces JMP's urban and rural
      shares with an error of ${ds.rmse_pp} pp (a flat national share: ${ds.rmse_flat_pp} pp). On premises by density (people/km²): ${bands}.
      Walk of a 30-minute round trip as a straight line: ${reach}. Capacity (Sphere): ${Object.entries(h.capacity).map(([c, n]) => `${label(c)} ${n}`).join(", ")} people,
      times the probability of being functional and improved (stated, else estimated per country and class with
      ${h.shrink} pseudo-records of shrinkage). Floating catchments with Gaussian decay; ${h.rounds} allocation rounds.`;
  } else if (l.id === "legacy") extra = assumptionsText(meta, a);
  else if (l.id === "jmp") extra = `File: ${meta.jmp_source.file}. No estimate: ${meta.jmp_source.missing.join(", ") || "none"}; no urban / rural split: ${meta.jmp_source.total_only.join(", ") || "none"}.`;
  const what = l.kind === "model"
    ? `<b>Model</b> combining ${(l.inputs ?? []).map((i) => v.labels[i] ?? i).join(", ")}.`
    : `<b>Data</b>: ${[l.source, l.resolution].filter(Boolean).join(", ")}.`;
  return `<div class="prose"><p><b>${l.label}.</b> ${what} ${l.description} ${extra}</p>${v.metric.note ? `<p>${v.metric.label}: ${v.metric.note}.</p>` : ""}
    <p>Access to drinking water: at least basic (hybrid, JMP) or served (v1). The hybrid's on-premises part and JMP are
      national figures, so below country level the hybrid shows its point-based part and JMP nothing; JMP's urban /
      rural follow each country's own definitions. Population: HRSL ${fmt.format(s.pop)}${s.pop_ghs > 0 ? `, GHS-POP ${fmt.format(s.pop_ghs)}` : ""}${s.jmp_pop > 0 ? `, JMP ${fmt.format(s.jmp_pop)}` : ""}.
      ${l.id === "legacy" ? "Distance curve: share of the population whose nearest point lies within the distance, whatever its capacity and radius; the line marks the access-point radius." : ""}
      Every figure is a ratio of sums over its units (population-weighted), never an average of rates.</p></div>`;
}

export function render(el: HTMLElement, meta: Meta, sel: Selection, v: View, a: Assumptions) {
  const s = sel.stats, w = Math.max(240, el.clientWidth || 320), sc = scen(v, v.layer);
  const here = numeric(v.metric) && allowed(v.metric, v.level);
  const main = here ? fmtRange(v.metric, sc, getter(s)) : "–";
  const why = !numeric(v.metric) ? "" : here ? "" : `A national figure: ${WHY[v.level] ?? ""} to see it.`;
  const legacy = meta.layers.find((l) => l.id === "legacy")!, ls = scen(v, legacy);
  const perBand = (k: string) => meta.bands.map((b) => s[`pop_d${b}_${k}_${ls}`]);
  const curves = [
    { label: "nearest access point", color: SERIES.ap, perBand: perBand("ap") },
    { label: "nearest enabled infrastructure", color: SERIES.inf, perBand: perBand("inf") },
  ];
  const rk = sel.ranking;
  const share = v.metric.unit === "%";
  const rows = rk && numeric(v.metric) && allowed(v.metric, rk.level) ? rk.rows.map((r) => ({ name: r.name, pop: r.stats.pop ?? 0, value: value(v.metric, sc, getter(r.stats)) })) : undefined;
  const more = rows && rows.length > RANK_MAX;
  const sec = (k: string, title: string, body: string) => `<details data-key="st-${k}"><summary>${title}</summary><div class="inner">${body}</div></details>`;
  const infra = infraTypes(meta).filter((t) => INFRASTRUCTURE.has(t));
  el.innerHTML = `
    <h2>${sel.title}</h2>
    ${sel.detail ? `<p class="detail">${sel.detail}</p>` : ""}
    ${sel.prompt ? `<p class="prompt">${sel.prompt}</p>` : ""}
    ${sel.note ? `<p class="callout">${sel.note}</p>` : ""}
    <div class="figures">
      ${numeric(v.metric) ? `<div class="lead"><b>${main}</b><span>${v.metric.label}${scenarioName(v.layer, v.metric, v.scenarios[v.layer.id])}</span></div>` : ""}
      <div><b>${compact.format(s.pop)}</b><span>people</span></div>
    </div>
    ${why ? `<p class="callout">${why}</p>` : ""}
    <h3>Access to drinking water</h3>
    ${compareTable(meta, v, s)}
    ${walkingStats(meta, v, s)}
    ${ladder(v, s, w)}
    ${v.layer.id === "legacy" && Number.isFinite(curves[0].perBand[0]) ? `<h3>Distance to the nearest point</h3>
    ${distance(w, "Share of the population whose nearest eligible access point / enabled infrastructure facility lies within a distance", meta.bands, s.pop, curves, meta.ap_classes.map((c) => a[c].radius))}` : ""}
    ${rk && rows ? `<h3>${rk.title} by ${v.metric.label.toLowerCase()}</h3>${rk.note ? `<p class="callout">${rk.note}</p>` : ""}
    ${ranking(w, `${rk.title} by ${v.metric.label}`, rows, showAll ? Infinity : RANK_MAX, share, (x) => fmtMetric(v.metric, x))}
    ${more ? `<button id="rank-all" class="link">${showAll ? "Show fewer" : `Show all ${rows.length}`}</button>` : ""}` : ""}
    ${sec("points", "Mapped water points", `<div class="figures four">
      <div><b>${compact.format(s.n ?? 0)}</b><span>access points</span></div>
      <div><b>${compact.format(s.n_av_non_functional ?? 0)}</b><span>non-functional</span></div>
      <div><b>${compact.format(s.n_inf_ok_all ?? 0)}</b><span>infrastructure</span></div>
      <div><b>${pct(s.n_recent, s.n)}</b><span>seen since ${meta.recent_since.slice(0, 4)}</span></div>
    </div>` + bars("By source", "source", "n_src", meta.sources, s) + bars("By availability", "availability", "n_av", AVAILABILITY, s)
      + bars("By JMP class", "jmp_class", "n_jmp", JMP, s) + bars("Infrastructure by type", "feature_type", "n_inf", infra, s))}
    ${sec("method", "Method and sources", method(meta, v, a, s))}
    <button id="csv" class="btn">Download CSV</button>`;
  restoreOpen(el);
  el.querySelector<HTMLButtonElement>("#csv")!.onclick = () => download(meta, sel, a);
  const all = el.querySelector<HTMLButtonElement>("#rank-all");
  if (all) all.onclick = () => { showAll = !showAll; render(el, meta, sel, v, a); };
}

const RANK_MAX = 25;
let showAll = false;

// open state of the <details data-key> per viewer (localStorage, optional)
const OPEN = "water-map:open:";
export function restoreOpen(root: ParentNode) {
  root.querySelectorAll<HTMLDetailsElement>("details[data-key]").forEach((d) => {
    try { const v = localStorage.getItem(OPEN + d.dataset.key); if (v !== null) d.open = v === "1"; } catch { /* no storage */ }
  });
}
export function saveOpen(e: Event) {
  const d = e.target as HTMLDetailsElement;
  if (d.dataset?.key) try { localStorage.setItem(OPEN + d.dataset.key, d.open ? "1" : "0"); } catch { /* no storage */ }
}

// every metric of every layer and scenario (total, urban, rural), then the raw fields
function download(meta: Meta, sel: Selection, a: Assumptions) {
  const rows: [string, string | number][] = [["selection", sel.title], ["detail", sel.detail], ["note", sel.note ?? ""],
    ["assumptions_v1", assumptionsText(meta, a).replace(/\s+/g, " ")]];
  for (const l of meta.layers) {
    for (const sc of Object.keys(l.scenarios ?? { "": "" })) {
      for (const m of l.metrics) {
        for (const part of l.kind === "data" ? ["", "_u", "_r"] : [""]) {
          const x = value(m, sc, getter(sel.stats, part));
          if (Number.isFinite(x)) rows.push([[l.id, m.id, sc, part.slice(1)].filter(Boolean).join("."), Math.round(x * 100) / 100]);
        }
      }
    }
  }
  rows.push(...meta.fields.filter((f) => Number.isFinite(sel.stats[f])).map((f): [string, number] => [f, Math.round(sel.stats[f])]));
  const csv = "field,value\n" + rows.map(([k, x]) => `${k},"${String(x).replaceAll('"', '""')}"`).join("\n");
  const el = document.createElement("a");
  el.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  el.download = `water-stats-${sel.title.replace(/[^\w-]+/g, "_").slice(0, 40)}.csv`;
  el.click();
  URL.revokeObjectURL(el.href);
}
