# Preliminary population estimation assumptions

Snapshot of 2 November 2026, taken while the merged 100 m run was still in progress (190 of 237 countries had results; the USA and Russia were not finished). The sensitivity runs and mWater validation had not produced results, so none of these assumptions has been tested.

## Assumptions

| Step | Assumption | Value |
|---|---|---|
| Population | Spatial pattern comes from WorldPop, scaled to the JMP/UN national total | 100 m constrained raster, 2024 |
| Reference year | Every point is treated as existing in 2024 | No filter on observation date |
| Input points | OSM, mWater and WPdx are stacked with no matching across sources | 4.73M rows; 2.91M access points, 2.74M active |
| Working status | Only points marked non-functional count as closed; unknown and seasonal points count as fully active | Non-functional = 0 users |
| Catchment | People use a point within a straight-line radius, with no distance decay, roads or terrain | 1 km |
| Sharing | People covered by several active points are split equally among them, whatever the point type | Equal split |
| Who depends on a point | The share of local people using that class of source, from JMP ladders | See below |
| Capacity cap | Users can't exceed the design capacity for the point type | Tap 250, well 300 (500 high), open well or spring 400 |
| Network assets | Tanks, towers and similar assets get people within 2 km × piped share | Low-confidence proxy, kept out of the access-point total |
| Not estimated | Open reservoirs, duplicate or excluded rows, and rows with no country | Left blank |

Estimate for each access point:

`min(capacity, shared people within 1 km × dependent share)`

## Dependent share

| Source class | Dependent share |
|---|---|
| Piped public point | Improved × off-premises fraction |
| Non-piped improved | Improved × non-piped fraction |
| Unimproved | Unimproved share |
| Surface water | Surface water share |
| Undetermined | Improved × off-premises fraction + unimproved |

- **Geographic detail:** the improved, unimproved and surface water shares use the ADM2 ladder, falling back to ADM1 and then national. The off-premises and non-piped fractions are always national, split by urban and rural.
- **Sub-national pattern:** 49 countries have a DHS pattern so far; 122 are urban/rural only.
- **Urban/rural:** ~1 km blocks are ranked by density until they match the JMP urban share.
- **Range:** low uses the low cap. High uses the high cap and no sharing. It is a scenario range, not a confidence interval.

## Weakest assumptions

| Assumption | Evidence | Likely effect on the total |
|---|---|---|
| Unknown status counts as working | Unknown for 98.9% of mWater, 97.2% of OSM and 47.7% of WPdx points | Too high |
| All points are current | 99% of mWater and 97.5% of OSM points have no date; 29.5% of WPdx points predate 2015 | Too high |
| No matching across sources | 13.5% of active points share an ~11 m cell with another; 122,885 cells mix sources | Too high, but mainly where caps bind, because sharing already splits people between copies |
| Equal split across point types | A tap and a well nearby each get half the people before their class share is applied | Too low where types mix |
| Every well is a handpump | The source technology field isn't used, so motorised pumps (cap 1,000) and kiosks are effectively never applied | Too low for high-yield points |
| Reported figures are ignored | Only 1.7% of mWater points have a reported `pop_served`, and it is used only for validation | Unknown until validation runs |

## Numbers so far

These cover the 190 countries with results and will change.

| Measure | Result |
|---|---|
| Access-point users, central (range) | 151M (151–582M) |
| OSM-only run, same countries | 33M |
| JMP population collecting water off premises | 1.63B |
| Mapped points as a share of JMP | 9.3% (country median 7.8%) |
| Points where the capacity cap decides the result | 7.1% |

- **Coverage gap:** mapped points account for about a tenth of the JMP off-premises population, so the total is not global coverage. Missing points are probably a big part of the gap, but the low-bias assumptions above also contribute.
- **Range:** the low end is almost the same as the central estimate because caps rarely bind, so it understates the downside.

## Code

- Per-point logic: [feature_estimates.py](../src/popserved/feature_estimates.py)
- Caps and their sources: [capacity_defaults.yaml](../src/popserved/reference/capacity_defaults.yaml)
