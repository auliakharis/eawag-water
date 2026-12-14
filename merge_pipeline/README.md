# merge_pipeline

Links the drinking-water datasets of every source into one table ([../README.md](../README.md)). Each source
pipeline delivers its dataset already deduplicated within itself; the merge adds the duplicates across sources and
trusts the sources' own flags.

```
derived/<source>/features/<area or world>/drinking_water.parquet   every source found (world: read for the area)
  ──conform──▶ shared DrinkingWater columns (source columns such as OSM `matched` are dropped)
  ──match────▶ cross-source duplicates among kept records
  ──photos───▶ photo checks of mWater records (vlm_results.csv, optional) on the kept record they show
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

## Photo checks (`photos.py`)

`$WATER_DATA/vlm_results.csv` (`config.PHOTOS`; optional): photos of mWater records classified by a vision-language
model. A photo describes its record's kept representative: the record itself, or the record of another source it
was merged into (a WPdx point merged with an mWater record gets that record's photo).

- **Photo columns** (`schema.Photo`) of each kept record with photos: `photo_check` (verified: one shows a water
  point; flagged: none does), `photo_id`, `photo_shows`, `photo_conf` of the photo used (usable first, then the most
  confident), `photo_refined`.
- **Open attributes filled** from a usable photo (not flagged, class probability ≥ `PHOTO_MIN_CONF` = 0.8), read as
  one more statement about the object and resolved by water_core's rules (`PHOTO`: photo class → type, sources, WHO
  codes): a public tap gives `water_tap`, `public_tap`, improved, WHO D.4/D.5, as a record stating one would; a hand
  pump `water_well`, improved (borehole or protected dug well: `jmp_source` conflicting) and WHO A.11 (the model's
  hand-pump class). Only what the record leaves open: `feature_type` if generic (`water_point`,
  `drinking_water_point`, `other_with_drinking_water`), `jmp_source` / `jmp_class` if the class is undetermined,
  `who_*` components that are undetermined. A photo contradicting the record's stated category fills nothing.
  `photo_refined` lists the filled columns; `evidence` gets `photo: <class> (<probability>, <photo id>)`.
- Duplicates keep their own attributes. Classes stating nothing: kiosk, tank / reservoir, network parts, no water
  point, documents, people, unclear.

Africa (2026-11-17, 60 k checks): 55.9 k kept records with photos (993 flagged), 44.2 k usable; JMP class filled on
4.3 k (improved), type made specific on 27.5 k, WHO A.11 on 399.

| Module | Role |
|---|---|
| `config.py` | source rank, radii, input discovery |
| `check.py` | preflight |
| `match.py` | pairs, star linking, candidates, `combine` |
| `photos.py` | photo checks: photo columns, open attributes filled |
| `schema.py` | the merged table's photo columns (`Merged`), the candidates table |
| `pipeline.py` | read, combine, write, report |
| `report.py` | kept counts per source and country, matches by source and type pair, distance histogram |

World (OSM 2.9 M + WPdx 0.8 M rows): ~1 min, peak memory ~11 GB (the job asks for 16 GB).
