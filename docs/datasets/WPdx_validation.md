# WPdx export validation (wpdx-shared-v3)

Artifact: `data/wpdx_basic.parquet`

Input **838,209**; valid **838,209**; rejected **0**; exported **838,209**. Older exact-coordinate observations are flagged, never dropped.

**PASS**: all 28 production shared columns in order with reference types; WPdx adds wpdx_record instead of OSM-only matched. Required fields, vocabularies and invariants pass production Table.conform for **838,209** actual exported records in batches. unique provisional record IDs; all geometries finite nonempty 2D Points with X=lon/Y=lat; exact exported values/provenance/NULL preservation; valid JSON.

GeoParquet 1.0.0, WKB, EPSG:4326. Bounding box: `[-140.739594, -88.99655615, 169.504188, 68.345]`. File size: 152,690,537 bytes.

Required unknowns use undetermined/conflicting/not_applicable. Sparse raw contains only non-null original survey fields; wpdx_record preserves the complete CSV record; evidence records rules. Country/region assignment uses the production polygons without a source-country restriction. row_id is only a snapshot key; WPdx+ can use a complete unique wpdx_id. Improved is not potable or household Basic/Limited/Safely Managed.

**Team review remains:** no exact shared feature types exist for kiosks/rainwater/surface-water collection; existing generic water_point mappings remain flagged in evidence, not silently presented as resolved. Borehole + tapstand follows the existing shared resolver (water_tap, conflicting JMP source, improved class); changing that source precedence needs team agreement. Within-source exact-coordinate links are provisional physical matches; cross-source deduplication is deferred. See WPdx_conversion_review.md.

## feature_type

| Value | Records |
|---|---:|
| water_well | 510,996 |
| water_point | 193,025 |
| water_tap | 120,763 |
| spring | 8,964 |
| water_works | 3,897 |
| storage_tank | 405 |
| water_tower | 159 |

## jmp_source

| Value | Records |
|---|---:|
| borehole | 304,665 |
| protected_well | 158,487 |
| undetermined | 115,577 |
| conflicting | 114,347 |
| public_tap | 61,884 |
| rainwater | 19,580 |
| surface_water | 19,079 |
| unprotected_well | 18,625 |
| piped | 13,685 |
| protected_spring | 7,596 |
| not_applicable | 4,461 |
| delivered | 206 |
| packaged | 17 |

## jmp_class

| Value | Records |
|---|---:|
| improved | 633,137 |
| undetermined | 147,900 |
| unimproved | 33,632 |
| surface_water | 19,079 |
| not_applicable | 4,461 |

## availability

| Value | Records |
|---|---:|
| functional | 592,386 |
| non_functional | 123,284 |
| undetermined | 67,338 |
| conflicting | 40,462 |
| seasonal | 14,739 |

## included

| Value | Records |
|---|---:|
| True | 818,522 |
| False | 19,687 |

## kept

| Value | Records |
|---|---:|
| True | 631,721 |
| False | 206,488 |

## reason

| Value | Records |
|---|---:|
| NULL | 818,522 |
| reported_not_potable | 14,671 |
| lifecycle:abandoned | 5,016 |

## dup_rule

| Value | Records |
|---|---:|
| NULL | 651,408 |
| wpdx_exact_coordinate_latest | 123,753 |
| wpdx_exact_coordinate_same_date_source | 63,048 |

## rule

| Value | Records |
|---|---:|
| clean_source | 324,763 |
| clean_source+exact_raw_source | 248,544 |
| clean_source+explicit_public_outlet | 79,655 |
| kiosk_collection | 66,014 |
| clean_source+exact_raw_source+incompatible_natural_sources_generic_object | 55,062 |
| clean_source+exact_raw_source+explicit_public_outlet | 19,703 |
| insufficient_source_evidence | 16,298 |
| exact_raw_source+explicit_public_outlet | 15,497 |
| explicit_public_outlet | 5,241 |
| exact_supply_structure | 4,461 |
| clean_source+exact_raw_source+exact_raw_component | 1,553 |
| clean_source+exact_raw_source+explicit_public_outlet+exact_raw_component | 667 |
| clean_source+kiosk_collection | 292 |
| clean_source+exact_raw_source+kiosk_collection | 260 |
| exact_raw_source | 199 |

## NULL counts

| Column | NULL records |
|---|---:|
| source | 0 |
| feature_id | 0 |
| name | 838,209 |
| observed | 0 |
| feature_type | 0 |
| layer | 0 |
| potable | 0 |
| jmp_source | 0 |
| jmp_class | 0 |
| who_source | 0 |
| who_intake | 0 |
| who_abstraction | 0 |
| who_treatment | 0 |
| who_distribution | 0 |
| who_household | 0 |
| availability | 0 |
| evidence | 0 |
| country | 22 |
| region | 22 |
| lon | 0 |
| lat | 0 |
| kept | 0 |
| included | 0 |
| reason | 818,522 |
| duplicate_of | 651,408 |
| dup_rule | 651,408 |
| raw | 0 |
| wpdx_record | 0 |
| geometry | 0 |
