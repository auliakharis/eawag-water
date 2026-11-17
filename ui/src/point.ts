// The right panel's point view: a clicked water point's attributes, its photo checks (vlm.ts) and the records merged
// into it. It takes the place of the selection's statistics until closed (back button, Esc, a click on the map).
import { checksHtml, type Check } from "./vlm";
import { label } from "./vocab";

export type Props = Record<string, string | number | undefined>;
const FILLED: Record<string, string> = { feature_type: "type", jmp_class: "JMP class" }; // photo_refined columns shown

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function idLink(x: string): string {
  const o = x.match(/^osm:(node|way|relation)\/(\d+)$/);
  return o ? `<a href="https://www.openstreetmap.org/${o[1]}/${o[2]}" target="_blank" rel="noopener">${esc(x)}</a>` : `<code>${esc(x)}</code>`;
}

/** The view; `checks` undefined: still loading. */
export function pointHtml(p: Props, lngLat: [number, number], back: string, checks?: Check[], model = ""): string {
  const id = String(p.feature_id ?? "");
  const filled = String(p.photo_refined ?? "").split(";").filter((c) => c in FILLED).map((c) => FILLED[c]); // by the merge
  const row = (k: string, v: unknown) => (v === undefined || v === "" ? "" : `<tr><th>${k}</th><td>${typeof v === "string" ? esc(label(v)) : v}</td></tr>`);
  const [lon, lat] = lngLat.map((v) => v.toFixed(6));
  const members = p.members ? String(p.members).split(";") : [];
  const photos = checks === undefined
    ? `<p class="hint">Looking for photo checks…</p>`
    : checks.length ? checksHtml(checks, id, model) : "";
  return `<button class="link back" id="point-back">‹ ${esc(back)}</button>
    <h2>${esc(p.name ? String(p.name) : label(String(p.feature_type ?? "water point")))}</h2>
    <div class="pid">${idLink(id)}</div>
    <table class="kv">
      ${row("type", p.feature_type)}${row("source", p.source)}${row("availability", p.availability)}${row("JMP class", p.jmp_class)}
      ${row("potable", p.potable)}${row("observed", p.observed)}${row("capacity (assumed)", p.capacity)}
      ${filled.length ? `<tr><th>filled from photo</th><td>${filled.join(", ")}</td></tr>` : ""}
      <tr><th>location</th><td>${lat}, ${lon} · <a href="https://www.google.com/maps?q=${lat},${lon}&t=k" target="_blank" rel="noopener">satellite</a> · <a href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=19/${lat}/${lon}" target="_blank" rel="noopener">OSM</a></td></tr>
    </table>
    ${photos}
    ${members.length ? `<h3>Merged duplicates (${members.length})</h3><div class="members">${members.map((m) => `<div>${idLink(m)}</div>`).join("")}</div>` : ""}`;
}
