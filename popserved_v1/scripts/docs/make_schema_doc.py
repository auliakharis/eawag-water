"""Concise schema document for the population-served package (python-docx): make_schema_doc.py <out.docx> <stats.json>"""
import json
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = sys.argv[1]
S = json.loads(open(sys.argv[2]).read())  # numbers read from the built package (collect_doc_stats.py)
L, U = S["rows_by_level"], S["units_by_level"]
n = lambda x: f"{x:,.0f}"  # noqa: E731
ACCENT = RGBColor(0x1F, 0x4E, 0x79)
GREY = "F2F2F2"
HEAD = "DCE6F1"

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
for side in ("left_margin", "right_margin"):
    setattr(sec, side, Cm(2.0))
sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(1.8)
TEXT_W = 17.0  # cm

st = doc.styles["Normal"]
st.font.name, st.font.size = "Calibri", Pt(10)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
st.paragraph_format.space_after = Pt(4)
for name, size in (("Heading 1", 14), ("Heading 2", 11.5)):
    h = doc.styles[name]
    h.font.name, h.font.size, h.font.color.rgb, h.font.bold = "Calibri", Pt(size), ACCENT, True
    h.element.rPr.rFonts.set(qn("w:asciiTheme"), "")
    h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(12 if size > 12 else 8), Pt(4)


def runs(par, text, size=None):
    """**bold** and `code` inline markup."""
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**"):
            r = par.add_run(part[2:-2]); r.bold = True
        elif part.startswith("`"):
            r = par.add_run(part[1:-1]); r.font.name = "Consolas"; r.font.size = Pt((size or 10) - 0.5)
            r.element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
        else:
            r = par.add_run(part)
        if size and not part.startswith("`"):
            r.font.size = Pt(size)
    return par


def p(text, size=None, italic=False, align=None, after=None):
    par = runs(doc.add_paragraph(), text, size)
    if italic:
        for r in par.runs:
            r.italic = True
    if align:
        par.alignment = align
    if after is not None:
        par.paragraph_format.space_after = Pt(after)
    return par


def bullets(items):
    for it in items:
        par = runs(doc.add_paragraph(style="List Bullet"), it)
        par.paragraph_format.space_after = Pt(2)


def numbered(items):
    for it in items:
        par = runs(doc.add_paragraph(style="List Number"), it)
        par.paragraph_format.space_after = Pt(2)


def shade(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), fill)
    tcPr.append(sh)


def set_grid(t, widths_cm):
    """Column widths in the table grid as well as on each cell (Google Docs/LibreOffice read the grid)."""
    grid = t._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths_cm):
        gc.set(qn("w:w"), str(int(w / 2.54 * 1440)))
    tblPr = t._tbl.tblPr
    tw = OxmlElement("w:tblW"); tw.set(qn("w:w"), str(int(sum(widths_cm) / 2.54 * 1440))); tw.set(qn("w:type"), "dxa")
    for old in tblPr.findall(qn("w:tblW")):
        tblPr.remove(old)
    tblPr.append(tw)
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)


def table(headers, rows, widths, size=8.5, first_col_code=False):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]
        c.text = ""
        runs(c.paragraphs[0], f"**{h}**", size)
        shade(c, HEAD)
    for k, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            txt = f"`{v}`" if (first_col_code and i == 0 and v) else str(v)
            runs(cells[i].paragraphs[0], txt, size)
            if k % 2:
                shade(cells[i], GREY)
    for row in t.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)
            for par in row.cells[i].paragraphs:
                par.paragraph_format.space_after = Pt(1)
    set_grid(t, widths)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def code(lines):
    t = doc.add_table(rows=1, cols=1)
    t.autofit = False
    c = t.rows[0].cells[0]
    c.width = Cm(TEXT_W)
    set_grid(t, [TEXT_W])
    shade(c, GREY)
    c.text = ""
    for i, ln in enumerate(lines):
        par = c.paragraphs[0] if i == 0 else c.add_paragraph()
        r = par.add_run(ln); r.font.name = "Consolas"; r.font.size = Pt(8)
        r.element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
        par.paragraph_format.space_after = Pt(0)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ------------------------------------------------------------------ title
t = doc.add_paragraph()
r = t.add_run("Population Served — Dataset Schema"); r.bold = True; r.font.size = Pt(18); r.font.color.rgb = ACCENT
p("Population-served component of the unified water database  |  DSLAB Team 02  |  25 October 2026", size=9.5, after=6)
p("People by JMP service level (water, sanitation, hygiene) for every area from the world to ADM2, and a population "
  "estimate for every feature of the team's OSM file. It is the demand side that the WPdx, mWater and OSM tables "
  "(supply) are measured against. Files in `deliverables/population_served_100m/`.")

# ------------------------------------------------------------------ 1
doc.add_heading("1  Files", level=1)
table(["File", "Rows", "Content"], [
    ["population_served.parquet", f"{S['rows_total'] / 1e6:.1f} M",
     f"People by service level: world, regions, {U['country']} countries (2000–2024); "
     f"{n(U['adm1'])} ADM1 / {n(U['adm2'])} ADM2 units in {S['countries_subnational']} countries (2024)"],
    ["geo_units.parquet", n(sum(U.values())), "Every unit_id, with geometry for ADM1/ADM2 (GeoParquet, WGS 84)"],
    ["osm_feature_population.parquet", f"{S['features_total'] / 1e6:.2f} M", "One row per OSM feature: people nearby, estimated users"],
    ["capacity_parameters.csv", str(len(S["capacity"])), "Users-per-point limits, with sources"],
    ["source_crosswalk.csv", "114", "OSM / WPdx / mWater values → harmonised ids"],
    ["indicator_definitions.csv", "", "JMP ladder rungs and indicators, with definitions"],
    ["subnational_diagnostics.csv", "", "Per country: method, DHS survey used, checks"],
    ["osm_feature_coverage_by_country.csv", "", "Users of mapped points vs JMP people collecting water off premises"],
    ["kenya_v2/", "", "Kenya-only OSM + covariate variant, packed as is"],
], [5.2, 1.4, 10.4], size=8, first_col_code=True)

# ------------------------------------------------------------------ 2
doc.add_heading("2  population_served.parquet", level=1)
table(["Field", "Values"], [
    ["unit_id", "`KEN` (country), `WORLD`, `region_sdg:Sub-Saharan Africa`, or geoBoundaries shapeID (ADM1/ADM2)"],
    ["geo_level", "world | region | country | adm1 | adm2"],
    ["iso3, year", "Country (null for regions); 2000–2024, ADM rows 2024"],
    ["area", "urban | rural | total"],
    ["service, indicator", "water | sanitation | hygiene; ladder rung or other indicator (indicator_definitions.csv)"],
    ["is_rung", "True for ladder rungs; rungs of one unit/year/area/service sum to 100 %"],
    ["ladder_complete", "False where JMP publishes only part of a ladder (mostly hygiene)"],
    ["pct, population, area_population", "Share (%), people, population of the area"],
    ["method", "jmp_published | jmp_method_aggregate | downscaled_dhs_pattern | downscaled_urban_rural_only"],
    ["pattern_survey, source", "DHS survey used (ADM rows); input datasets"],
], [4.6, 12.4], size=8, first_col_code=True)
p("**Sum only is_rung rows** (other indicators overlap them). Use the `total` row, not urban + rural. "
  "Do not add ADM1 and ADM2 together.", size=9)

# ------------------------------------------------------------------ 3
doc.add_heading("3  geo_units.parquet", level=1)
p("`unit_id`, `geo_level`, `name`, `iso3`, `iso2` (matches the OSM file's `country`), `parent_unit_id`, "
  "`population`, country classifications (M49, SDG, WHO, UNICEF, income), boundary provenance and licence, "
  "`geometry` (ADM1/ADM2, simplified to ~200 m).", size=9)

# ------------------------------------------------------------------ 4
doc.add_heading("4  osm_feature_population.parquet", level=1)
K = S["features_by_kind"]
table(["estimate_kind", "Features", "population_served"], [
    ["access_point", n(K.get("access_point", 0)), "min(capacity, dependent people within 1 km, shared between active points)"],
    ["network_asset", n(K.get("network_asset", 0)), "Tanks, towers, water works: piped users within 2 km, shared (proxy, low confidence)"],
    ["water_body", n(K.get("water_body", 0)), "Not estimated (open reservoirs)"],
    ["duplicate, excluded", n(K.get("duplicate", 0) + K.get("excluded", 0)), "Not estimated; reason in `note`"],
    ["no_country, no_population_raster", n(K.get("no_country", 0) + K.get("no_population_raster", 0)),
     "Not estimated (no country in the input; uninhabited territory)"],
], [3.4, 2.0, 11.6], size=8, first_col_code=True)
p("**Dependent people** = people within 1 km × the local (ADM2, urban/rural) share using that kind of source off "
  "premises, so a tap where everyone has water at home gets almost no users. Every feature also gets "
  "`pop_within_1km` and its ADM1/ADM2 unit.", size=9)
table(["Field", "Values"], [
    ["feature_id", "Join key to `osm_world_drinking_water.parquet`"],
    ["pop_within_1km", "People within 1 km (all features)"],
    ["population_served, _low, _high", "Estimated users; null where not estimated"],
    ["limited_by", "catchment_demand | capacity_cap | no_dependent_population | no_jmp_estimate | no_people_nearby | "
     "non_functional | network_proxy | not_estimated_*"],
    ["explanation", "One sentence per row stating how the number was obtained"],
    ["algorithm, inputs", "Code version; data sources used for that country"],
    ["source_class, dependent_share, capacity", "Inputs of the formula"],
    ["method, confidence, estimate_flags, note", "Method code, C_modelled / D_proxy, warnings, reasons"],
], [5.4, 11.6], size=8, first_col_code=True)
lb = S["limited_by"]
p(f"Access points: {n(lb.get('catchment_demand', 0))} limited by demand, {n(lb.get('capacity_cap', 0))} by capacity, "
  f"{n(lb.get('no_dependent_population', 0))} with no dependent population. Mapped points account for "
  f"{S['coverage_global_ratio']:.0%} of the people JMP counts as collecting water off premises: "
  "**do not sum per-feature estimates to measure access**.", size=9)

# ------------------------------------------------------------------ 5
doc.add_heading("5  Capacity limits", level=1)
SHORT = {"Sphere": "Sphere 2018", "WHO": "WHO 2025 compendium", "Water Point": "WPdx+"}


def short_source(text):
    out = []
    for part in text.split(" | "):
        for k, v in SHORT.items():
            if part.startswith(k):
                pg = re.search(r"p\. \d+", part)
                out.append(v + (f" {pg.group(0)}" if pg else ""))
                break
    return ", ".join(dict.fromkeys(out))


used = [c for c in S["capacity"] if not c["applies_to_osm_features"].startswith("not used")]
table(["Point type", "Users", "OSM features", "Source"],
      [[c["capacity_class"], f"{c['users_central']:,}" + (f" ({c['users_low']:,}–{c['users_high']:,})"
        if c["users_low"] != c["users_high"] else ""), c["applies_to_osm_features"],
        short_source(c["sources"]) + (" — assumption" if c["basis"] == "assumption" else "")] for c in used],
      [2.8, 2.4, 7.2, 4.6], size=8, first_col_code=True)
p("Sphere values are humanitarian maximums, not national design norms. Spring and kiosk values are our assumptions. "
  "Full citations in `capacity_parameters.csv`; change limits in `capacity_defaults.yaml`.", size=9)

# ------------------------------------------------------------------ 6
doc.add_heading("6  source_crosswalk.csv", level=1)
p("Maps every source-type, technology, functionality and management value of OSM, WPdx and mWater to one id "
  "(`harmonised_id`, `candidates` if ambiguous, `jmp_class`, `piped`, WHO `who_codes`, `match` quality, "
  "`n_records`). Proposal: adopt these ids as the unified database's values and keep originals in a raw column.",
  size=9)

# ------------------------------------------------------------------ 7
doc.add_heading("7  Method and limitations", level=1)
bullets([
    "Countries: JMP 2025 shares × UN WPP 2024. Regions: JMP aggregation rules (reproduces JMP: world safely "
    "managed water 73.71 % vs 73.67 %).",
    f"ADM1/ADM2: WorldPop 100 m, fitted to JMP national urban/rural ladders; DHS regional pattern in "
    f"{S['countries_dhs']} countries, urban/rural mix only elsewhere. Safely managed is split with the national "
    "ratio. Kenya counties, out of sample: 12–15 pp mean error without a county pattern.",
    "No ADM rows for territories without geoBoundaries ADM1, countries whose JMP series ends before 2024 or that "
    "lack urban/rural ladders (see diagnostics). Some boundary sets are incomplete (e.g. Argentina lacks Entre Ríos).",
    f"Feature estimates are modelled (confidence C or D), not observed; functionality is unknown for "
    f"{S['functionality_unknown_pct']:.0f} % of access points (counted as working).",
])

# ------------------------------------------------------------------ 8
doc.add_heading("8  Sources", level=1)
p("WHO/UNICEF JMP 2025 · UN WPP 2024 · WorldPop R2025A 100 m (CC BY 4.0) · geoBoundaries gbOpen (licence per "
  "country) · DHS Program API · UN M49 · Sphere Handbook 2018 · WHO 2025 Compendium of drinking-water systems and "
  "technologies. Code: `scripts/run_overnight.sh` in the popserved repository.", size=9)

doc.save(OUT)
print("saved", OUT)
