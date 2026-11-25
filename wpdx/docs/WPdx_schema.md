# WPdx fit to the common OSM/mWater schema

Generated from `water_core.schema.DrinkingWater`, `water_core.who` and the measured `wpdx-shared-v3` output. All 28 common columns match production order/reference types. OSM adds matched; WPdx instead adds wpdx_record. WPdx rule provenance is in evidence. The WPdx table has 29 columns.

**Required attributes use their vocabulary or `undetermined`, `conflicting`, `not_applicable`; they are never NULL. Filled ≠ known. No household basic/limited/safely-managed level is inferred.**

## IDENTITY

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `source` | str | yes | dataset the record comes from, e.g. osm, wpdx. constant lowercase wpdx | 100.00% | 100.00% |
| `feature_id` | str | yes, unique | <source>:<id in the source>, unique across sources, e.g. osm:node/4988194799. wpdx: + verified snapshot row_id; original text retained | 100.00% | 100.00% |
| `name` | str | optional | name as recorded; empty if none. No confirmed point-name field; notes/admin names are not names | 0.00% | 0.00% |
| `observed` | str | optional | date the record was last surveyed or checked, as stated (e.g. a report date, OSM check_date); empty if not stated. Parse report_date to ISO day; retain original and date flag | 100.00% | 100.00% |
| `feature_type` | str | yes | what the object is. Explicit cleaned/exact raw source and outlet rules; water_core.FeatureType | 100.00% | 100.00% |
| `layer` | str | yes | access point or supply infrastructure. FeatureType.layer; explicit supply structures are infrastructure | 100.00% | 100.00% |
## ATTRIBUTES

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `potable` | str | yes | drinking water as stated (or by the definition of the record's type). Reported positive faecal result or exact Not for drinking -> no; otherwise undetermined | 100.00% | 1.75% |
| `jmp_source` | str | yes | JMP source category at the point of collection (access points). Shared source resolver from exact statements; conflicting/undetermined markers | 100.00% | 72.04% |
| `jmp_class` | str | yes | JMP ladder class of the source. Shared source classes; conflicting statements give class only if all agree | 100.00% | 81.82% |
| `who_source` | str | yes | WHO system-template codes: source. Only source component implied by explicit source evidence | 100.00% | 73.12% |
| `who_intake` | str | yes | WHO system-template codes: intake. Only documented source intake implications from shared Source taxonomy | 100.00% | 59.49% |
| `who_abstraction` | str | yes | WHO system-template codes: abstraction. Exact technology allowlist; human/engine/solar/electric/ram only as stated | 100.00% | 48.74% |
| `who_treatment` | str | yes | WHO system-template codes: treatment. No treatment technologies explicitly established by these WPdx fields | 100.00% | 0.00% |
| `who_distribution` | str | yes | WHO system-template codes: distribution. Kiosk D.3; piped/public tap D.4/D.5; explicit tank D.6 | 100.00% | 24.04% |
| `who_household` | str | yes | WHO system-template codes: household. No household treatment/storage evidence | 100.00% | 0.00% |
| `availability` | str | yes | JMP 3b availability as stated. Explicit status; empty-original Non-Functional is ignored; approved Yes/No presence fallback; conflicts flagged | 100.00% | 87.14% |
| `evidence` | str | optional | source fields behind each attribute, e.g. 'source: man_made=borehole; who: pump=manual'. Source fields used in classification, status and quality decisions | 100.00% | 100.00% |
## LOCATION

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `country` | str | optional | ISO 3166-1 alpha-2; empty outside the regions. Shared finishing assignment over all region polygons, ISO alpha-2 | 100.00% | 100.00% |
| `region` | str | optional | ISO 3166-2; <cc>-r<relation> without ISO code; <cc> / <cc>-rest where admin_level 4 is missing. Shared region key from water_core.regions.assign, not admin name | 100.00% | 100.00% |
| `lon` | float64 | optional | representative point (inside the geometry), WGS84. Validated finite DOUBLE lon_deg | 100.00% | 100.00% |
| `lat` | float64 | optional | representative point (inside the geometry), WGS84. Validated finite DOUBLE lat_deg | 100.00% | 100.00% |
## STATUS

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `kept` | bool | yes | analysis set: included and not a duplicate. included AND duplicate_of IS NULL after exact-coordinate observation linking | 100.00% filled; 75.37% true | 100.00% |
| `included` | bool | yes | passed every exclusion rule. Candidate inclusion: exclude explicit abandonment and reported unsafe water | 100.00% filled; 97.65% true | 100.00% |
| `reason` | str | optional | first exclusion rule that fired, e.g. drinking_water=no, lifecycle:disused. First lifecycle/quality exclusion; NULL iff included | 2.35% | 2.35% |
| `duplicate_of` | str | optional | feature_id of the representative if this is a duplicate (possibly of another source). Latest included dated report at the exact coordinate; tied date requires agreeing source | 22.29% | 22.29% |
| `dup_rule` | str | optional | dedup strategy that linked it: contained, overlap_*, near_*m. Exact-coordinate latest or same-date/source rule; no near-point matching | 22.29% | 22.29% |
## SOURCE

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `raw` | str | yes | the record as the source states it, a JSON object (OSM: its tags, without GDAL metadata tags such as source, note, fixme, ele). Only original non-null survey fields; excludes cleaned/processing derivations | 100.00% | 100.00% |
| `wpdx_record` | str | yes | Complete original WPdx CSV record as JSON, including published derivations and export identifiers. Lossless complete WPdx CSV row, including derived columns and nulls | 100.00% | 100.00% |
## GEOMETRY

| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |
|---|---|---|---|---:|---:|
| `geometry` | WKB / GEOMETRY, EPSG:4326 | optional | WGS84 (EPSG:4326); Point, LineString, Polygon or MultiPolygon. Validated Point(lon lat), reference WGS84 type, WKB GeoParquet | 100.00% | 100.00% |

## Exact vocabularies

All closed attributes additionally accept the three markers above. WHO multi-values use `;` for multiple codes and `/` for alternatives, e.g. `A.4;A.11` and `D.4/D.5`.

**feature_type:** `drinking_water_point`, `water_point`, `water_tap`, `fountain`, `spring`, `water_well`, `other_with_drinking_water`, `water_works`, `water_tower`, `reservoir_covered`, `spring_box`, `storage_tank`, `reservoir`.

**layer:** `access_point`, `infrastructure`.

**potable:** `yes`, `conditional`, `no`.

**jmp_source:** `piped`, `public_tap`, `borehole`, `protected_well`, `protected_spring`, `rainwater`, `delivered`, `packaged`, `unprotected_well`, `unprotected_spring`, `surface_water`.

**jmp_class:** `improved`, `unimproved`, `surface_water`.

**availability:** `functional`, `seasonal`, `non_functional`.

| Feature type | Layer | Object meaning |
|---|---|---|
| `drinking_water_point` | `access_point` | public place to get drinking water (tap, bubbler, fountain) |
| `water_point` | `access_point` | place to get larger amounts of drinking water, e.g. to fill tanks |
| `water_tap` | `access_point` | publicly accessible tap |
| `fountain` | `access_point` | fountain, use not stated |
| `spring` | `access_point` | place where groundwater emerges |
| `water_well` | `access_point` | structure to obtain groundwater |
| `other_with_drinking_water` | `access_point` | other facility stating drinking water |
| `water_works` | `infrastructure` | facility feeding a supply network (treatment not implied) |
| `water_tower` | `infrastructure` | elevated storage of a distribution system |
| `reservoir_covered` | `infrastructure` | covered storage reservoir |
| `spring_box` | `infrastructure` | structure protecting a spring |
| `storage_tank` | `infrastructure` | tank holding water |
| `reservoir` | `infrastructure` | open water reservoir |

## WHO components (not JMP household service classes)

The six fields describe only stated system components. They do not assert that a point represents an entire system. Code labels below are the repository contract. [WHO Compendium](https://www.who.int/publications/i/item/9789240113992).

| Component | Allowed code | Repository meaning |
|---|---|---|
| who_source | `S` | Source, type unknown |
| who_source | `S.1` | Rainwater |
| who_source | `S.2` | Groundwater |
| who_source | `S.3` | Spring water |
| who_source | `S.4` | Rivers and streams |
| who_source | `S.5` | Ponds, lakes, and reservoirs |
| who_source | `S.6` | Brackish water, seawater |
| who_intake | `I` | Intake, type unknown |
| who_intake | `I.1` | Roof water collection system |
| who_intake | `I.2` | Rainwater catchment dam |
| who_intake | `I.3` | Sand/subsurface storage dam |
| who_intake | `I.4` | Protected spring intake |
| who_intake | `I.5` | Protected dug well |
| who_intake | `I.6` | Protected borehole |
| who_intake | `I.7` | River and lake water intake |
| who_intake | `I.8` | Riverbank filtration |
| who_intake | `I.9` | Seawater intake |
| who_abstraction | `A` | Abstraction, type unknown |
| who_abstraction | `A.1` | Hydraulic ram pump |
| who_abstraction | `A.2` | Piston/plunger suction pump |
| who_abstraction | `A.3` | Direct action pump |
| who_abstraction | `A.4` | Piston pump; deep well pump |
| who_abstraction | `A.5` | Progressive cavity pump; helical rotor pump |
| who_abstraction | `A.6` | Diaphragm pump |
| who_abstraction | `A.7` | Rope and washer pump |
| who_abstraction | `A.8` | Radial flow pump |
| who_abstraction | `A.9` | Axial flow pump |
| who_abstraction | `A.10` | Gravity |
| who_abstraction | `A.11` | Human powered |
| who_abstraction | `A.12` | Wind |
| who_abstraction | `A.13` | Solar |
| who_abstraction | `A.14` | Electric |
| who_abstraction | `A.15` | Internal combustion engine |
| who_treatment | `T` | Treatment, type unknown |
| who_treatment | `T.1` | Clarification |
| who_treatment | `T.1.1` | Roughing filtration |
| who_treatment | `T.1.2` | Rapid sand filtration |
| who_treatment | `T.1.3` | Microfiltration |
| who_treatment | `T.1.4` | Coagulation/flocculation/sedimentation |
| who_treatment | `T.1.5` | Coagulation/flocculation/filtration |
| who_treatment | `T.2` | Removal/inactivation of microorganisms |
| who_treatment | `T.2.1` | Chlorination |
| who_treatment | `T.2.2` | On-site electrochlorination |
| who_treatment | `T.2.3` | Ultraviolet (UV) light disinfection |
| who_treatment | `T.2.4` | Slow sand filtration |
| who_treatment | `T.2.5` | Ultrafiltration |
| who_treatment | `T.2.6` | Pasteurization |
| who_treatment | `T.3` | Treatments for geogenic contaminants |
| who_treatment | `T.3.1` | Fluoride removal methods |
| who_treatment | `T.3.2` | Arsenic removal methods |
| who_treatment | `T.4` | Treatments for organic/inorganic contaminants |
| who_treatment | `T.4.1` | Activated carbon |
| who_treatment | `T.4.2` | Ozonation |
| who_treatment | `T.4.3` | Nanofiltration |
| who_treatment | `T.5` | Desalination |
| who_treatment | `T.5.1` | Membrane distillation |
| who_treatment | `T.5.2` | Reverse osmosis |
| who_distribution | `D` | Distribution, type unknown |
| who_distribution | `D.1` | Jerry cans |
| who_distribution | `D.2` | Water vendors |
| who_distribution | `D.3` | Water kiosk |
| who_distribution | `D.4` | Small public and community distribution system |
| who_distribution | `D.5` | Centralized distribution systems |
| who_distribution | `D.6` | Storage tanks or reservoirs |
| who_household | `H` | Household treatment and storage, type unknown |
| who_household | `H.1` | Storage tanks or reservoirs |
| who_household | `H.2` | Ceramic filtration |
| who_household | `H.3` | Ultrafiltration |
| who_household | `H.4` | Chemical disinfection |
| who_household | `H.5` | Boiling |
| who_household | `H.6` | Pasteurization |
| who_household | `H.7` | Biosand filtration |
| who_household | `H.8` | Ultraviolet light disinfection |
| who_household | `H.9` | Solar water disinfection |
| who_household | `H.10` | Fluoride removal filters |
| who_household | `H.11` | Arsenic removal filters |

## Stage ownership and limits

`included` is the candidate exclusion verdict; `reason` records its first exclusion. `kept` is calculated at finishing as `included AND duplicate_of IS NULL`. This output applies explicit abandonment/negative-quality exclusions and exact-coordinate observation links. Same-date reports collapse only when their stated source agrees. Multiple distinct latest sources leave ambiguous older reports separate; no observation is dropped. Cross-source finishing must recompute `duplicate_of`, `dup_rule` and `kept` under an agreed policy.

`country` and `region` use the same shared region keys through `water_core.regions.assign`. All shared polygons are searched regardless of the stated country. Original administrative names remain in raw/wpdx_record. Unmatched points remain NULL; source names are never used as region keys.

See [mapping rules and decisions](WPdx_mapping.md) and [before/after audit](WPdx_mapping_audit.md).
