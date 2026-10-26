# WPdx → OSmWater: Basic conversion and provisional harmonization

## Current scope

`scripts/convert_wpdx.py` reuses the Steps 1–5 pipeline for Basic and WPdx+.
Without `--output` it retains the original inspection workflow. With `--output`
it applies the reviewed conservative mappings, serializes original attributes and
rules, constructs WGS84 Points, exports WKB GeoParquet, and validates the actual
file. `layer='access_point'` is applied; potability and WHO classifications are
unresolved. The first integration artifact is `data/processed/wpdx_basic.parquet`.

## Run

From the repository root, using the existing DuckDB 2.0.0 environment:

```bash
source .venv/bin/activate
python scripts/convert_wpdx.py \
  --input data/raw/wpdx/wpdx_basic_global.csv \
  --reference data/reference/osm_world_drinking_water.parquet \
  --output data/processed/wpdx_basic.parquet \
  --report docs/datasets/WPdx_validation.md
# Original WPdx+ sample workflow (default input):
python scripts/convert_wpdx.py
# Focused regression tests:
python -m unittest discover -s tests -v
```

Relative paths resolve against the repository root; absolute paths also work.
No dependencies or extensions were added. The CLI prints completeness, identifier
profiles, coordinate rejection reasons, schema/value validation, and five records.
For inspection, call `build_pipeline(con, input_path, reference_path)` with an open
DuckDB connection, then query `wpdx_transformed` or `wpdx_rejected`. The export
path uses `harmonize(con)` to produce `wpdx_export`; `wpdx_exported` reads the
written file. Existing output files are refused to prevent accidental overwrite;
choose another output name for a rerun. CLI processing uses a 2 GB DuckDB memory
limit and two threads; tables and joins can spill to disk. No full dataset enters
Python or pandas.

## Actual Basic export inspected

Local file: `data/raw/wpdx/wpdx_basic_global.csv` (666,296,233 bytes).
These are measurements of this local export, not a claim of complete global coverage.

| Check | Result |
|---|---:|
| Records / columns | 838,209 / 52 |
| Distinct cleaned country names | 84 |
| Valid / rejected coordinates | 838,209 / 0 |
| Missing latitude / longitude / observation date | 0 / 0 / 0 |
| Missing water_source_clean | 107,710 |
| Missing water_tech_clean | 242,348 |
| Missing broad technology category | 248,003 |
| Missing status_clean / clean_country_name | 0 / 0 |
| Missing clean_adm1 / contributor source | 17 / 5,664 |

The file has `#lat_deg`, `#lon_deg`, `#report_date`, `#activity_id`, etc., and
`water_tech_category` rather than WPdx+'s `_water_tech_category`. Normalization
removes one leading `#` and aliases `water_tech_category` to
`_water_tech_category`. Colliding aliases fail explicitly. No other names are
guessed. Cleaned source, technology, status, and administrative fields reuse the
existing pipeline. Absent relevant fields are reported and represented as NULL;
absent coordinates reject the affected records.

The original headers and all attributes remain in `wpdx_original`. Dates and IDs
are ingested as VARCHAR. For example, `2008 Dec 15 12:00:00 AM` stays exactly that
string. Empty or whitespace-only fields normalize to NULL; nonempty values are
unchanged. Coordinate conversion uses TRY_CAST, finite checks, and inclusive
latitude [-90,90] / longitude [-180,180] ranges. Rejected records remain queryable
with per-axis reasons: missing, nonnumeric, non-finite, or out-of-range.

### Identifier decision

| Candidate | Missing | Distinct non-null | Repeated non-null entries beyond distinct count | Decision |
|---|---:|---:|---:|---|
| wpdx_id | Absent | — | — | Not available in Basic |
| activity_id | 305,248 | 370,128 | 162,833 | Unsuitable as a unique record key |
| row_id | 0 | 838,209 | 0 | Provisional Basic export record ID |
| location_id | Absent | — | — | Not available in Basic |

Examples of repeated activity IDs include `0` (2,120 rows) and `53639477`
(874 rows). A source-provided activity ID is not automatically globally unique.
`row_id` is preserved as text, including values such as `47,287`; it is not parsed
as a number. Its measured uniqueness applies to this file only. Confirm its
persistence across exports before integration. Feature identity is contextualized
by `source='WPdx'`; no cross-dataset uniqueness or deduplication is asserted.

Default policy: retain `wpdx_id` when populated (preserves the WPdx+ workflow,
including repeated location IDs); otherwise use `row_id` only if complete and
unique over the whole input, before coordinate filtering. If neither is usable,
`feature_id` stays NULL with a diagnostic. No row-number or coordinate-derived ID
is manufactured. `--id-column NAME` allows an explicit normalized column name,
but requires nonmissing, unique values within the file. It does not prove stable
facility identity. WPdx describes its enhanced ID as a GPS-based way of matching
observations across organizations/dates, further supporting the distinction
between location IDs and observation keys. [WPdx access documentation](https://www.waterpointdata.org/access-data/)

## Reference and exported 29-column mapping

The actual OSmWater reference contains 2,884,889 rows. Inspection uses Parquet
metadata and column-specific aggregate queries, without loading the file into
Python. It has the expected order and types: VARCHAR except lon/lat DOUBLE,
kept/included BOOLEAN, and CRS-qualified GEOMETRY. GeoParquet 1.1.0 metadata
specifies WKB and WGS84 / EPSG:4326. The output geometry copies the reference's full CRS definition. Native DuckDB WKT-to-GEOMETRY casting constructs Points
without requiring the spatial extension. GeoParquet 1.0.0 WKB metadata is
compatible with the reference's 1.1.0 metadata; no additional bbox column is added.

| Target(s), in schema order | Current mapping |
|---|---|
| source | Constant `WPdx`; contributor retained upstream |
| feature_id | Export requires complete, unique Basic `row_id`; inspection retains policy above |
| name | NULL; no confirmed water-point name field |
| observed | Original `report_date` text |
| feature_type | Explicit conservative rules below; original label retained in raw |
| layer | Constant `access_point`, provisional team decision |
| potable | NULL |
| jmp_source, jmp_class | Explicit rules below, NULL when unresolved |
| who_source, who_intake, who_abstraction, who_treatment, who_distribution, who_household | NULL |
| availability | Original `status_clean`, including seasonal/repair/unused nuances |
| evidence | NULL |
| country, region | `clean_country_name`, `clean_adm1` |
| lon, lat | Validated DOUBLE coordinates |
| kept, included, reason, duplicate_of, dup_rule | NULL; meanings/rules unresolved |
| raw, matched | VARCHAR JSON: all original attributes / versioned applied rules and evidence |
| geometry | WGS84 2D Point with X=lon, Y=lat, using reference CRS type |

`wpdx_normalized`, `wpdx_coordinates`, `wpdx_checked`, `wpdx_valid`,
`wpdx_rejected`, and `wpdx_mapped` retain the intermediate steps.
`wpdx_target_checked` includes an internal input-row key for NULL-safe value and
row-preservation checks; `wpdx_transformed` exposes exactly the target 29 columns.
The CLI connection closes at exit; all original CSV columns (excluding the internal
row key) persist in `raw`, including original `#` headers, classifications,
contributor, coordinates, and observation date text. Values are VARCHAR or JSON
null, following CSV empty-field parsing; original CSV quoting/byte formatting is
not preserved. `matched` records version `wpdx-conservative-v1`, classification
rule ID and source/technology evidence, the layer and provisional row-ID rules,
status preservation, and the WGS84 geometry assumption. No raw/matched values are
missing in the actual export.

## Implemented provisional rules — wpdx-conservative-v1

Every non-NULL classification below occurs in the actual reference. Rules use
exact cleaned labels and explicit technology guards. Unlisted or conflicting
combinations use `water_point` and NULL JMP fields, recorded as
`ambiguous_or_unmapped` in `matched`. This groups conflicts and insufficient
evidence without claiming to distinguish their causes.

Technology refines unspecified/piped sources to taps only when exactly
`Public Tapstand`. A pump alone cannot establish protection or construction.
Original source and technology classifications remain unchanged in `raw`.

| Source evidence | Technology condition | feature_type | jmp_source | jmp_class | Ambiguity / decision needed |
|---|---|---|---|---|---|
| Borehole/Tubewell | Missing, hand-pump variants, motorized-pump variants, or Rope and Bucket | water_well | borehole | improved | Pump type is not a household service level |
| Protected Well | Same nonconflicting conditions | water_well | protected_well | improved | Trust cleaned protection label provisionally |
| Unprotected Well | Same nonconflicting conditions | water_well | unprotected_well | unimproved | A pump does not upgrade protection |
| Undefined Well | Same nonconflicting conditions | water_well | NULL | NULL | Protection/construction unknown |
| Protected Spring | Missing technology | spring | protected_spring | improved | Do not infer spring_box infrastructure |
| Undefined Spring | Missing technology | spring | NULL | NULL | Protection unknown |
| Piped Water | Exactly Public Tapstand | water_tap | public_tap | improved | Explicit public outlet evidence |
| Piped Water | Missing or pump technology | water_point | piped | improved | Piped source does not establish outlet type |
| Missing source | Exactly Public Tapstand | water_tap | public_tap | improved | Provisional technology-alone rule |
| Rainwater Harvesting | Missing technology | water_point | rainwater | improved | No rainwater-specific access category in reference; do not infer tank |
| Delivered Water | Missing technology | water_point | delivered | improved | JMP includes delivered water; confirm actual delivery semantics |
| Packaged Water | Missing technology | water_point | NULL | improved | JMP includes packaged water; no packaged category in reference, do not silently relabel delivered |
| Surface Water (River/Stream/Lake/Pond/Dam) | Missing technology | water_point | surface_water | surface_water | Access location, not reservoir infrastructure |
| Sand or Sub-surface Dam | Any | water_point | NULL | NULL | Could refer to subsurface abstraction; do not equate with open surface water |
| Missing source | Pump variants or Rope and Bucket | water_point | NULL | NULL | Abstraction technology does not determine source |
| Any source | Kiosk or Hydram Pump | water_point | NULL | NULL | Outlet versus source semantics need review |
| Well/spring/surface source | Public Tapstand | water_point | NULL | NULL | Could describe source and outlet of a system; do not choose one automatically |
| Other/unlisted combination or unknown labels | Any | water_point | NULL | NULL | Explicit review queue; preserve original values |

These rows cover all 12 non-null source labels measured in Basic. For clarity,
“pump variants” uses the explicit `PUMP_TECHNOLOGIES` list in the converter:
Basic has 30 technology labels, including 22 `Hand Pump` labels, four motorized
pump labels including generic `Motorized Pump`, Public Tapstand, Kiosk, Rope and Bucket,
and Hydram Pump. Unlisted combinations remain in the fallback pending review.
The table is implemented in `harmonize`; no fuzzy matching is performed.

JMP distinguishes **source design** from **household service level**: improved
sources include boreholes, protected wells/springs, piped water, rainwater, and
packaged/delivered water. Safely managed service additionally requires household
access on premises, availability, and freedom from contamination; basic/limited
service requires collection-time evidence. Therefore `improved` here never means
safe, potable, or a household service level. [JMP drinking-water definitions](https://washdata.org/topics/drinking-water)

Reference `jmp_source` values include borehole, protected_well, public_tap, piped,
rainwater, delivered, and surface_water. Reference `jmp_class` uses improved,
unimproved, surface_water, undetermined, and not_applicable. We retain NULL for
unresolved WPdx classifications rather than manufacturing a source label.
WHO fields and potability remain NULL. Availability preserves all seven observed
Basic statuses, including `Functional, not in use`, `Functional, needs repair`,
`Non-Functional, dry season`, and `Others`.

## Validation and remaining decisions

Full Basic: **838,209 in / 838,209 valid / 0 rejected / 838,209 transformed**.
WPdx+ Kenya: **1,000 in / 1,000 valid / 0 rejected / 1,000 transformed**.
Both pass exact 29-column names/order/type/CRS comparison, direct-value/NULL
preservation, unsupported-field NULL checks, and no row loss/multiplication.
Five focused integration tests cover Basic aliases/IDs/dates/statuses, repeated
or absent IDs, bad coordinates, WPdx+ repeated IDs, alias collisions, and an
actual GeoParquet round-trip with mapping conflicts and coordinate boundaries.
The actual full-file results, distributions and all 29 NULL counts are in
[WPdx_validation.md](WPdx_validation.md). Export validation compares every
non-geometry output value to the conversion relation, validates geometry WKB
against Point(lon lat), checks the actual file schema/CRS, and checks JSON validity.

Outstanding integration decisions: confirm row_id stability across exports and
observation versus facility identity; confirm WPdx source CRS documentation;
review conservative fallback records and upstream cleaned-label accuracy; agree
cross-source deduplication and inclusion flags. Neither source class nor status
establishes household service level or potability. No deduplication, population
estimation, detailed WHO rules, or interpretations of kept/included are applied.
WPdx's cleaned labels can contain errors; original evidence remains available.
[WPdx processing documentation](https://www.waterpointdata.org/access-data/)
