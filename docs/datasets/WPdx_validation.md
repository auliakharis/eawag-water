# WPdx-Basic export validation

Artifact: `data/processed/wpdx_basic.parquet`

Input **838,209**; valid **838,209**; rejected **0**; exported **838,209**. No deduplication.

**PASS**: exact reference 29-column names/order/types including WGS84 geometry; unique provisional record IDs; all geometries finite nonempty 2D Points with X=lon/Y=lat; exact exported values/provenance/NULL preservation; valid JSON.

GeoParquet 1.0.0, WKB, EPSG:4326. Bounding box: `[-140.739594, -88.99655615, 169.504188, 68.345]`. File size: 101,216,099 bytes.

Provisional: row_id uniqueness is verified only in this snapshot; stability across exports is unconfirmed. WGS84 is assumed from WPdx decimal-degree coordinates; no reprojection. Source classes are conservative, based on cleaned WPdx labels; improved does not mean potable or establish household service. Ambiguous combinations remain water_point with NULL JMP fields. Detailed WHO classes, inclusion flags and duplicate decisions remain unresolved. See WPdx_mapping.md for exact rules.

## feature_type

| Value | Records |
|---|---:|
| water_well | 566,026 |
| water_point | 205,367 |
| water_tap | 61,884 |
| spring | 4,932 |

## jmp_source

| Value | Records |
|---|---:|
| borehole | 304,591 |
| NULL | 218,675 |
| protected_well | 182,370 |
| public_tap | 61,884 |
| unprotected_well | 19,697 |
| rainwater | 19,237 |
| surface_water | 15,309 |
| piped | 12,426 |
| protected_spring | 3,857 |
| delivered | 163 |

## jmp_class

| Value | Records |
|---|---:|
| improved | 584,545 |
| NULL | 218,658 |
| unimproved | 19,697 |
| surface_water | 15,309 |

## availability

| Value | Records |
|---|---:|
| Non-Functional | 551,313 |
| Functional, needs repair | 97,233 |
| Functional, not in use | 94,402 |
| Functional | 72,157 |
| Non-Functional, dry season | 14,739 |
| Abandoned/Decommissioned | 5,016 |
| Others | 3,349 |

## rule

| Value | Records |
|---|---:|
| borehole | 304,591 |
| protected_well | 182,370 |
| ambiguous_or_unmapped | 158,215 |
| undefined_well | 59,368 |
| piped_public_tap | 41,146 |
| technology_public_tap | 20,738 |
| unprotected_well | 19,697 |
| rainwater | 19,237 |
| surface_water | 15,309 |
| piped | 12,426 |
| protected_spring | 3,857 |
| undefined_spring | 1,075 |
| delivered | 163 |
| packaged | 17 |

## NULL counts

| Column | NULL records |
|---|---:|
| source | 0 |
| feature_id | 0 |
| name | 838,209 |
| observed | 0 |
| feature_type | 0 |
| layer | 0 |
| potable | 838,209 |
| jmp_source | 218,675 |
| jmp_class | 218,658 |
| who_source | 838,209 |
| who_intake | 838,209 |
| who_abstraction | 838,209 |
| who_treatment | 838,209 |
| who_distribution | 838,209 |
| who_household | 838,209 |
| availability | 0 |
| evidence | 838,209 |
| country | 0 |
| region | 17 |
| lon | 0 |
| lat | 0 |
| kept | 838,209 |
| included | 838,209 |
| reason | 838,209 |
| duplicate_of | 838,209 |
| dup_rule | 838,209 |
| raw | 0 |
| matched | 0 |
| geometry | 0 |
