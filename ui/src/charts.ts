// Inline SVG charts of the stats panel (width in px of the panel; native <title> tooltips): ladder (coverage) bar,
// distance curve, ranking of sub-regions.
const fmt = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const pc = (v: number) => (Number.isFinite(v) ? `${v.toFixed(v > 0 && v < 10 ? 1 : 0)} %` : "–");
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
export const SERIES = { ap: "#0868ac", inf: "#43a2ca", full: "#f59e0b", out: "#cbd5e1" }; // layers.RAMP blues
const svg = (w: number, h: number, title: string, body: string) =>
  `<svg class="chart" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img"><title>${esc(title)}</title>${body}</svg>`;
const key = (color: string, text: string, line = false) =>
  `<span><i class="${line ? "key-line" : "key"}" style="background:${color}"></i>${text}</span>`;

// a horizontal bar from x0: square at the baseline, 4 px rounded data end
function hbar(x0: number, y: number, w: number, h: number): string {
  const r = Math.min(4, w, h / 2);
  return `M${x0},${y}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${h - 2 * r}a${r},${r} 0 0 1 ${-r},${r}h${r - w}z`;
}

export interface Part { label: string; value: number; color: string; dark: boolean } // dark fill: white label

// one tall segmented bar of the population: parts in order, 2 px gaps, shares inside when they fit
export function coverage(w: number, title: string, parts: Part[], pop: number): string {
  const gaps = 2 * (parts.filter((p) => p.value > 0).length - 1);
  let x = 0;
  const blocks = parts.filter((p) => p.value > 0).map((p) => {
    const bw = ((w - gaps) * p.value) / pop, share = pc((100 * p.value) / pop);
    const out = `<g><title>${esc(p.label)}: ${share} (${fmt.format(p.value)} people)</title><rect x="${x}" y="0" width="${bw}" height="28" rx="4" fill="${p.color}"/>${
      bw >= 40 ? `<text x="${x + 6}" y="18" class="in" fill="${p.dark ? "#fff" : "#0f172a"}">${share}</text>` : ""}</g>`;
    x += bw + 2;
    return out;
  });
  const legend = parts.map((p) => key(p.color, `${esc(p.label)} <b>${pc((100 * p.value) / pop)}</b> <em>${compact.format(p.value)}</em>`)).join("");
  return pop > 0 ? `${svg(w, 28, title, blocks.join(""))}<div class="legend-rows">${legend}</div>` : `<p class="hint">No population.</p>`;
}

export interface Curve { label: string; color: string; perBand: number[] } // population whose nearest lies in each band

// % of the population whose nearest point lies within x (log x at the bands), markers on the x axis
export function distance(w: number, title: string, bands: number[], pop: number, curves: Curve[], marks: number[]): string {
  if (!(pop > 0)) return `<p class="hint">No population.</p>`;
  const h = 160, l = 34, r = 12, t = 14, b = 22;
  const lx = (m: number) => l + ((Math.log(m) - Math.log(bands[0])) / (Math.log(bands[bands.length - 1]) - Math.log(bands[0]))) * (w - l - r);
  const ly = (v: number) => t + (1 - v / 100) * (h - t - b);
  const km = (m: number) => (m >= 1000 ? `${m / 1000} km` : `${m}`), dist = (m: number) => (m >= 1000 ? km(m) : `${m} m`);
  const cum = curves.map((c) => { let s = 0; return c.perBand.map((v) => (s += v) * 100 / pop); });
  const grid = [0, 25, 50, 75, 100].map((v) => `<line x1="${l}" x2="${w - r}" y1="${ly(v)}" y2="${ly(v)}" class="grid"/><text x="${l - 4}" y="${ly(v) + 3}" class="tick" text-anchor="end">${v}%</text>`).join("");
  const ticks = bands.map((m) => `<text x="${lx(m)}" y="${h - 6}" class="tick" text-anchor="middle">${km(m)}</text>`).join("");
  const ms = [...new Set(marks)].filter((m) => m >= bands[0] && m <= bands[bands.length - 1]).sort((x, y) => x - y);
  const mk = ms.map((m) => `<line x1="${lx(m)}" x2="${lx(m)}" y1="${t - 4}" y2="${h - b}" class="mark"/>`).join("") +
    (ms.length ? `<text x="${lx(ms[0]) + 3}" y="${t - 4}" class="tick">radius ${ms.map(dist).join(", ")}</text>` : "");
  const lines = curves.map((c, i) => `<polyline points="${bands.map((m, k) => `${lx(m)},${ly(cum[i][k])}`).join(" ")}" fill="none" stroke="${c.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>` +
    bands.map((m, k) => `<circle cx="${lx(m)}" cy="${ly(cum[i][k])}" r="4" fill="${c.color}" stroke="#fff" stroke-width="2"/>`).join("")).join("");
  const hits = bands.map((m, k) => {
    const x0 = k ? (lx(bands[k - 1]) + lx(m)) / 2 : l, x1 = k < bands.length - 1 ? (lx(m) + lx(bands[k + 1])) / 2 : w - r;
    const tip = curves.map((c, i) => `${c.label} ${pc(cum[i][k])} (${fmt.format((cum[i][k] * pop) / 100)})`).join("; ");
    return `<rect x="${x0}" y="${t}" width="${x1 - x0}" height="${h - t - b}" fill="transparent"><title>within ${dist(m)}: ${tip}</title></rect>`;
  }).join("");
  return svg(w, h, title, grid + ticks + mk + lines + hits) + `<div class="legend-rows">${curves.map((c) => key(c.color, esc(c.label), true)).join("")}</div>`;
}

export interface Row { name: string; value: number; pop: number }

// sub-regions sorted by value (none last), the first `max` of them; bars on 0-100 for shares, else from the lowest
// value or 0 to the highest; format: the value as text
export function ranking(w: number, title: string, rows: Row[], max: number, share: boolean, format: (v: number) => string): string {
  const sorted = [...rows].sort((a, b) => (Number.isFinite(b.value) ? b.value : -Infinity) - (Number.isFinite(a.value) ? a.value : -Infinity)).slice(0, max);
  const vals = sorted.map((r) => r.value).filter(Number.isFinite);
  const lo = share ? 0 : Math.min(0, ...vals), hi = share ? 100 : Math.max(0, ...vals);
  const x = (v: number) => (hi > lo ? (Math.min(Math.max(v, lo), hi) - lo) / (hi - lo) : 0);
  const lw = Math.min(110, w * 0.32), vw = 78, bw = w - lw - vw - 8, rh = 20;
  const body = sorted.map((r, i) => {
    const y = i * rh, name = r.name.length > 16 ? `${r.name.slice(0, 15)}…` : r.name, ok = Number.isFinite(r.value);
    const x0 = lw + bw * x(0), x1 = lw + bw * x(r.value);
    const bar = !ok || x1 === x0 ? "" : x1 > x0 ? `<path d="${hbar(x0, y + 5, x1 - x0, 10)}" fill="${SERIES.ap}"/>` : `<rect x="${x1}" y="${y + 5}" width="${x0 - x1}" height="10" rx="2" fill="#b2182b"/>`;
    return `<g><title>${esc(r.name)}: ${format(r.value)} (${fmt.format(r.pop)} people)</title>
      <rect x="0" y="${y}" width="${w}" height="${rh}" fill="transparent"/>
      <text x="0" y="${y + 14}" class="tick lbl">${esc(name)}</text>
      <rect x="${lw}" y="${y + 5}" width="${bw}" height="10" rx="2" class="track"/>${bar}
      <text x="${w}" y="${y + 14}" class="tick val" text-anchor="end">${format(r.value)} · ${compact.format(r.pop)}</text></g>`;
  }).join("");
  return svg(w, sorted.length * rh, title, body);
}
