// Selection stats: headline numbers, charts (coverage, distance, ranking), collapsible details (more figures, bars by
// source / availability / JMP class / infrastructure type, model), CSV.
import { coverage, distance, ranking, SERIES, type Row } from "./charts";
import type { Meta, Stats } from "./data";
import type { Assumptions } from "./model";
import { AVAILABILITY, colorOf, JMP, label } from "./vocab";
import { fieldNames, infCount } from "./layers";

const fmt = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const pct = (a: number, b: number) => (b > 0 ? `${((100 * a) / b).toFixed(1)} %` : "–");

export interface Selection {
  title: string;
  detail: string;
  stats: Stats;
  note?: string; // how the population figures were obtained
  ranking?: { title: string; rows: Row[]; note?: string }; // sub-regions
}

export const infraTypes = (meta: Meta) => meta.types.filter((t) => !meta.ap_classes.includes(meta.as_class[t] ?? t));
export const enabledInfra = (meta: Meta, a: Assumptions) => infraTypes(meta).filter((t) => a[t]?.on);

function summary(s: Stats, scenario: string, infra: string[]) {
  const f = fieldNames(scenario);
  const nf = scenario !== "all";
  const points = s.n - (nf ? s.n_av_non_functional ?? 0 : 0);
  return {
    points,
    inf: infra.reduce((a, t) => a + infCount(s, scenario, t), 0),
    pop: s.pop,
    within: s[f.within],
    served: s[f.served],
    withinInf: s[f.withinInf],
    servedInf: s[f.servedInf],
    perPoint: points > 0 ? s.pop / points : NaN,
    recent: s.n > 0 ? s.n_recent / s.n : NaN,
  };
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

export function assumptionsText(meta: Meta, a: Assumptions): string {
  const one = (t: string) => `${label(t)} ${fmt.format(a[t].radius)} m / ${fmt.format(a[t].cap)}`;
  const inf = infraTypes(meta).filter((t) => a[t]);
  const off = inf.filter((t) => !a[t].on);
  return `Access points (radius / capacity): ${meta.ap_classes.map(one).join(", ")}; spring boxes count as other.
    Infrastructure (placeholders, not Sphere): ${inf.filter((t) => a[t].on).map(one).join(", ") || "none"}${off.length ? `; off: ${off.map(label).join(", ")}` : ""}.`;
}

export function render(el: HTMLElement, meta: Meta, sel: Selection, scenario: string, a: Assumptions) {
  const s = sel.stats;
  const infra = enabledInfra(meta, a);
  const m = summary(s, scenario, infra);
  const scen = scenario === "all" ? "all kept points" : "excluding non-functional points";
  const w = Math.max(240, el.clientWidth || 320);
  const parts = [
    { label: "Served by access points", value: m.served, color: SERIES.ap, dark: true },
    { label: "Served by infrastructure", value: m.servedInf, color: SERIES.inf, dark: false },
    { label: "Infrastructure in reach, full", value: Math.max(0, m.withinInf - m.servedInf), color: SERIES.full, dark: false },
    { label: "No infrastructure in reach, not served", value: Math.max(0, m.pop - m.served - m.withinInf), color: SERIES.out, dark: false },
  ];
  const perBand = (k: string) => meta.bands.map((b) => s[`pop_d${b}_${k}_${scenario}`]);
  const curves = [
    { label: "nearest access point", color: SERIES.ap, perBand: perBand("ap") },
    { label: "nearest enabled infrastructure", color: SERIES.inf, perBand: perBand("inf") },
  ];
  const rk = sel.ranking;
  const more = rk && rk.rows.length > RANK_MAX;
  const sec = (k: string, title: string, body: string) => `<details data-key="st-${k}"><summary>${title}</summary><div class="inner">${body}</div></details>`;
  el.innerHTML = `
    <h2>${sel.title}</h2>
    <p class="sub">${sel.detail} · ${scen}</p>
    ${sel.note ? `<p class="hint">${sel.note}</p>` : ""}
    <div class="kpis">
      <div><b>${fmt.format(m.pop)}</b><span>population</span></div>
      <div><b>${pct(m.served + m.servedInf, m.pop)}</b><span>est. served in total (${fmt.format(m.served + m.servedInf)})</span></div>
      <div><b>${fmt.format(m.points)}</b><span>access points</span></div>
      <div><b>${fmt.format(m.inf)}</b><span>infrastructure facilities</span></div>
    </div>
    <h3>Population by access</h3>
    ${coverage(w, "Population by access: served by access points, served by infrastructure, infrastructure in reach but full, not served", parts, m.pop)}
    <p class="hint">Each cell first draws on its nearest access point in reach; its unserved rest on the nearest
      infrastructure facility. "Full": a facility is in reach but its capacity is used up. The last part includes
      people near a full access point with no facility in reach.</p>
    ${Number.isFinite(curves[0].perBand[0]) ? `<h3>Distance to the nearest point</h3>
    ${distance(w, "Share of the population whose nearest eligible access point / enabled infrastructure facility lies within a distance", meta.bands, m.pop, curves, meta.ap_classes.map((c) => a[c].radius))}
    <p class="hint">% of the population whose nearest point lies within the distance, whatever its capacity and radius;
      the line marks the access-point radius.</p>` : ""}
    ${rk ? `<h3>${rk.title} by % served</h3>${rk.note ? `<p class="hint">${rk.note}</p>` : ""}
    ${ranking(w, `${rk.title} by % of the population served, with population`, rk.rows, showAll ? Infinity : RANK_MAX)}
    ${more ? `<button id="rank-all" class="link">${showAll ? "Show fewer" : `Show all ${rk.rows.length}`}</button>` : ""}` : ""}
    ${sec("more", "More figures", `<div class="kpis">
      <div><b>${pct(m.within, m.pop)}</b><span>within reach of an access point (${fmt.format(m.within)})</span></div>
      <div><b>${pct(m.served, m.pop)}</b><span>served by access points (${fmt.format(m.served)})</span></div>
      <div><b>${pct(m.withinInf, m.pop)}</b><span>rest within reach of infrastructure (${fmt.format(m.withinInf)})</span></div>
      <div><b>${pct(m.servedInf, m.pop)}</b><span>served by infrastructure (${fmt.format(m.servedInf)})</span></div>
      <div><b>${Number.isFinite(m.perPoint) ? fmt.format(m.perPoint) : "–"}</b><span>people per access point</span></div>
      <div><b>${Number.isFinite(m.recent) ? `${(100 * m.recent).toFixed(0)} %` : "–"}</b><span>observed since ${meta.recent_since.slice(0, 4)}</span></div>
    </div>`)}
    ${sec("points", "Access points by source, availability, JMP class",
      bars("By source", "source", "n_src", meta.sources, s) + bars("By availability", "availability", "n_av", AVAILABILITY, s) + bars("By JMP class", "jmp_class", "n_jmp", JMP, s))}
    ${sec("infra", "Infrastructure by type", bars("Enabled types", "feature_type", "n_inf", infra, Object.fromEntries(infra.map((t) => [`n_inf_${t}`, infCount(s, scenario, t)]))))}
    ${sec("model", "Model and assumptions", `<div class="note">Population: HRSL (Meta/CIESIN) 30 m pixels summed per H3 res-${meta.pop_res} cell
    (~0.1 km²), at the cell centre. Each cell draws on its nearest access point within that point's radius (great
    circle); a point serves at most its capacity, shared in proportion to population. The cell's unserved rest then
    draws the same way on its nearest enabled infrastructure facility: nobody is counted twice. ${assumptionsText(meta, a)}
    Access-point bars count every kept point; infrastructure counts only the enabled types (without non-functional
    ones when excluded); the scenario changes which points can serve. "Observed" = stated survey date on or
    after ${meta.recent_since}.</div>`)}
    <button id="csv" class="btn">Download CSV</button>`;
  restoreOpen(el);
  el.querySelector<HTMLButtonElement>("#csv")!.onclick = () => download(meta, sel, scenario, m, a);
  const all = el.querySelector<HTMLButtonElement>("#rank-all");
  if (all) all.onclick = () => { showAll = !showAll; render(el, meta, sel, scenario, a); };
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

function download(meta: Meta, sel: Selection, scenario: string, m: ReturnType<typeof summary>, a: Assumptions) {
  const share = (v: number) => (m.pop ? v / m.pop : "");
  const rows: [string, string | number][] = [
    ["selection", sel.title], ["detail", sel.detail], ["note", sel.note ?? ""], ["scenario", scenario],
    ["assumptions", assumptionsText(meta, a).replace(/\s+/g, " ")],
    ["access_points_scenario", m.points], ["infrastructure_scenario", m.inf], ["people_per_point", Math.round(m.perPoint) || ""],
    ["share_within_ap", share(m.within)], ["share_served_ap", share(m.served)], ["share_within_inf", share(m.withinInf)],
    ["share_served_inf", share(m.servedInf)], ["share_served_total", share(m.served + m.servedInf)],
    ...meta.fields.filter((f) => Number.isFinite(sel.stats[f])).map((f): [string, number] => [f, Math.round(sel.stats[f])]),
  ];
  const csv = "field,value\n" + rows.map(([k, v]) => `${k},"${String(v).replaceAll('"', '""')}"`).join("\n");
  const el = document.createElement("a");
  el.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  el.download = `water-stats-${sel.title.replace(/[^\w-]+/g, "_").slice(0, 40)}.csv`;
  el.click();
  URL.revokeObjectURL(el.href);
}
