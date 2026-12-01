# Definitions for the unified water database: population served

This document fixes what "population served" and related terms mean in the unified database, so that
records harmonised from different sources (household surveys, censuses, utility reports, regulators,
water-point inventories) can be added and compared. Code lists live in YAML under
`src/popserved/reference/` and are rendered in [vocabularies.md](vocabularies.md).

Sources are cited as **[CQ]** JMP (2018) *Core questions on drinking water, sanitation and hygiene for
household surveys*, **[M17]** JMP (2018) *Methodology: 2017 update & SDG baselines*, **[WC]** WHO (2025)
*Compendium of drinking-water systems and technologies from source to consumer*, **[SPH]** Sphere Handbook
(2018).

## 1. Three meanings of "population served"

The same words describe three different quantities. The database stores them in separate fields and
never adds one to another.

| Term | Unit of record | Definition | Typical source |
|---|---|---|---|
| **Population using a service level** | area × year (country, admin unit, grid cell, service area) | Number of people whose *main* drinking-water source meets a rung of the JMP service ladder. | JMP estimates × UN population; downscaled with WorldPop |
| **Population using a supply type** | area × year | Number of people whose main source is of a given type: piped, non-piped improved, unimproved, surface water; or a specific source type such as borehole. | same |
| **System population served** | system × year (utility, scheme, kiosk, water point) | Number of people who obtain their main drinking water from that system in the reference year. | utility/regulator reports, connections, volumes, inventories, models |

Rules for **system population served**:

1. **Main source only.** A person is counted for the system that provides their main drinking-water
   source, as in [CQ] W1. Secondary or seasonal sources are recorded separately (`secondary_population`)
   and are never added to the main count. This is what lets system counts add up without double counting.
2. **Indirect users count.** People collecting from the system's public taps, kiosks or a neighbour's
   connection are served by that system.
3. **Functional systems only.** A system or point that was not functional in the reference year serves
   0 people. Its design capacity is kept in `capacity`.
4. **Reference year.** Every count carries the year it refers to; reported figures are not carried
   forward.
5. **Range and provenance.** Every count carries `population_served_low/high`, a `method` and a
   `confidence` class (section 5).

Three related quantities are kept distinct from population served:

| Term | Definition |
|---|---|
| **Design capacity** | Maximum number of users a system or point can supply at its design yield, e.g. 250 people per tap or 500 per handpump [SPH]. An upper bound, not a count. |
| **Catchment population** | People living within a set distance of a point (default 1 km, the WPdx convention), whatever source they use. |
| **Service-area population** | People living inside a network's service-area polygon, whether or not they are connected. |

## 2. Service levels (JMP ladders)

The JMP ladders are the common yardstick for every service-level count. Rungs are mutually exclusive
and together cover the whole population of an area [CQ Table 1].

**Drinking water**

| Rung | Criteria |
|---|---|
| Safely managed | Improved source, accessible on premises, available when needed, free from faecal (E. coli) and priority chemical (arsenic, fluoride) contamination |
| Basic | Improved source, collection time no more than 30 minutes for a round trip including queuing; not safely managed |
| Limited | Improved source, collection time over 30 minutes |
| Unimproved | Unprotected dug well or unprotected spring |
| Surface water | River, dam, lake, pond, stream, canal or irrigation canal |

Notes:
- **Improved** sources can deliver safe water by design and construction. They are piped water,
  boreholes, protected wells and springs, rainwater, and packaged or delivered water [CQ Table 2].
- **The source is the point of collection, not where the water comes from.** Piped water from a surface
  reservoir counts as piped [CQ Table 2 note 1].
- **On premises:** within the dwelling, yard or plot, or zero collection time. In countries where most
  people use piped water and location data are missing, all piped water and 50% of non-piped improved
  water are taken to be on premises [M17 2.3].
- **Available when needed:** sufficient water in the last month, or water available at least 12 hours a
  day or 4 days a week [M17 2.3].
- **At least basic** = safely managed + basic. It is used whenever safely managed cannot be estimated.

Sanitation and hygiene follow the same structure; see [vocabularies.md](vocabularies.md).

## 3. Areas

| Term | Definition in the database |
|---|---|
| **Urban / rural (national)** | The country's own definition, through the UN *World Urbanization Prospects* urban share carried in the JMP files. |
| **Urban / rural (grid)** | ~1 km blocks are classed urban, densest first, until they hold the national urban share. This keeps grid totals consistent with the national definition (recorded density threshold: about 2,800 people/km² for Kenya in 2024). |
| **Admin units** | geoBoundaries gbOpen polygons. The boundary edition and its licence are stored with each output. |
| **Service area** | Polygon served by a network, as supplied by the utility or regulator. |

## 4. Systems and technologies (WHO Compendium)

A system record describes the chain from source to consumer using the six functional groups of [WC]:
source (S), intake (I), abstraction (A), treatment (T), distribution and transport (D), and household
treatment and safe storage (H). Each record carries:

- `system_template`: one of the 9 WHO system templates (e.g. *S6 High-quality groundwater*, *S2 Centralized surface water treatment*)
- `technologies`: compendium codes per component, e.g. `["S.2", "I.6", "A.4", "D.4"]`
- `management`: household managed, community managed, professionally managed or hybrid [WC X.1]
- `configuration`: centralized, decentralized or mixed
- `source_type`: the JMP household-facing source type(s) the system delivers (mapping in `who_systems.yaml`)

## 5. Field dictionary for system records

| Field | Unit | Meaning |
|---|---|---|
| `system_id`, `iso3`, `year` | | Identity and reference year |
| `system_kind` | | `piped_network`, `water_point`, `kiosk`, `household_supply` |
| `source_type` | | Harmonised JMP source id (e.g. `borehole_tubewell`) |
| `technology` | | Technology label; mapped to a capacity class |
| `functional` | bool | Functional in the reference year |
| `reported_population` | persons | As reported by the provider |
| `residential_connections` | count | Active household connections |
| `households_per_connection` | ratio | Households sharing a connection (default 1.0) |
| `public_taps` | count | Public taps or standpipes of the system |
| `domestic_volume_m3_day` | m³/day | Volume delivered to domestic users after losses |
| `service_area_population` | persons | People living in the service-area polygon |
| `catchment_population` | persons | People within 1 km of the point |
| `shared_catchment_population` | persons | Catchment population split between the functional points that cover it |
| `secondary_population` | persons | People using the system as a secondary or seasonal source (never added to population served; not estimated yet) |
| `capacity` | persons | Design capacity, from technology defaults |
| `population_served` (`_low`, `_high`) | persons | Selected estimate and its range |
| `method` | | `reported`, `connections`, `volume`, `catchment`, `service_area`, `technology`, `non_functional` |
| `confidence` | | `A_reported`, `B_derived`, `C_modelled`, `D_default` |
| `flags` | | Plausibility checks, e.g. `reported_exceeds_3x_capacity`, `reported_vs_derived_factor_gt_2`, `functionality_unknown` |

Method order, applied record by record (the first method with inputs wins; every candidate is kept):

1. **Reported:** taken as given, then checked against the other evidence.
2. **Connections:** connections × household size (UN DESA 2026) × households per connection, plus public taps × 250 users per tap [SPH].
3. **Volume:** domestic volume ÷ per-capita use. Standpipes use 20–30 L/person/day; household connections use 100–400 L/person/day [WC D.4, D.5].
4. **Catchment:** min(capacity, shared catchment population).
5. **Service area:** service-area population × JMP piped share for that urban/rural area and year.
6. **Technology default:** design capacity. This is an upper bound and gets the lowest confidence.

## 6. Consistency rules

- System counts for a country, area and supply type should not exceed the JMP control total for that
  cell. `systems.reconcile` reports the bottom-up ÷ top-down ratio:
  - below 1 means systems are missing from the inventory;
  - above 1 means double counting or inflated reported figures.
- Service-level counts for any set of admin units or grid cells must add up to the national JMP totals.
  The downscaling enforces this exactly.
