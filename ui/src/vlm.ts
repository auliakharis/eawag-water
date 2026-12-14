// Photo checks of mWater records by a vision-language model (ui_pipeline/vlm.py): data/vlm/meta.json and
// data/vlm/<fnv1a32(kept feature_id) % shards>.json, read lazily per clicked point. The photos themselves stay on
// mWater's server and are loaded from their URL.
import { dataUrl } from "./data";

export interface Check {
  id: string; // mWater feature_id of the photographed record (the point itself, or one merged into it)
  name?: string;
  subtype?: string;
  photo: string;
  shows?: string;
  shows_pct?: number;
  shows_2nd?: string;
  shows_2nd_pct?: number;
  photo_ok?: boolean;
  subtype_ok?: string;
  confidence?: string;
  legit?: boolean;
  reason?: string;
  checked?: string;
}
interface Meta { shards: number; models: string[]; checked: [string, string] }

let meta: Promise<Meta> | undefined;
const shards = new Map<number, Promise<Record<string, Check[]>>>();

async function json<T>(path: string): Promise<T> {
  const res = await fetch(dataUrl(path));
  if (!res.ok) throw new Error(`data/${path}: HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

// 32-bit FNV-1a of the UTF-8 bytes, as ui_pipeline/vlm.py
function fnv1a(s: string): number {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(s)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h;
}

/** The photo checks shown on a map point ([] when none, or when the area has no vlm/). */
// A failed request is not kept: the next click asks again (e.g. while the pipeline rewrites vlm/).
function once<T>(get: () => Promise<T>, forget: () => void): Promise<T> {
  const p = get();
  p.catch(forget);
  return p;
}

export async function checksOf(featureId: string): Promise<Check[]> {
  meta ??= once(() => json<Meta>("vlm/meta.json"), () => (meta = undefined));
  let m: Meta;
  try {
    m = (await meta)!;
  } catch (e) {
    console.warn("photo checks unavailable:", e);
    return [];
  }
  if (!featureId) return [];
  const n = fnv1a(featureId) % m.shards;
  if (!shards.has(n)) shards.set(n, once(() => json<Record<string, Check[]>>(`vlm/${n}.json`), () => shards.delete(n)));
  try {
    return (await shards.get(n)!)[featureId] ?? [];
  } catch {
    return []; // shards without a kept point are not written: no checks there
  }
}

export async function model(): Promise<string> {
  const m = await meta?.catch(() => undefined);
  return m ? m.models.map((s) => s.split("/").pop()).join(", ") : "";
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const pct = (v?: number) => (v === undefined ? "" : `, ${v.toFixed(v >= 99.95 || v < 1 ? 1 : 0)} %`);

function one(c: Check, pointId: string, by: string): string {
  const full = c.photo.replace(/\?.*$/, "");
  const row = (k: string, v?: string) => (v ? `<tr><th>${k}</th><td>${v}</td></tr>` : "");
  const details = [
    row("runner-up", c.shows_2nd && esc(c.shows_2nd) + pct(c.shows_2nd_pct)),
    row("recorded subtype", c.subtype && esc(c.subtype)),
    row("subtype matches", c.subtype_ok && esc(c.subtype_ok)),
    c.id !== pointId ? row("photo of", `${esc(c.id)}${c.name ? `, ${esc(c.name)}` : ""} (merged record)`) : "",
    row("checked", c.checked && esc(c.checked)),
    row("model", by && esc(by)),
  ].join("");
  return `<div class="vlm-check">
    <a href="${esc(full)}" target="_blank" rel="noopener noreferrer" title="Open the photo (mWater)">
      <img class="vlm-img" src="${esc(c.photo)}" alt="Photo of ${esc(c.name ?? c.id)}" loading="lazy" referrerpolicy="no-referrer"></a>
    <table class="kv">
      ${row("photo shows", c.shows && esc(c.shows) + pct(c.shows_pct))}
      ${row("confidence", c.confidence && esc(c.confidence))}
    </table>
    <details class="vlm-details"><summary>Details</summary>
      <table class="kv">${details}</table>
      ${c.reason ? `<p><b>Model's reasoning.</b> ${esc(c.reason)}</p>` : ""}
    </details>
  </div>`;
}

/** The point view's section of a point's checks ("" when none). */
export function checksHtml(checks: Check[], pointId: string, by: string): string {
  if (!checks.length) return "";
  return `<h3 class="sep">${checks.length > 1 ? `Photo checks (${checks.length})` : "Photo check"}</h3>
    ${checks.map((c) => one(c, pointId, by)).join("")}`;
}

/** Photos that fail to load (removed on mWater) become a note instead of a broken image. */
export function wireImages(root: HTMLElement): void {
  root.querySelectorAll<HTMLImageElement>(".vlm-img").forEach((img) =>
    img.addEventListener("error", () => img.replaceWith(Object.assign(document.createElement("div"), { className: "vlm-img missing", textContent: "photo unavailable" })), { once: true }));
}
