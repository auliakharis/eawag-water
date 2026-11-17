# WPdx before/after mapping audit

Baseline: `wpdx_basic.parquet`. Shared result: `wpdx_basic.parquet`. **838,209 rows each.**

Filled counts mean non-NULL. Supported counts exclude markers and check the shared vocabulary/format; they do not establish truth or current service. A required `undetermined` value fills the schema without increasing known information. Before IDs/dates/admin names and availability were not in the common format.

| Field | Filled before | Filled after | Supported before → after | NULL after | Unknown / conflict / N.A. after | Confidence |
|---|---:|---:|---:|---:|---|---|
| source | 838,209 (100.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | high |
| feature_id | 838,209 (100.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | conditional |
| name | 0 (0.0%) | 0 (0.0%) | 0 → 0 | 838,209 | 0 / 0 / 0 | review |
| observed | 838,209 (100.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | conditional |
| feature_type | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | conditional |
| layer | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | conditional |
| potable | 0 (0.0%) | 838,209 (100.0%) | 0 → 14,672 | 0 | 823,537 / 0 / 0 | conditional |
| jmp_source | 619,534 (73.9%) | 838,209 (100.0%) | 619,534 → 603,824 | 0 | 115,577 / 114,347 / 4,461 | conditional |
| jmp_class | 619,551 (73.9%) | 838,209 (100.0%) | 619,551 → 685,848 | 0 | 147,900 / 0 / 4,461 | conditional |
| who_source | 0 (0.0%) | 838,209 (100.0%) | 0 → 612,886 | 0 | 167,040 / 58,283 / 0 | conditional |
| who_intake | 0 (0.0%) | 838,209 (100.0%) | 0 → 498,610 | 0 | 280,917 / 58,682 / 0 | conditional |
| who_abstraction | 0 (0.0%) | 838,209 (100.0%) | 0 → 408,532 | 0 | 429,677 / 0 / 0 | conditional |
| who_treatment | 0 (0.0%) | 838,209 (100.0%) | 0 → 0 | 0 | 838,209 / 0 / 0 | high |
| who_distribution | 0 (0.0%) | 838,209 (100.0%) | 0 → 201,534 | 0 | 636,675 / 0 / 0 | conditional |
| who_household | 0 (0.0%) | 838,209 (100.0%) | 0 → 0 | 0 | 838,209 / 0 / 0 | high |
| availability | 838,209 (100.0%) | 838,209 (100.0%) | 0 → 730,409 | 0 | 67,338 / 40,462 / 0 | conditional |
| evidence | 0 (0.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | high |
| country | 838,209 (100.0%) | 838,187 (100.0%) | 0 → 838,187 | 22 | 0 / 0 / 0 | conditional |
| region | 838,192 (100.0%) | 838,187 (100.0%) | 0 → 838,187 | 22 | 0 / 0 / 0 | conditional |
| lon | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | high |
| lat | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | high |
| kept | 0 (0.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | conditional |
| included | 0 (0.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | review |
| reason | 0 (0.0%) | 19,687 (2.3%) | 0 → 19,687 | 818,522 | 0 / 0 / 0 | review |
| duplicate_of | 0 (0.0%) | 186,801 (22.3%) | 0 → 186,801 | 651,408 | 0 / 0 / 0 | conditional |
| dup_rule | 0 (0.0%) | 186,801 (22.3%) | 0 → 186,801 | 651,408 | 0 / 0 / 0 | conditional |
| raw | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | high |
| wpdx_record | 0 (0.0%) | 838,209 (100.0%) | 0 → 838,209 | 0 | 0 / 0 / 0 | high |
| geometry | 838,209 (100.0%) | 838,209 (100.0%) | 838,209 → 838,209 | 0 | 0 / 0 / 0 | high |

Full rules, remaining-NULL reasons and percentages: `outputs/wpdx_mapping/field_audit.csv`. Unresolved source/technology combinations, ordered by frequency: `outputs/wpdx_mapping/unresolved_combinations.csv`.
