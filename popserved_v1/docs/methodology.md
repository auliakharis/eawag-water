# Methodology and validation

How each number in `popserved` is produced, and how far it was checked against published figures.
Validation outputs are in `reports/`; rerun them with `popserved validate`,
`scripts/validate_downscaling_ken.py` and `scripts/kenya_case_study.py`.

## 1. Country estimates: re-implementing the JMP rules (`jmp_rules.py`)

The JMP estimates each indicator separately for urban and rural areas from national data points
(surveys, censuses, administrative data), then weights the two by UN population [M17 §3]:

| Rule | Behaviour |
|---|---|
| Interpolation | Ordinary least squares if the data points span at least 5 years; otherwise a simple average |
| Extrapolation | 2 years beyond the first and last data points, only with at least 2 points; bounded to 0–100 |
| Extension | The outermost value is held constant for 4 more years, or indefinitely if it is at least 99.5% or at most 0.5% |
| Subsets | Piped is capped at improved and held constant over every year that improved is estimated |
| Ratios | Collection time within 30 minutes, on premises, available and quality are ratios among improved users, held constant over every year that improved is estimated |
| Safely managed | Minimum of (improved × on-premises ratio, improved × availability ratio, improved × quality ratio); the minimum of the two available if on-premises or availability is missing; no estimate without quality |
| National | Urban and rural weighted by population; ratios available only nationally are applied to the weighted improved share |

Three behaviours are needed to reproduce the 2025 files but are not spelled out in the 2017 methodology:
- Ratios are held constant over every year that improved is estimated.
- Missing surface water is treated as 0 when computing unimproved.
- Basic hygiene is not capped by the facility indicator.

**Validation:** 20 countries were re-estimated from the *Data Summary* tabs of their country files and
compared with the published world file: AFG, BGD, COL, ETH, GHA, IDN, IND, KEN, KHM, MEX, MNG, MOZ, NGA,
NPL, PAK, PER, SEN, TZA, UGA, ZMB.

| Indicator | Country-years | Matched | Mean abs. error (pp) | Max error (pp) |
|---|---|---|---|---|
| Safely managed water | 1,325 | 100% | 0.0008 | 0.33 |
| At least basic water | 1,500 | 100% | 0.0011 | 0.55 |
| Surface water | 1,468 | 100% | 0.0003 | 0.25 |
| At least basic sanitation | 1,500 | 100% | 0.0038 | 1.26 |
| Basic hygiene | 979 | 100% | 0.0000 | 0.00 |

The full table is in `reports/validation_rules_summary.csv`. In practice, new or re-harmonised survey data
points can be pushed through the same rules and give estimates comparable to the JMP's.

## 2. From shares to people (`served.py`)

people = share ÷ 100 × area population. Total population is UN WPP 2024 and the urban share is UN WUP
2018, as carried in the JMP files.

Basic is derived as at least basic − safely managed. Every complete ladder is checked to sum to 100%
(0 violations across 232 countries × 25 years × 3 areas).

## 3. Regional and global aggregation (`aggregate.py`)

Countries without an estimate are imputed with the population-weighted mean of their M49 level-2 region,
which is what the JMP calls the master region. This reproduces the JMP regional figures much better than
SDG regions do: safely managed water mean error 0.38 vs 3.6 pp.

Coverage thresholds:
- Basic-type indicators need actual data for at least 50% of the population.
- Safely-managed elements need at least 30% of the population that uses improved sources.

Safely managed water is aggregated element by element and then the minimum is taken, as the JMP does.

| Indicator (8 SDG regions + World, 2000–2024) | Mean abs. error (pp) | Max (pp) |
|---|---|---|
| At least basic water | 0.005 | 0.14 |
| Surface water | 0.001 | 0.02 |
| Safely managed water, urban / rural | 0.088 / 0.013 | 0.83 / 0.09 |
| Safely managed water, total | 0.38 | 12.0 (one region where the JMP uses national-only elements) |
| At least basic sanitation | 0.005 | 0.11 |
| Safely managed sanitation | 1.6 | 8.1 (simplified: sewer/on-site split not reproduced) |
| Basic hygiene | 2.2 | 8.5 (JMP hygiene aggregation rules not yet reproduced) |

**World, 2024:**
- Safely managed drinking water: 73.71%, against 73.67% published. That is 2.11 billion people without it,
  against the JMP headline of 2.1 billion.
- Surface water: 106 million people, the same as the JMP headline.

## 4. Sub-national and gridded estimates (`downscale.py`, `spatial.py`)

The goal is people by service level for any area while keeping the JMP national urban and rural totals
exact. The table zone × urban/rural × rung is fitted by iterative proportional fitting (a log-linear model)
to three inputs:

1. **Population by zone × urban/rural:** a single pass over the WorldPop R2025A 100 m grid. Its ~1 km
   blocks are classed urban by density until they hold the UN urban share.
2. **JMP national urban and rural shares** for the target year.
3. **A sub-national survey pattern,** expressed as each zone's odds relative to what its urban/rural mix
   alone would give. Without survey data every zone takes the national urban/rural shares.

Shares are uniform inside each zone × urban/rural cell. Any polygon's population served is therefore a
sum of WorldPop counts × cell shares (`query.served_within`, about 10 ms per query).

**Out-of-sample test (Kenya, 2022).** County shares were predicted from JMP 2022 plus an older or
coarser pattern and compared with the KDHS 2022 county estimates. Errors are mean absolute differences
over 47 counties:

| Pattern used | At least basic: error (pp) | Pearson r | Surface water: error (pp) | Pearson r |
|---|---|---|---|---|
| Urban/rural only | 14.5 | 0.19 | 11.2 | 0.39 |
| 8 provinces, KDHS 2014 | 12.0 | 0.54 | 11.0 | 0.40 |
| 8 provinces, KDHS 2022 | 12.3 | 0.52 | 10.0 | 0.56 |
| 47 counties, KDHS 2022 (in-sample ceiling) | 4.9 | 0.93 | 5.0 | 0.99 |

What this shows:
- Sub-national survey data roughly triples the correlation.
- An 8-year-old province pattern works as well as a current one.
- The remaining error is variation between counties within the same province.

So the production run uses the KDHS 2022 county pattern. Sub-counties and 1 km cells then differ only
through their urban/rural mix within the county. Covariates such as water-point density or distance to a
network are the next step.

**Note on survey numbers:** DHS "unimproved" (`WS_SRCE_P_NIM`) includes surface water, which is the MDG
convention. It is converted to the JMP ladder before use.

## 5. System-level estimates (`systems.py`)

See [definitions.md §5](definitions.md) for the method order. Kenya test on 21,953 WPdx+ water points
(`scripts/kenya_case_study.py`):

- 3,425 points are functional (Functional or Functional, needs repair). The rest serve 0.
- People within 1 km of each point, from WorldPop rescaled to WPP, correlate with WPdx's own
  `local_population` at r = 0.90.
- Served estimates, min(capacity, shared catchment), correlate with WPdx `served_population` at r = 0.51,
  with a median ratio of 0.85. Totals are 1.04 M against WPdx's 2.2 M. WPdx splits overlapping catchments
  and counts "functional, not in use" points differently.

**Reconciliation with JMP control totals.** Functional rural non-piped improved points account for 0.89 M
people, against 17.4 M JMP users: a ratio of 0.05. The Kenyan WPdx+ inventory therefore covers only a small
share of the points in use. Bottom-up inventories should not be summed to national figures. They should
be scaled to, or reported against, the top-down totals.

## 6. Label harmonisation (`crosswalk.py`, `vocab.py`)

The 20 JMP country files record how each national survey's response labels were classified. Pooling them
gives 1,356 water and 1,104 sanitation labels with the JMP category assigned to each
(`reference/jmp_label_crosswalk_*.csv`).

New labels are matched in this order:
1. exact synonym;
2. exact crosswalk label;
3. ordered keyword rules, with Portuguese, Spanish and French terms translated first;
4. longest synonym contained in the label.

Without the crosswalk, the rules alone reproduce the JMP classification for 93.4% of water and 87.5% of
sanitation label uses. This counts labels the JMP classifies consistently, and excludes "other", which the
JMP resolves case by case.

## 7. Known limitations

- Safely managed sanitation and hygiene aggregates are approximations (see §3).
- Downscaling has no within-county covariates yet. 1 km cells differ only through urban/rural status.
- The grid urban classification is density based. It matches the national urban share but not national
  urban boundaries.
- Capacity defaults are generic (Sphere/WHO). Country-specific usage caps, as WPdx uses, should replace
  them where known.
- Water-point inventories are incomplete and stale. Population served by points measures the inventory as
  much as the service.
