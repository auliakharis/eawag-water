"""Statistics and mapping tables of a harmonized WPdx output (`python -m wpdx_pipeline audit`), for the report.

Everything is computed, nothing restated: assigned values come from executing `wpdx_mapping.classify` /
`status_mapping` on every dictionary entry; record counts come from the harmonized output, mostly from the rule tokens
the mapping writes into `evidence`. `RULES` adds only what code cannot state (rationale, rule type), keyed by those
tokens; tests check that every token the mapping can emit is documented here.

out/  summary.csv                 dataset size, coverage, filtering, duplicates, geography, provenance
      missingness.csv             every raw CSV column: non-empty and missing records
      distributions.csv           original WPdx categories and harmonized values: records, kept
      coverage.csv                per target column: specific value / undetermined / conflicting / not_applicable
      rules.csv                   harmonization and modelling-assumption table (one row per rule), records affected
      categorical_mappings.csv    every recognized label executed through classify, records stating it
      status_cases.csv            status rules executed through status_mapping
      observed_combinations.csv   every observed source/technology combination and its outputs
      country_disagreements.csv   assigned country vs WPdx's stated country, where they differ
      wpdx_tables.tex             report tables (booktabs, array): summary and rules by group
"""

import csv
import hashlib
import re
import tempfile
from pathlib import Path

import duckdb
import numpy as np
import pycountry

from water_core.columns import Marker

from . import wpdx_mapping as m
from .convert_wpdx import quote

MARKERS = [str(x) for x in Marker]
OUTPUTS = ["feature_type", "layer", "jmp_source", "jmp_class", "who_source", "who_intake", "who_abstraction",
           "who_treatment", "who_distribution", "who_household"]  # fmt: skip
CLASSIFY_INPUTS = ["water_source_clean", "water_tech_clean", "water_source_category", "water_tech_category",
                   "#water_source", "#water_tech"]  # fmt: skip
NEAR_M = 5  # water_core.drinking_water.DEDUP: same-type records within 5 m


def token(name: str) -> str:
    """SQL: the classification rule (evidence) contains this token."""
    return f"list_contains(string_split(rule, '+'), '{name}')"


# Rule types: source = explicit WPdx statement transformed; assumption = modelling decision; ambiguity = unresolved,
# kept visible as a marker, flag or NULL. Columns: id, group, WPdx attribute, condition / dependencies, target,
# assigned value, precedence / fallback, rationale, type, implementation, SQL predicate on the output (`w`).
RULES = [
    # identity, location, time
    ("id_row", "identity", "row_id", "complete and unique in the file", "source, feature_id",
     "wpdx, wpdx:<row_id>", "wpdx_id (WPdx+) if complete and unique", "Basic has no stable facility id; row_id is the export's record key", "assumption", "harmonize_shared", "TRUE"),
    ("coordinates", "location", "#lat_deg, #lon_deg", "finite numbers within ±90 / ±180", "lon, lat, geometry",
     "WGS84 Point(lon, lat)", "otherwise rejected (not exported)", "only numeric validity is checkable; location accuracy is not", "source", "build_pipeline", "TRUE"),
    ("region_assign", "location", "coordinates", "inside a shared admin polygon", "country, region",
     "ISO 3166 keys of the polygon", "polygon order breaks overlaps; stated country never restricts the search", "same regions and rules as every source (water_core.regions)", "source", "assign_regions", "country IS NOT NULL"),
    ("region_none", "location", "coordinates", "outside every shared polygon", "country, region", "NULL",
     "", "no key is inferred from administrative names", "ambiguity", "assign_regions", "country IS NULL"),
    ("country_disagree", "location", "clean_country_id", "assigned country differs from WPdx's stated country", "country",
     "assigned (geometric) country", "kept; stated country stays in wpdx_record", "coordinate errors or border cases; needs upstream correction", "ambiguity", "assign_regions", "country_disagrees"),
    ("observed", "time", "#report_date", "parseable timestamp, or YYYY / YYYY-MM", "observed",
     "ISO date as precise as stated", "invalid or missing: NULL", "dates as stated, no imputation", "source", "harmonize_shared", "date_flag = 'parsed'"),
    ("date_historical", "time", "#report_date", "before 2000", "observed, evidence.date_flag",
     "kept, flagged historical_date_review", "", "old surveys are history, not current state", "ambiguity", "harmonize_shared", "date_flag = 'historical_date_review'"),
    ("date_placeholder", "time", "#report_date", "1900-01-01", "observed, evidence.date_flag",
     "kept, flagged suspected_placeholder_review", "", "likely a placeholder date", "ambiguity", "harmonize_shared", "date_flag = 'suspected_placeholder_review'"),
    ("name_null", "identity", "(none)", "no field is confirmed as a point name", "name", "NULL",
     "", "notes and admin names are not names", "source", "build_pipeline", "name IS NULL"),
    # sources and object type
    ("clean_source", "classification", "water_source_clean", "label in SOURCE", "jmp_*, who_source/intake, feature_type",
     "the label's Source", "joint with an exact raw source", "WPdx's cleaned source category", "source", "classify", token("clean_source")),
    ("exact_raw_source", "classification", "#water_source", "exact label in RAW_SOURCE (case-insensitive)", "jmp_*, who_source/intake, feature_type",
     "the label's Source", "joint with the cleaned source; no fuzzy matching", "the survey's own statement", "source", "classify", token("exact_raw_source")),
    ("clean_source_artefact", "classification", "water_source_clean, #water_source", "raw spring label and the cleaned label WPdx assigns it in every record (CLEANING_ARTEFACTS)", "jmp_*, who_*, feature_type",
     "cleaned label ignored; raw source used", "before the joint source rule", "the cleaned label is a function of the raw one, not a second statement (100% of the snapshot)", "assumption", "classify", token("clean_source_artefact")),
    ("broad_source", "classification", "water_source_category", "no recognized cleaned or raw source", "jmp_*, who_source, feature_type",
     "Well -> well, Spring -> spring, or the category's Source", "fallback only", "coarse but explicit category", "source", "classify", token("broad_source")),
    ("public_outlet", "classification", "water_tech_clean / #water_tech / source", "Public Tapstand, or public tap source", "feature_type, who_distribution",
     "water_tap (source public_tap; D.4/D.5)", "object priority over upstream sources", "the record describes the outlet people collect from", "assumption", "classify", token("explicit_public_outlet")),
    ("kiosk", "classification", "water_tech_clean / #water_source", "Kiosk", "feature_type, who_distribution",
     "water_point, D.3", "after public outlets; JMP only from a stated source", "no shared kiosk feature type", "assumption", "classify", f"{token('kiosk_collection')} OR {token('exact_raw_kiosk')}"),
    ("supply_structure", "classification", "#water_source", "exact waterworks / tank / reservoir label (INFRASTRUCTURE)", "feature_type, layer, jmp_*",
     "water_works / storage_tank / water_tower; infrastructure; JMP not_applicable", "after outlets and kiosks", "the record names a supply structure, not an access point", "assumption", "classify", token("exact_supply_structure")),
    ("well_family", "classification", "source statements", "borehole, (un)protected, undefined or dug well", "feature_type",
     "water_well", "after outlet, kiosk, structure", "object type from stated groundwater source", "source", "classify", "feature_type = 'water_well'"),
    ("spring_family", "classification", "source statements", "(un)protected or undefined spring", "feature_type",
     "spring", "after outlet, kiosk, structure", "object type from stated spring source", "source", "classify", "feature_type = 'spring'"),
    ("natural_conflict", "classification", "source statements", "two natural source families (e.g. well and spring)", "feature_type, who_source, who_intake",
     "water_point; who_source/intake conflicting", "unless outlet, kiosk or structure", "contradiction kept visible, not resolved by guessing", "ambiguity", "classify", token("incompatible_natural_sources_generic_object")),
    ("generic_point", "classification", "source statements", "piped, rainwater, surface water, delivered, packaged, sand dam (no outlet)", "feature_type",
     "water_point", "", "no shared feature type for these collection points", "assumption", "classify",
     f"feature_type = 'water_point' AND NOT ({token('kiosk_collection')} OR {token('exact_raw_kiosk')} OR {token('incompatible_natural_sources_generic_object')} OR {token('insufficient_source_evidence')})"),
    ("no_source", "classification", "source and technology fields", "no recognized source or object evidence", "feature_type, jmp_*",
     "water_point, undetermined", "final fallback", "no evidence, no claim", "source", "classify", token("insufficient_source_evidence")),
    ("jmp_resolved", "classification", "source statements", "one most specific Source with a JMP class", "jmp_source, jmp_class",
     "JMP category and class", "water_core.drinking_water.attributes", "same resolver for every source", "source", "attributes", "jmp_source NOT IN ('undetermined','conflicting','not_applicable')"),
    ("jmp_shared_class", "classification", "source statements", "contradicting sources with one shared class (e.g. borehole + public tap)", "jmp_source, jmp_class",
     "jmp_source conflicting, class kept", "", "the class is stated by every statement", "assumption", "attributes", "jmp_source = 'conflicting' AND jmp_class NOT IN ('undetermined','conflicting')"),
    ("jmp_open", "classification", "source statements", "open-class statement (well, spring, sand dam) or classes disagree", "jmp_source, jmp_class",
     "undetermined (or conflicting source)", "", "protection or source not stated", "ambiguity", "attributes", "jmp_class = 'undetermined' AND layer = 'access_point'"),
    ("intake_conflict", "classification", "source statements", "protected and unprotected stated together", "who_intake", "conflicting",
     "", "contradictory protection", "ambiguity", "classify", "who_intake = 'conflicting'"),
    ("technology", "classification", "water_tech_clean / #water_tech", "exact label in TECH_CODES", "who_abstraction",
     "hand pump A.11; named piston pumps A.4;A.11; rope pump A.7;A.11; motorized A; solar/electric/diesel A.13/14/15; hydram A.1", "cleaned before exact raw", "only the stated component; no complete system implied", "source", "classify", "who_abstraction NOT IN ('undetermined','conflicting','not_applicable')"),
    ("raw_component", "classification", "#water_source", "exact river/stream, lake/pond or roof-catchment label", "who_source, who_intake",
     "S.4; S.5; I.1", "added to the source's codes", "refines a component the cleaned label leaves open", "source", "classify", token("exact_raw_component")),
    ("broad_technology", "classification", "water_tech_category", "no effective technology", "who_abstraction",
     "Hand Pump / Rope and Bucket A.11; Motorized Pump A", "fallback only", "coarse but explicit category", "source", "classify", token("broad_technology")),
    ("no_treatment", "classification", "(none)", "always", "who_treatment, who_household", "undetermined",
     "", "no field states treatment or household storage; improved is not treated", "source", "attributes", "who_treatment = 'undetermined' AND who_household = 'undetermined'"),
    ("facility_type", "classification", "facility_type", "WPdx's Improved/Unimproved", "(none; evidence only)", "not copied",
     "", "a WPdx derivation, not a survey statement", "assumption", "harmonize_shared", "facility_disagrees"),
    # availability
    ("status_functional", "availability", "status_clean", "Functional", "availability", "functional", "",
     "explicit status", "source", "status_mapping", "status_detail = 'functional'"),
    ("status_repair", "availability", "status_clean", "Functional, needs repair", "availability", "functional", "",
     "water available though in need of repair", "assumption", "status_mapping", "status_detail = 'functional_needs_repair'"),
    ("status_not_in_use", "availability", "status_clean", "Functional, not in use", "availability", "functional", "",
     "availability, not use; downstream models may treat it differently", "assumption", "status_mapping", "status_detail = 'functional_not_in_use'"),
    ("status_seasonal", "availability", "status_clean", "Non-Functional, dry season", "availability", "seasonal",
     "never overwritten by contradiction checks", "explicit seasonal statement", "source", "status_mapping", "status_detail = 'seasonal_dry'"),
    ("status_nonfunctional", "availability", "status_clean, #status", "Non-Functional with a raw status", "availability", "non_functional", "",
     "explicit status", "source", "status_mapping", "status_detail = 'non_functional'"),
    ("status_abandoned", "availability", "status_clean", "Abandoned/Decommissioned", "availability", "non_functional", "",
     "explicit lifecycle", "source", "status_mapping", "status_detail = 'abandoned_decommissioned'"),
    ("status_default", "availability", "status_clean, #status", "Non-Functional while #status is empty", "availability",
     "not a statement (undetermined)", "then #status_id", "WPdx assigns Non-Functional to every empty status (team review 2026-11-01)", "assumption", "status_mapping", "status_detail IN ('wpdx_default_not_a_statement', 'reported_water_presence')"),
    ("status_presence", "availability", "#status_id", "Yes / No, #status empty, status otherwise unknown", "availability",
     "functional / non_functional", "after cleaned status", "water present on the visit day (team decision); not current condition", "assumption", "status_mapping", "status_detail = 'reported_water_presence'"),
    ("status_raw", "availability", "#status", "exact label in RAW_STATUS, status otherwise unknown", "availability",
     "functional / non_functional", "after cleaned status", "the survey's own statement", "source", "status_mapping", "status_detail = 'exact_original_status'"),
    ("status_cleaning_default", "availability", "status_clean, #status", "Non-Functional for a raw label WPdx cleans to Non-Functional in every record (CLEANING_DEFAULT_STATUS)", "availability",
     "the raw status (functional)", "presence conflict still applies", "as for an empty status, the cleaned label is a default, not a statement", "assumption", "status_mapping", "status_detail = 'raw_status_over_cleaning_default'"),
    ("status_conflict", "availability", "status_clean, #status", "cleaned and raw status contradict", "availability", "conflicting", "",
     "contradiction kept visible", "ambiguity", "status_mapping", "status_detail = 'clean_original_status_conflict'"),
    ("presence_conflict", "availability", "#status_id", "contradicts a functional / non-functional status", "availability", "conflicting",
     "seasonal exempt", "contradiction kept visible", "ambiguity", "status_mapping", "status_detail = 'status_water_presence_conflict'"),
    ("status_unknown", "availability", "status_clean, #status", "Others / unrecognized text; #status_id not used when a raw status exists", "availability",
     "undetermined", "", "no usable statement", "ambiguity", "status_mapping", "status_detail = 'unknown'"),
    # potability, inclusion, duplicates
    ("not_for_drinking", "quality", "#status", "exactly 'Not for drinking'", "potable", "no", "first", "explicit statement",
     "source", "harmonize_shared", "quality_evidence = 'potable: status=Not for drinking'"),
    ("faecal", "quality", "#fecal_coliform_presence / _value", "Present, or a value > 0", "potable", "no", "", "one positive test is negative evidence at that observation",
     "assumption", "harmonize_shared", "quality_evidence LIKE 'potable: %fecal%'"),
    ("potable_unknown", "quality", "(none)", "no negative evidence", "potable", "undetermined", "", "absent or zero results never establish safety",
     "source", "harmonize_shared", "potable = 'undetermined'"),
    ("excl_abandoned", "inclusion", "status_clean", "Abandoned/Decommissioned", "included, reason", "FALSE, lifecycle:abandoned",
     "precedes potability", "no longer a water point", "source", "harmonize_shared", "reason = 'lifecycle:abandoned'"),
    ("excl_not_potable", "inclusion", "potable", "no", "included, reason", "FALSE, reported_not_potable", "",
     "as OSM drinking_water=no", "assumption", "harmonize_shared", "reason = 'reported_not_potable'"),
    ("nonfunctional_included", "inclusion", "availability", "non_functional or conflicting", "included", "TRUE",
     "", "records kept; the access model decides on availability", "assumption", "harmonize_shared", "included AND availability IN ('non_functional', 'conflicting')"),
    ("dup_latest", "duplicates", "coordinates, observed", "older full-date report at exactly the same coordinate", "duplicate_of, dup_rule",
     "latest report of the same stated source (or the only latest one)", "excluded / undated reports never represent", "a history of observations of one point (team review)", "assumption", "deduplicate_observations", "dup_rule = 'wpdx_exact_coordinate_latest'"),
    ("dup_same_day", "duplicates", "coordinates, observed, source", "same coordinate and date, same stated source", "duplicate_of, dup_rule",
     "the report stating most fields", "ties: smallest feature_id", "one survey reported twice", "assumption", "deduplicate_observations", "dup_rule = 'wpdx_exact_coordinate_same_date_source'"),
    ("dup_near_unlinked", "duplicates", "coordinates", f"kept, same feature_type, another kept record within {NEAR_M} m", "duplicate_of",
     "not linked", "", f"WPdx links exact coordinates only; the shared DEDUP would link within {NEAR_M} m", "ambiguity", "deduplicate_observations", "near_duplicate"),
    ("kept", "duplicates", "included, duplicate_of", "included and not a duplicate", "kept", "TRUE", "", "analysis set",
     "source", "harmonize_shared", "kept"),
    ("raw", "provenance", "all CSV fields", "original survey (#) fields, non-null", "raw / wpdx_record",
     "sparse JSON / complete JSON row", "", "lossless provenance; derived fields excluded from raw", "source", "raw_expression", "TRUE"),
]  # fmt: skip
RULE_FIELDS = ["id", "group", "wpdx_attribute", "condition", "target", "assigned_value", "precedence_fallback",
               "rationale", "type", "function", "predicate"]  # fmt: skip
# every token / detail the mapping can emit, and the rule documenting it (tested)
DOCUMENTED_TOKENS = {
    "clean_source": "clean_source", "exact_raw_source": "exact_raw_source", "clean_source_artefact": "clean_source_artefact",
    "broad_source": "broad_source", "explicit_public_outlet": "public_outlet", "kiosk_collection": "kiosk",
    "exact_raw_kiosk": "kiosk", "exact_supply_structure": "supply_structure",
    "incompatible_natural_sources_generic_object": "natural_conflict", "exact_raw_component": "raw_component",
    "broad_technology": "broad_technology", "insufficient_source_evidence": "no_source",
}  # fmt: skip
DOCUMENTED_DETAILS = {
    "functional": "status_functional", "functional_needs_repair": "status_repair", "functional_not_in_use": "status_not_in_use",
    "seasonal_dry": "status_seasonal", "non_functional": "status_nonfunctional", "abandoned_decommissioned": "status_abandoned",
    "wpdx_default_not_a_statement": "status_default", "reported_water_presence": "status_presence",
    "exact_original_status": "status_raw", "raw_status_over_cleaning_default": "status_cleaning_default",
    "clean_original_status_conflict": "status_conflict", "status_water_presence_conflict": "presence_conflict", "unknown": "status_unknown",
}  # fmt: skip


def write_csv(path: Path, rows: list[dict]):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def iso2(code):
    try:
        return pycountry.countries.get(alpha_3=code).alpha_2
    except (AttributeError, LookupError, KeyError):
        return None


def near_duplicates(con) -> np.ndarray:
    """Row numbers of kept records with another kept record of the same feature_type within NEAR_M (geodesic)."""
    from scipy.spatial import cKDTree

    rows, lon, lat, ft = con.execute("SELECT n, lon, lat, feature_type FROM w WHERE kept").fetchnumpy().values()
    lo, la = np.radians(lon), np.radians(lat)
    earth = 6371008.8
    tree = cKDTree(earth * np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)]))
    i, j = tree.query_pairs(NEAR_M, output_type="ndarray").T  # chord <= arc: a superset within 5 m is exact enough
    same = ft[i] == ft[j]
    return np.unique(np.concatenate([rows[i[same]], rows[j[same]]]))


def load(con, output: Path):
    """`w`: the output with the rule fields of evidence and the WPdx fields of wpdx_record extracted."""
    record = {c: f"""nullif(trim(json_extract_string(wpdx_record, '$."{c}"')), '')""" for c in
              [*CLASSIFY_INPUTS, "status_clean", "#status", "#status_id", "facility_type", "clean_country_id", "#country_id"]}  # fmt: skip
    con.execute(f"""CREATE TEMP TABLE w AS SELECT row_number() OVER () AS n, * EXCLUDE (geometry, raw, wpdx_record, evidence),
        json_extract_string(evidence, '$.classification_rule') AS rule,
        json_extract_string(evidence, '$.status_detail') AS status_detail,
        json_extract_string(evidence, '$.quality_evidence') AS quality_evidence,
        json_extract_string(evidence, '$.date_flag') AS date_flag,
        json_extract_string(evidence, '$.version') AS version,
        {", ".join(f"{e} AS {quote('src_' + c.lstrip('#'))}" for c, e in record.items())}
        FROM read_parquet(?)""", [str(output)])  # fmt: skip
    stated = con.execute(
        "SELECT DISTINCT src_clean_country_id FROM w WHERE src_clean_country_id IS NOT NULL"
    ).fetchall()
    con.execute("CREATE TEMP TABLE iso (iso3 VARCHAR, iso2 VARCHAR)")
    con.executemany("INSERT INTO iso VALUES (?, ?)", [(c, iso2(c)) for (c,) in stated])
    con.execute("""CREATE TEMP TABLE w2 AS SELECT w.*, i.iso2 AS stated_country,
        (country IS NOT NULL AND i.iso2 IS NOT NULL AND country <> i.iso2) AS country_disagrees,
        ((src_facility_type IN ('Improved', 'Improved - Other') AND jmp_class IN ('unimproved', 'surface_water'))
         OR (src_facility_type = 'Unimproved' AND jmp_class = 'improved')) AS facility_disagrees
        FROM w LEFT JOIN iso i ON w.src_clean_country_id = i.iso3""")
    con.execute("DROP TABLE w")
    con.execute("ALTER TABLE w2 RENAME TO w")
    near = near_duplicates(con)
    con.execute("CREATE TEMP TABLE near AS SELECT unnest(?::BIGINT[]) AS n", [near.tolist()])
    con.execute(
        "CREATE TEMP TABLE w2 AS SELECT w.*, near.n IS NOT NULL AS near_duplicate FROM w LEFT JOIN near USING (n)"
    )
    con.execute("DROP TABLE w")
    con.execute("ALTER TABLE w2 RENAME TO w")


def summary(con, raw_csv: Path, output: Path) -> list[dict]:
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    raw_rows = (
        con.execute("SELECT count(*) FROM read_csv(?, all_varchar=true)", [str(raw_csv)]).fetchone()[0]
        if raw_csv.is_file()
        else None
    )
    rows = q("SELECT count(*) FROM w")
    latest = datasets = sources = None
    if raw_csv.is_file():
        try:  # WPdx-Basic export columns (absent from WPdx+ samples)
            latest, datasets, sources = con.execute(
                """SELECT max(try_strptime(updated, '%Y %b %d %I:%M:%S %p'))::DATE::VARCHAR, count(DISTINCT dataset_title),
                count(DISTINCT "#source") FROM read_csv(?, all_varchar=true)""",
                [str(raw_csv)],
            ).fetchone()
        except duckdb.BinderException:
            pass
    rows_ = [
        ("mapping_version", ", ".join(v for (v,) in con.execute("SELECT DISTINCT version FROM w").fetchall()), "evidence.version"),
        ("raw_records", raw_rows, f"{raw_csv.name}"),
        ("raw_columns", len(duckdb.read_csv(str(raw_csv), header=True).columns) if raw_csv.is_file() else None, ""),
        ("raw_sha256", hashlib.file_digest(raw_csv.open("rb"), "sha256").hexdigest() if raw_csv.is_file() else None,
         "identifies the snapshot; download date not recorded"),
        ("latest_record_update", latest, "max(updated): the snapshot dates from this day or later"),
        ("contributing_datasets", datasets, "distinct dataset_title"),
        ("contributing_sources", sources, "distinct #source"),
        ("coordinate_rejects", raw_rows - rows if raw_rows is not None else None, "not exported"),
        ("exported_records", rows, output.name),
        ("unique_feature_ids", q("SELECT count(DISTINCT feature_id) FROM w"), ""),
        ("included", q("SELECT count(*) FROM w WHERE included"), ""),
        ("excluded_abandoned", q("SELECT count(*) FROM w WHERE reason = 'lifecycle:abandoned'"), "reason precedence"),
        ("excluded_not_potable", q("SELECT count(*) FROM w WHERE reason = 'reported_not_potable'"), ""),
        ("duplicates_latest", q("SELECT count(*) FROM w WHERE dup_rule = 'wpdx_exact_coordinate_latest'"), ""),
        ("duplicates_same_day", q("SELECT count(*) FROM w WHERE dup_rule = 'wpdx_exact_coordinate_same_date_source'"), ""),
        ("kept", q("SELECT count(*) FROM w WHERE kept"), "included and not a duplicate"),
        ("kept_access_points", q("SELECT count(*) FROM w WHERE kept AND layer = 'access_point'"), ""),
        ("kept_in_same_type_pair_within_5m", q("SELECT count(*) FROM w WHERE near_duplicate"), "not linked (exact-coordinate rule)"),
        ("countries_assigned", q("SELECT count(DISTINCT country) FROM w"), "from coordinates"),
        ("records_without_region", q("SELECT count(*) FROM w WHERE country IS NULL"), "outside shared polygons"),
        ("records_south_of_60S", q("SELECT count(*) FROM w WHERE lat < -60"), "Antarctica"),
        ("assigned_vs_stated_country_differ", q("SELECT count(*) FROM w WHERE country_disagrees"), "stated: clean_country_id"),
        ("bounds_lon_lat", q("SELECT format('{:.4f} {:.4f} {:.4f} {:.4f}', min(lon), min(lat), max(lon), max(lat)) FROM w"), "W S E N"),
        ("observed_min", q("SELECT min(observed) FROM w"), ""),
        ("observed_max", q("SELECT max(observed) FROM w"), ""),
        ("observed_missing", q("SELECT count(*) FROM w WHERE observed IS NULL"), ""),
        ("observed_historical_before_2000", q("SELECT count(*) FROM w WHERE date_flag = 'historical_date_review'"), ""),
        ("observed_placeholder_1900", q("SELECT count(*) FROM w WHERE date_flag = 'suspected_placeholder_review'"), ""),
        ("observed_after_latest_update", q(f"SELECT count(*) FROM w WHERE observed > '{latest}'") if latest else None,
         "report date after the snapshot's last update: likely entry errors, kept"),
    ]  # fmt: skip
    return [dict(metric=a, value=b, note=c) for a, b, c in rows_]


def missingness(raw_csv: Path) -> list[dict]:
    con = duckdb.connect(config={"memory_limit": "2GB", "threads": 2})
    con.read_csv(str(raw_csv), header=True, all_varchar=True).create_view("r")
    cols = [r[0] for r in con.execute("DESCRIBE r").fetchall()]
    total = con.execute("SELECT count(*) FROM r").fetchone()[0]
    counts = con.execute(
        "SELECT " + ", ".join(f"count(nullif(trim({quote(c)}), ''))" for c in cols) + " FROM r"
    ).fetchone()
    con.close()
    return [dict(column=c, nonempty=n, missing=total - n, missing_pct=round(100 * (total - n) / total, 2))
            for c, n in zip(cols, counts, strict=True)]  # fmt: skip


def distributions(con) -> list[dict]:
    fields = [f"src_{c.lstrip('#')}" for c in CLASSIFY_INPUTS] + [
        "src_status_clean",
        "src_status_id",
        "src_facility_type",
    ]
    fields += [*OUTPUTS, "availability", "potable", "included", "reason", "dup_rule", "country"]
    out = []
    for f in fields:
        for value, n, kept in con.execute(f"SELECT {quote(f)}, count(*), count(*) FILTER (WHERE kept) FROM w "
                                          "GROUP BY 1 ORDER BY 2 DESC").fetchall():  # fmt: skip
            out.append(dict(field=f.replace("src_", "wpdx:"), value=value, records=n, kept=kept))
    return out


def coverage(con) -> list[dict]:
    out = []
    for f in [*OUTPUTS, "availability", "potable", "country", "observed"]:
        n, nonnull, und, con_, na, kept, kept_specific = con.execute(f"""SELECT count(*), count({f}),
            count(*) FILTER (WHERE {f} = 'undetermined'), count(*) FILTER (WHERE {f} = 'conflicting'),
            count(*) FILTER (WHERE {f} = 'not_applicable'), count(*) FILTER (WHERE kept),
            count(*) FILTER (WHERE kept AND {f} IS NOT NULL AND {f} NOT IN ('undetermined','conflicting','not_applicable'))
            FROM w""").fetchone()  # fmt: skip
        specific = nonnull - und - con_ - na
        out.append(dict(field=f, records=n, specific=specific, specific_pct=round(100 * specific / n, 2), undetermined=und,
                        conflicting=con_, not_applicable=na, null=n - nonnull,
                        kept_specific_pct=round(100 * kept_specific / kept, 2)))  # fmt: skip
    return out


def rules(con) -> list[dict]:
    out = []
    for values in RULES:
        r = dict(zip(RULE_FIELDS, values, strict=True))
        predicate = r.pop("predicate")
        r["records"], r["kept"] = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE kept) FROM w WHERE {predicate}"
        ).fetchone()
        out.append(r)
    return out


def categorical_mappings(con) -> list[dict]:
    """Every recognized label, alone (all other classification inputs absent), executed through classify."""
    counts = {}
    for field in [
        "water_source_clean",
        "water_tech_clean",
        "water_source_category",
        "water_tech_category",
        "water_source",
        "water_tech",
    ]:
        lower = field in ("water_source", "water_tech")  # exact raw labels are matched case-insensitively
        for value, n in con.execute(
            f"SELECT {'lower(src_' + field + ')' if lower else 'src_' + field}, count(*) FROM w GROUP BY 1"
        ).fetchall():
            counts[(field, value)] = n
    tables = [("water_source_clean", "source_clean", m.SOURCE), ("water_source", "source_raw", m.RAW_SOURCE),
              ("water_source_category", "source_category", m.BROAD_SOURCE), ("water_source", "source_raw", m.INFRASTRUCTURE),
              ("water_tech_clean", "tech_clean", dict.fromkeys([*m.TECH_CODES, "Public Tapstand", "Kiosk"])),
              ("water_tech", "tech_raw", m.RAW_TECH), ("water_tech_category", "tech_category", m.BROAD_TECH)]  # fmt: skip
    out = []
    for field, parameter, labels in tables:
        for label in labels:
            r = m.classify(**{parameter: label})
            out.append(dict(wpdx_field=field, label=label, **{k: r[k] for k in OUTPUTS}, rule=r["classification_rule"],
                            records_stating=counts.get((field, label.lower() if field in ("water_source", "water_tech") else label), 0)))  # fmt: skip
    for raw, clean in m.CLEANING_ARTEFACTS.items():
        r = m.classify(source_clean=clean, source_raw=raw)
        n = con.execute(
            "SELECT count(*) FROM w WHERE lower(src_water_source) = ? AND src_water_source_clean = ?", [raw, clean]
        ).fetchone()[0]
        out.append(dict(wpdx_field="water_source + water_source_clean", label=f"{raw} + {clean}", **{k: r[k] for k in OUTPUTS},
                        rule=r["classification_rule"], records_stating=n))  # fmt: skip
    return out


def status_cases(con) -> list[dict]:
    observed = {(clean, raw, presence): n for clean, raw, presence, n in con.execute(
        "SELECT src_status_clean, lower(src_status), src_status_id, count(*) FROM w GROUP BY ALL").fetchall()}  # fmt: skip
    cases = [(clean, raw, presence) for clean in [*m.CLEAN_STATUS, "Others", None]
             for raw, presence in [(None, None), (None, "Yes"), (None, "No"), ("working", None), ("not working", None)]]  # fmt: skip
    cases += [(None, raw, None) for raw in m.RAW_STATUS]
    cases += [("Non-Functional", raw, presence) for raw in m.CLEANING_DEFAULT_STATUS for presence in ("Yes", "No")]
    out = []
    for clean, raw, presence in cases:
        state, detail, _ = m.status_mapping(clean, raw, presence)
        out.append(dict(status_clean=clean, status=raw, status_id=presence, availability=state, detail=detail,
                        records_observed=observed.get((clean, raw.lower() if raw else None, presence), 0)))  # fmt: skip
    return out


LATEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_\allowbreak{}", "{": r"\{", "}": r"\}",
         "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "±": r"$\pm$", "->": r"$\rightarrow$", "<=": r"$\le$",
         ">": r"$>$", "<": r"$<$"}  # fmt: skip
LATEX_RE = re.compile("|".join(re.escape(k) for k in sorted(LATEX, key=len, reverse=True)))


def latex(text) -> str:
    """Text escaped for LaTeX in one pass (no replacement touches another's output)."""
    return LATEX_RE.sub(lambda match: LATEX[match.group()], str(text if text is not None else ""))


def number(n) -> str:
    return f"{n:,}".replace(",", "{,}") if isinstance(n, int | np.integer) else latex(n)


def tables_tex(summary_rows, rule_rows) -> str:
    """Report tables in the style of the existing appendix: table*, booktabs, raggedright p-columns."""
    head = "% Generated by python -m wpdx_pipeline audit; do not edit by hand. Requires \\usepackage{booktabs,array}.\n"
    col = lambda w: f">{{\\raggedright\\arraybackslash}}p{{{w}\\textwidth}}"  # noqa: E731
    s = {r["metric"]: r["value"] for r in summary_rows}
    stats = [("Raw records / columns", f"{number(s['raw_records'])} / {s['raw_columns']}"),
             ("Coordinate rejects", number(s["coordinate_rejects"])),
             ("Exported records (unique identifiers)", f"{number(s['exported_records'])} ({number(s['unique_feature_ids'])})"),
             ("Excluded: abandoned / reported not potable", f"{number(s['excluded_abandoned'])} / {number(s['excluded_not_potable'])}"),
             ("Included", number(s["included"])),
             ("Duplicates: older report / same day and source", f"{number(s['duplicates_latest'])} / {number(s['duplicates_same_day'])}"),
             ("Kept (access points)", f"{number(s['kept'])} ({number(s['kept_access_points'])})"),
             ("Countries assigned / records outside regions", f"{s['countries_assigned']} / {number(s['records_without_region'])}"),
             ("Assigned country differs from stated", number(s["assigned_vs_stated_country_differ"])),
             ("Observation dates", f"{s['observed_min']} to {s['observed_max']}; {number(s['observed_historical_before_2000'])} before 2000"),
             ("Mapping version", latex(s["mapping_version"]))]  # fmt: skip
    out = [head, "\\begin{table}[t]", "\\caption{WPdx-Basic snapshot and harmonized output.}", "\\label{tab:wpdx-summary}",
           "\\centering\\footnotesize", f"\\begin{{tabular}}{{@{{}}{col(0.27)}r@{{}}}}", "\\toprule", "Quantity & Records \\\\", "\\midrule",
           *[f"{latex(a)} & {b} \\\\" for a, b in stats], "\\bottomrule", "\\end{tabular}", "\\end{table}", ""]  # fmt: skip
    groups = [("identity", "location", "time", "provenance"), ("classification",), ("availability",),
              ("quality", "inclusion", "duplicates")]  # fmt: skip
    titles = ["identity, location and time", "source, object type, JMP and WHO", "availability",
              "potability, inclusion and duplicates"]  # fmt: skip
    kinds = {"source": "S", "assumption": "A", "ambiguity": "U"}
    for group, title in zip(groups, titles, strict=True):
        rows = [r for r in rule_rows if r["group"] in group]
        out += ["\\begin{table*}[t]",
                f"\\caption{{WPdx harmonization and modelling assumptions: {title}. Type: S source-based mapping, "
                "A modelling assumption, U unresolved ambiguity (kept as a marker, flag or NULL). Records: affected "
                "records of the export (kept in parentheses).}",
                f"\\label{{tab:wpdx-rules-{group[0]}}}", "\\centering\\footnotesize", "\\setlength{\\tabcolsep}{3pt}",
                "\\renewcommand{\\arraystretch}{1.12}",
                f"\\begin{{tabular}}{{@{{}}{col(0.14)}{col(0.2)}{col(0.17)}{col(0.25)}c>{{\\raggedleft\\arraybackslash}}p{{0.12\\textwidth}}@{{}}}}",
                "\\toprule", "WPdx input & Condition & Target $\\leftarrow$ value & Precedence; rationale & Type & Records \\\\",
                "\\midrule"]  # fmt: skip
        for r in rows:
            prec = "; ".join(x for x in (r["precedence_fallback"], r["rationale"]) if x)
            out.append(f"{latex(r['wpdx_attribute'])} & {latex(r['condition'])} & {latex(r['target'])} $\\leftarrow$ "
                       f"{latex(r['assigned_value'])} & {latex(prec)} & {kinds[r['type']]} & "
                       f"{number(r['records'])} ({number(r['kept'])}) \\\\")  # fmt: skip
        out += ["\\bottomrule", "\\end{tabular}", "\\end{table*}", ""]
    return "\n".join(out)


def audit(output: Path, raw_csv: Path, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    spill = tempfile.mkdtemp(prefix="wpdx_audit_")  # never DuckDB's default ./.tmp in the working directory
    con = duckdb.connect(config={"memory_limit": "4GB", "threads": 4, "temp_directory": spill})
    load(con, output)
    summary_rows, rule_rows = summary(con, raw_csv, output), rules(con)
    write_csv(out / "summary.csv", summary_rows)
    if raw_csv.is_file():
        write_csv(out / "missingness.csv", missingness(raw_csv))
    write_csv(out / "distributions.csv", distributions(con))
    write_csv(out / "coverage.csv", coverage(con))
    write_csv(out / "rules.csv", rule_rows)
    write_csv(out / "categorical_mappings.csv", categorical_mappings(con))
    write_csv(out / "status_cases.csv", status_cases(con))
    combos = con.execute(f"""SELECT {", ".join("src_" + c.lstrip("#") for c in CLASSIFY_INPUTS)}, {", ".join(OUTPUTS)},
        rule, count(*) AS records, count(*) FILTER (WHERE kept) AS kept FROM w GROUP BY ALL ORDER BY records DESC""").df()  # fmt: skip
    combos.to_csv(out / "observed_combinations.csv", index=False)
    con.execute("""SELECT src_clean_country_id AS stated_iso3, stated_country, country AS assigned, count(*) AS records
        FROM w WHERE country_disagrees GROUP BY ALL ORDER BY records DESC""").df().to_csv(  # fmt: skip
        out / "country_disagreements.csv", index=False
    )
    (out / "wpdx_tables.tex").write_text(tables_tex(summary_rows, rule_rows))
    con.close()
    print(f"WPdx audit of {output}: {len(rule_rows)} rules, tables in {out}")
    return out
