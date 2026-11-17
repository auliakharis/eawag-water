# merge_pipeline

Links the drinking-water datasets of every source into one table ([../README.md](../README.md)). Each source
pipeline delivers its dataset already deduplicated within itself; the merge adds the duplicates across sources and
trusts the sources' own flags.

```
derived/<source>/features/<area or world>/drinking_water.parquet   every source found (world: read for the area)
  ──conform──▶ shared DrinkingWater columns (source columns such as OSM `matched` are dropped)
  ──match────▶ cross-source duplicates among kept records
  ───────────▶ derived/merged/features/<area>/drinking_water.parquet   every input row, flagged
               derived/merged/features/<area>/candidates.parquet       pairs to review
               outputs/merged/<area>/drinking_water/                   kept.csv, matches.csv, distances.png
```

```bash
python -m merge_pipeline check --area world   # inputs found, columns, writable folder, free space
python -m merge_pipeline run --area world     # or africa, ...: a world dataset is read for the area's countries
bash slurm/submit.sh merge_pipeline/slurm/pipeline.sbatch   # on the cluster ($WATER_AREA)
```

## Rules (`config.py`, `water_core.drinking_water.MATCH_GROUP`)

- **Who takes part**: kept records of different sources whose feature types share a match group. Point water
  sources (`water_well`, `water_point`, `water_tap`, `drinking_water_point`, `spring`, `other_with_drinking_water`)
  form one group, since datasets type the same object differently; every other type is its own group.
- **Linking (stars)**: sources in rank order (`SOURCES`: osm, wpdx, mwater; unlisted sources last). Every record of
  the best-ranked source represents a cluster; each record of a later source joins the nearest representative of an
  earlier source within `NEAR_M` (10 m, great-circle), else represents a cluster itself for the later sources.
  Distances are always to the representative, so nothing chains through members.
- **Extras**: a record joining a cluster that already holds a record of its source joins only if it has the
  feature type of that source's nearest member and was not observed on the same day (both fully stated dates): two
  records of one source and day are two points of one survey. Records of a source are assigned nearest first.
- **Duplicates**: the joined records get `duplicate_of` = the representative and `dup_rule` = `cross_source_near_10m` (extras: `cross_source_near_10m_extra`);
  their own within-source duplicates are re-pointed to the representative, keeping their rule. `kept` is recomputed.
- **Candidates**: pairs within `CANDIDATE_M` (50 m) of records still kept are listed (`schema.Candidate`: both ids,
  sources, types, `distance_m`; a = the better-ranked source), not flagged: within `NEAR_M` the refused extras,
  beyond it the pairs too far apart to flag.
- Nothing is dropped: the merged table has the rows of all inputs.

| Module | Role |
|---|---|
| `config.py` | source rank, radii, input discovery |
| `check.py` | preflight |
| `match.py` | pairs, star linking, candidates, `combine` |
| `schema.py` | the candidates table |
| `pipeline.py` | read, combine, write, report |
| `report.py` | kept counts per source and country, matches by source and type pair, distance histogram |

World (OSM 2.9 M + WPdx 0.8 M rows): ~1 min, peak memory ~11 GB (the job asks for 16 GB).
