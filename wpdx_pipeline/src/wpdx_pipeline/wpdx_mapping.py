"""Evidence-based WPdx mappings to the existing water_core contract.

Lookups run on distinct source/technology and status combinations, not 838k
Python records. Unknown required attributes use the shared Marker vocabulary.
"""

import duckdb
import geopandas as gpd
import pandas as pd
import shapely

from water_core.columns import Marker
from water_core.drinking_water import Availability, Source, attributes
from water_core.drinking_water import FeatureType as F
from water_core.regions import assign
from water_core.who import Who as W

VERSION = "wpdx-shared-v4"
FIELDS = [
    "water_source_clean",
    "water_tech_clean",
    "water_source_category",
    "_water_tech_category",
    "water_source",
    "water_tech",
]
EXTRA_FIELDS = FIELDS + [
    "status",
    "status_clean",
    "status_id",
    "facility_type",
    "fecal_coliform_presence",
    "fecal_coliform_value",
    "subjective_quality_clean",
    "clean_country_id",
    "adm1",
    "adm2",
    "adm3",
]
SOURCE = {
    "Borehole/Tubewell": Source.borehole,
    "Protected Well": Source.protected_well,
    "Unprotected Well": Source.unprotected_well,
    "Undefined Well": Source.well,
    "Protected Spring": Source.protected_spring,
    "Unprotected Spring": Source.unprotected_spring,
    "Undefined Spring": Source.spring,
    "Rainwater Harvesting": Source.rainwater,
    "Surface Water (River/Stream/Lake/Pond/Dam)": Source.surface_water,
    "Piped Water": Source.piped,
    "Delivered Water": Source.delivered,
    "Packaged Water": Source.packaged,
    "Sand or Sub-surface Dam": Source.sand_dam,
}
# Exact raw labels only. No arbitrary-text keyword or fuzzy classification.
RAW_SOURCE = {
    "borehole": Source.borehole,
    "borehole or tubewell": Source.borehole,
    "protected dug well": Source.protected_well,
    "protected well": Source.protected_well,
    "unprotected dug well": Source.unprotected_well,
    "unprotected well": Source.unprotected_well,
    "protected spring": Source.protected_spring,
    "unprotected spring": Source.unprotected_spring,
    "spring": Source.spring,
    "well": Source.well,
    "dug well": Source.dug_well,
    "rainwater": Source.rainwater,
    "rainwater harvesting": Source.rainwater,
    "piped water": Source.piped,
    "municipal water supply": Source.piped,
    "public stand post": Source.public_tap,
    "yard tap for public use": Source.public_tap,
    "gravity stand-post": Source.public_tap,
    "pumped gravity stand-post": Source.public_tap,
    "surface water": Source.surface_water,
    "bottled water": Source.packaged,
    "delivered water": Source.delivered,
    "sand or sub-surface dam": Source.sand_dam,
}
RAW_SOURCE.update(
    {
        "protected hand dug well": Source.protected_well,
        "protected hand-dug well": Source.protected_well,
        "protected shallow well": Source.protected_well,
        "unprotected shallow well": Source.unprotected_well,
        "unprotected hand dug well": Source.unprotected_well,
        "unprotected hand-dug well": Source.unprotected_well,
        "hand dug well": Source.dug_well,
        "shallow well": Source.well,
    }
)
RAW_SOURCE.update(
    {
        n: Source.surface_water
        for n in ["river", "stream", "river/stream", "river water", "stream water", "lake", "pond", "lake/pond"]
    }
)
RAW_SOURCE.update({"roof catchment": Source.rainwater, "roof water harvesting": Source.rainwater})
RAW_COMPONENTS = {
    **{n: [W.S_4] for n in ["river", "stream", "river/stream", "river water", "stream water"]},
    **{n: [W.S_5] for n in ["lake", "pond", "lake/pond"]},
    "roof catchment": [W.I_1],
    "roof water harvesting": [W.I_1],
}
INFRASTRUCTURE = {
    "waterwork": F.water_works,
    "waterworks": F.water_works,
    "water tank": F.storage_tank,
    "storage tank": F.storage_tank,
    "réservoir au sol": F.storage_tank,
    "réservoir en hauteur": F.water_tower,
}
RAW_TECH = {
    "tapstand": "Public Tapstand",
    "stand post": "Public Tapstand",
    "public stand post": "Public Tapstand",
    "kiosk": "Kiosk",
    "water kiosk": "Kiosk",
    "hydram": "Hydram Pump",
    "hand pump": "Hand Pump",
    "handpump": "Hand Pump",
}
HAND_PUMPS = """Hand Pump|Hand Pump - Afridev|Hand Pump - India Mark|Hand Pump - No. 6|Hand Pump - Bush Type|Hand Pump - Nira|Hand Pump - Tara|Hand Pump - Vergnet|Hand Pump - Rope|Hand Pump - Temple/Mandir|Hand Pump - Mono|Hand Pump - Kardia|Hand Pump - SWN 80|Hand Pump - Consallen|Hand Pump - PB Mark II|Hand Pump - Malda|Hand Pump - Blue|Hand Pump - Canzee|Hand Pump - Climax|Hand Pump - Walimi|Hand Pump - EMAS|Hand Pump - Indus""".split(
    "|"
)
TECH_CODES = {n: [W.A_11] for n in HAND_PUMPS}
TECH_CODES.update(
    {
        "Hand Pump - Afridev": [W.A_4, W.A_11],
        "Hand Pump - India Mark": [W.A_4, W.A_11],
        "Hand Pump - PB Mark II": [W.A_4, W.A_11],
        "Hand Pump - Rope": [W.A_7, W.A_11],
        "Rope and Bucket": [W.A_11],
        "Motorized Pump": [W.A],
        "Motorized Pump - Electric": [W.A_14],
        "Motorized Pump - Solar": [W.A_13],
        "Motorized Pump - Diesel": [W.A_15],
        "Hydram Pump": [W.A_1],
        "Kiosk": [W.D_3],
    }
)
# Coarse categories support only the information actually stated.
BROAD_SOURCE = {"Well": Source.well, "Spring": Source.spring, **SOURCE}
BROAD_TECH = {"Hand Pump": [W.A_11], "Motorized Pump": [W.A], "Rope and Bucket": [W.A_11]}
CLEAN_STATUS = {
    "Functional": (Availability.functional, "functional"),
    "Functional, needs repair": (Availability.functional, "functional_needs_repair"),
    "Functional, not in use": (Availability.functional, "functional_not_in_use"),
    "Non-Functional": (Availability.non_functional, "non_functional"),
    "Non-Functional, dry season": (Availability.seasonal, "seasonal_dry"),
    "Abandoned/Decommissioned": (Availability.non_functional, "abandoned_decommissioned"),
}
RAW_STATUS = {
    "functional": Availability.functional,
    "fully functional": Availability.functional,
    "functional (and in use)": Availability.functional,
    "operational": Availability.functional,
    "working": Availability.functional,
    "pump is working": Availability.functional,
    "working and protected not damaged": Availability.functional,
    "not applicable (no downtime over the last year)": Availability.functional,
    "non-functional": Availability.non_functional,
    "not functional": Availability.non_functional,
    "non-functional technical breakdown": Availability.non_functional,
    "not working": Availability.non_functional,
    "shut down by management": Availability.non_functional,
}


# WPdx's cleaning outputs that are a function of the raw label in every record of the Basic snapshot, hence not second
# statements (decided 2026-11-27; counts: WPdx-Basic, 838,209 records). Raw source label -> the cleaned source WPdx
# assigns it in 100% of records: the cleaned label is ignored, the raw label is the statement.
CLEANING_ARTEFACTS = {
    "protected spring": "Protected Well",  # 43,276 records
    "unprotected spring": "Unprotected Well",  # 15,007
    "spring": "Protected Spring",  # 7,326: protection not stated, yet cleaned to protected
}
# Raw statuses WPdx cleans to Non-Functional in 100% of records, as it does an empty status (21,619 records): the
# cleaned label is a default, not a statement contradicting the raw one.
CLEANING_DEFAULT_STATUS = {
    "fully functional",
    "working and protected not damaged",
    "not applicable (no downtime over the last year)",
    "pump is working",
}


def classify(
    source_clean=None, tech_clean=None, source_category=None, tech_category=None, source_raw=None, tech_raw=None
):
    """Object type and component/source evidence; shared resolver owns JMP/WHO vocabulary."""
    sources, codes, rules, evidence = set(), [], [], []
    raw = (source_raw or "").strip().lower()
    if raw in CLEANING_ARTEFACTS and CLEANING_ARTEFACTS[raw] == source_clean:
        rules.append("clean_source_artefact")
        evidence.append(f"water_source_clean={source_clean} ignored (WPdx cleaning of water_source={source_raw})")
        source_clean = None
    src = SOURCE.get(source_clean)
    if src:
        sources.add(src)
        rules.append("clean_source")
        evidence.append(f"water_source_clean={source_clean}")
    raw_src = RAW_SOURCE.get(raw)
    if raw_src:
        sources.add(raw_src)
        rules.append("exact_raw_source")
        evidence.append(f"water_source={source_raw}")
    if not sources and source_category in BROAD_SOURCE:
        sources.add(BROAD_SOURCE[source_category])
        rules.append("broad_source")
        evidence.append(f"water_source_category={source_category}")
    tech = tech_clean or RAW_TECH.get((tech_raw or "").strip().lower())
    if not tech and raw in ("water kiosk", "kiosk"):
        tech = "Kiosk"
        rules.append("exact_raw_kiosk")
    if tech:
        codes += TECH_CODES.get(tech, [])
        evidence.append(f"water_tech_clean/effective={tech}")
    elif tech_category in BROAD_TECH:
        codes += BROAD_TECH[tech_category]
        rules.append("broad_technology")
        evidence.append(f"water_tech_category={tech_category}")
    # Do not confuse an outlet with an upstream structure. Explicit tap evidence
    # has object priority; the shared source resolver retains multiple statements.
    if tech == "Public Tapstand" or Source.public_tap in sources:
        ft = F.water_tap
        rules.append("explicit_public_outlet")
    elif tech == "Kiosk":
        ft = F.water_point
        rules.append("kiosk_collection")
    elif raw in INFRASTRUCTURE:
        ft = INFRASTRUCTURE[raw]
        rules.append("exact_supply_structure")
        evidence.append(f"water_source={source_raw}")
    elif sources & {Source.borehole, Source.protected_well, Source.unprotected_well, Source.well, Source.dug_well}:
        ft = F.water_well
    elif sources & {Source.protected_spring, Source.unprotected_spring, Source.spring}:
        ft = F.spring
    else:
        ft = F.water_point
    natural_sources = {
        s
        for s in sources
        if s not in {Source.public_tap, Source.piped, Source.delivered, Source.packaged, Source.sand_dam, Source.tank}
    }
    natural_families = {
        (
            "groundwater"
            if s in {Source.well, Source.dug_well, Source.borehole, Source.protected_well, Source.unprotected_well}
            else "spring"
            if s in {Source.spring, Source.protected_spring, Source.unprotected_spring}
            else s.value
        )
        for s in natural_sources
    }
    if len(natural_families) > 1 and tech not in ("Public Tapstand", "Kiosk") and raw not in INFRASTRUCTURE:
        ft = F.water_point
        rules.append("incompatible_natural_sources_generic_object")
    # Known upstream component evidence is not lost when collection-source labels
    # conflict. This does not assert a complete water-supply system.
    for source in sources:
        codes += list(source.who)
    if ft.source is not None:
        codes += list(ft.source.who)
    if raw in RAW_COMPONENTS:
        codes += RAW_COMPONENTS[raw]
        rules.append("exact_raw_component")
        evidence.append(f"water_source={source_raw}")
    result = attributes(ft, sources, codes, evidence={"source": evidence, "who": evidence})
    natural = {
        source
        for source in sources
        if source
        not in {Source.public_tap, Source.piped, Source.delivered, Source.packaged, Source.sand_dam, Source.tank}
    }
    families = {
        (
            "groundwater"
            if source in {Source.well, Source.dug_well, Source.borehole, Source.protected_well, Source.unprotected_well}
            else "spring"
            if source in {Source.spring, Source.protected_spring, Source.unprotected_spring}
            else source.value
        )
        for source in natural
    }
    if len(families) > 1:
        result["who_source"] = Marker.conflicting
        result["who_intake"] = Marker.conflicting
    if {Source.protected_well, Source.unprotected_well} <= sources or {
        Source.protected_spring,
        Source.unprotected_spring,
    } <= sources:
        result["who_intake"] = Marker.conflicting
    result.update(
        feature_type=ft.value,
        layer=ft.layer.value,
        classification_rule="+".join(rules) or "insufficient_source_evidence",
        classification_confidence="review"
        if result["jmp_source"] in (Marker.undetermined, Marker.conflicting)
        else "conditional_cleaned_labels",
    )
    return {k: str(v) if v is not None else None for k, v in result.items()}


def status_mapping(clean=None, raw=None, presence=None):
    """Apply the presence fallback approved in the team review (archive/docs/wpdx_issues.md).

    This is reported availability on the visit date, not proof of present-day
    mechanical condition. An empty raw status, or one in CLEANING_DEFAULT_STATUS,
    makes cleaned Non-Functional uninformative: WPdx assigns that label by default.
    """
    raw = (raw or "").strip()
    default = clean == "Non-Functional" and raw.lower() in CLEANING_DEFAULT_STATUS
    state, detail = (
        (Marker.undetermined, "unknown") if default else CLEAN_STATUS.get(clean, (Marker.undetermined, "unknown"))
    )
    original = RAW_STATUS.get(raw.lower())
    water_present = {"yes": Availability.functional, "no": Availability.non_functional}.get(
        (presence or "").strip().lower()
    )
    if not raw and clean == "Non-Functional":
        state, detail = Marker.undetermined, "wpdx_default_not_a_statement"
    if not raw and water_present and state == Marker.undetermined:
        state, detail = water_present, "reported_water_presence"
    if original and state == Marker.undetermined:
        state, detail = original, "raw_status_over_cleaning_default" if default else "exact_original_status"
    elif original and state not in (Marker.undetermined, Availability.seasonal) and original != state:
        state, detail = Marker.conflicting, "clean_original_status_conflict"
    if water_present and state in (Availability.functional, Availability.non_functional) and state != water_present:
        state, detail = Marker.conflicting, "status_water_presence_conflict"
    return str(state), detail, f"availability: status_clean={clean}; status={raw}; status_id={presence}; rule={detail}"


def assign_regions(con, path):
    """Shared finishing assignment, partitioned by polygon country for memory.

    Source country labels never restrict the search. The global polygon order
    breaks overlaps exactly as water_core.regions.assign / dataset.finish do.
    """
    con.execute(
        "CREATE OR REPLACE TEMP TABLE wpdx_locations "
        "(_input_row BIGINT PRIMARY KEY, country VARCHAR, region VARCHAR, region_order BIGINT)"
    )
    reader = duckdb.connect(
        config={
            "enable_geoparquet_conversion": False,
            "threads": 1,
            "memory_limit": "2GB",
            "preserve_insertion_order": False,
        }
    )
    try:
        reader.read_parquet(str(path)).create_view("admin")
        reader.execute("CREATE TEMP VIEW ordered_admin AS SELECT row_number() OVER () AS region_order,* FROM admin")
        countries = reader.execute(
            "SELECT country FROM ordered_admin GROUP BY country ORDER BY min(region_order)"
        ).fetchall()
        for (country,) in countries:
            rows = reader.execute(
                "SELECT iso,country,geometry,region_order FROM ordered_admin "
                "WHERE country IS NOT DISTINCT FROM ? ORDER BY region_order",
                [country],
            ).fetchall()
            geoms = shapely.from_wkb([bytes(r[2]) for r in rows])
            admin = gpd.GeoDataFrame(
                {"iso": [r[0] for r in rows], "country": [r[1] for r in rows]}, geometry=geoms, crs=4326
            )
            west, south, east, north = admin.total_bounds
            coordinates = con.execute(
                "SELECT _input_row,lon_value,lat_value FROM wpdx_shared_input "
                "WHERE lon_value BETWEEN ? AND ? AND lat_value BETWEEN ? AND ?",
                [west, east, south, north],
            ).fetchnumpy()
            if not len(coordinates["_input_row"]):
                continue
            pts = gpd.GeoSeries(gpd.points_from_xy(coordinates["lon_value"], coordinates["lat_value"]), crs=4326)
            assigned = assign(pts, admin)
            assigned["_input_row"] = coordinates["_input_row"]
            assigned["region_order"] = assigned.region.map({r[0]: r[3] for r in reversed(rows)})
            assigned = assigned[assigned.region.notna()]
            con.register("_assigned_regions", assigned)
            con.execute(
                "INSERT INTO wpdx_locations SELECT _input_row,country,region,region_order FROM _assigned_regions "
                "ON CONFLICT (_input_row) DO UPDATE SET country=excluded.country,region=excluded.region, "
                "region_order=excluded.region_order WHERE excluded.region_order < wpdx_locations.region_order"
            )
            con.unregister("_assigned_regions")
            print(f"Regions {country}: {len(assigned):,} spatial assignments", flush=True)
    finally:
        reader.close()


DERIVED_HASH_FIELDS = {"#converted", "#pay_clean", "#subjective_quality_clean"}
# WPdx+ exports may omit the hash prefix. These are the published survey fields,
# not WPdx cleaning outputs. The complete export is retained in wpdx_record.
ORIGINAL_FIELDS = set(
    """source lat_deg lon_deg report_date status_id water_source water_tech
country_name adm1 adm2 adm3 install_year installer rehab_year rehabilitator management pay
status fecal_coliform_value fecal_coliform_presence subjective_quality activity_id scheme_id
notes photo_lnk orig_lnk data_lnk country_id""".split()
)


def raw_expression(originals, alias="o"):
    """Sparse survey fields: nulls and processing-derived fields are not statements."""
    from .convert_wpdx import quote

    hashed = any(name.startswith("#") for name in originals)
    fields = [
        name
        for name in originals
        if (name.startswith("#") and name not in DERIVED_HASH_FIELDS) or (not hashed and name in ORIGINAL_FIELDS)
    ]
    if not fields:
        return "'{}'::VARCHAR"
    packed = ",".join(f"{quote(name)} := {alias}.{quote(name)}" for name in fields)
    # JSON Merge Patch removes null members while leaving original strings intact.
    return f"json_merge_patch('{{}}',to_json(struct_pack({packed})))::VARCHAR"


def deduplicate_observations(con):
    """Flag exact-coordinate repeats without dropping observations.

    Tied-date reports collapse only when a nonmissing stated source agrees.
    Multiple different latest sources leave unmatched older reports unresolved.
    Excluded and undated records never become representatives for dated candidates.
    """
    con.execute("""CREATE OR REPLACE TEMP TABLE wpdx_dedup_input AS
        SELECT feature_id,lon,lat,observed,_stated_source,
               json_array_length(json_keys(raw)) AS stated_fields,
               max(observed) OVER (PARTITION BY lon,lat) AS latest_date
        FROM wpdx_candidates WHERE included AND length(observed)=10""")
    con.execute("""CREATE OR REPLACE TEMP TABLE wpdx_latest AS
        SELECT feature_id,lon,lat,observed,_stated_source FROM wpdx_dedup_input
        WHERE observed=latest_date
        QUALIFY row_number() OVER (PARTITION BY lon,lat,_stated_source
                                   ORDER BY stated_fields DESC,feature_id)=1""")
    con.execute("""CREATE OR REPLACE TEMP TABLE wpdx_latest_counts AS
        SELECT lon,lat,count(*) AS representatives,min(feature_id) AS sole_id
        FROM wpdx_latest GROUP BY lon,lat""")
    con.execute("""CREATE OR REPLACE TEMP TABLE wpdx_duplicate_links AS
        WITH choices AS (
            SELECT d.feature_id,d.observed,d.latest_date,
                   CASE WHEN r.feature_id IS NOT NULL THEN r.feature_id
                        WHEN d.observed<d.latest_date AND c.representatives=1 THEN c.sole_id
                        ELSE d.feature_id END AS representative
            FROM wpdx_dedup_input d JOIN wpdx_latest_counts c USING (lon,lat)
            LEFT JOIN wpdx_latest r ON d.lon=r.lon AND d.lat=r.lat AND d._stated_source=r._stated_source)
        SELECT feature_id,representative AS duplicate_of,
               CASE WHEN observed=latest_date THEN 'wpdx_exact_coordinate_same_date_source'
                    ELSE 'wpdx_exact_coordinate_latest' END AS dup_rule
        FROM choices WHERE feature_id<>representative""")


def harmonize_shared(con, regions, id_column=None):
    """Add shared semantic mappings to the existing inspected/validated relation."""
    from .convert_wpdx import geometry_type, quote, require

    fields = [r[0] for r in con.execute("DESCRIBE wpdx_normalized").fetchall()]
    absent = [n for n in EXTRA_FIELDS if n not in fields]
    if absent:
        con.execute(
            "CREATE OR REPLACE TEMP VIEW wpdx_shared_input AS SELECT *, "
            + ", ".join(f"NULL::VARCHAR AS {quote(n)}" for n in absent)
            + " FROM wpdx_valid"
        )
    else:
        con.execute("CREATE OR REPLACE TEMP VIEW wpdx_shared_input AS SELECT * FROM wpdx_valid")
    combos = con.execute("SELECT DISTINCT " + ",".join(map(quote, FIELDS)) + " FROM wpdx_shared_input").fetchall()
    mapped = [classify(*row) for row in combos]
    attribute_names = list(mapped[0]) if mapped else list(classify())
    con.execute(
        "CREATE OR REPLACE TEMP TABLE wpdx_shared_rules ("
        + ",".join(f"{quote(n)} VARCHAR" for n in FIELDS + attribute_names)
        + ")"
    )
    con.executemany(
        "INSERT INTO wpdx_shared_rules VALUES (" + ",".join("?" for _ in FIELDS + attribute_names) + ")",
        [tuple(row) + tuple(m[k] for k in attribute_names) for row, m in zip(combos, mapped, strict=True)],
    )
    statuses = con.execute("SELECT DISTINCT status_clean,status,status_id FROM wpdx_shared_input").fetchall()
    con.execute(
        "CREATE OR REPLACE TEMP TABLE wpdx_status_rules (status_clean VARCHAR,status VARCHAR,status_id VARCHAR,availability VARCHAR,status_detail VARCHAR,status_evidence VARCHAR)"
    )
    con.executemany(
        "INSERT INTO wpdx_status_rules VALUES (?,?,?,?,?,?)", [(*row, *status_mapping(*row)) for row in statuses]
    )
    assign_regions(con, regions)
    geom_type = geometry_type(con)
    originals = [r[0] for r in con.execute("DESCRIBE wpdx_original").fetchall() if r[0] != "_input_row"]
    full_struct = ",".join(f"{quote(n)} := o.{quote(n)}" for n in originals)
    raw_json = raw_expression(originals)
    count = con.execute("SELECT count(*) FROM wpdx_normalized").fetchone()[0]
    if id_column is None:
        complete_unique = con.execute("SELECT count(wpdx_id),count(DISTINCT wpdx_id) FROM wpdx_normalized").fetchone()
        id_column = "wpdx_id" if count and complete_unique == (count, count) else "row_id"
    present, unique = con.execute(
        f"SELECT count({quote(id_column)}),count(DISTINCT {quote(id_column)}) FROM wpdx_normalized"
    ).fetchone()
    require(
        present == unique == count,
        "Shared export requires complete unique record identifiers; "
        "repeated WPdx+ location IDs need a separate observation key",
    )
    cls_join = " AND ".join(f"v.{quote(n)} IS NOT DISTINCT FROM f.{quote(n)}" for n in FIELDS)
    status_join = " AND ".join(f"v.{n} IS NOT DISTINCT FROM s.{n}" for n in ["status_clean", "status", "status_id"])
    # A reported faecal-positive result is negative evidence at the observation,
    # not a claim about current safety; absent/zero results never establish safety.
    con.execute(f"""CREATE OR REPLACE TEMP VIEW wpdx_shared_decisions AS SELECT
        v._input_row, f.*, s.availability AS mapped_availability, s.status_detail, s.status_evidence,
        l.country AS mapped_country,l.region AS mapped_region,
        COALESCE(TRY_CAST(v.report_date AS TIMESTAMP),TRY_STRPTIME(v.report_date,'%Y %b %d %I:%M:%S %p')) AS report_timestamp,
        CASE WHEN lower(trim(v.status))='not for drinking' THEN 'no'
             WHEN lower(trim(v.fecal_coliform_presence))='present' OR TRY_CAST(v.fecal_coliform_value AS DOUBLE)>0 THEN 'no'
             ELSE 'undetermined' END AS mapped_potable,
        CASE WHEN lower(trim(v.status))='not for drinking' THEN 'potable: status=Not for drinking'
             WHEN lower(trim(v.fecal_coliform_presence))='present' THEN 'potable: fecal_coliform_presence=Present'
             WHEN TRY_CAST(v.fecal_coliform_value AS DOUBLE)>0 THEN 'potable: positive fecal_coliform_value'
             ELSE NULL END AS quality_evidence
        FROM wpdx_shared_input v JOIN wpdx_shared_rules f ON {cls_join}
        JOIN wpdx_status_rules s ON {status_join} LEFT JOIN wpdx_locations l USING (_input_row)""")
    con.execute("""CREATE OR REPLACE TEMP VIEW wpdx_shared_selection AS SELECT d.*,
        CASE WHEN v.status_clean='Abandoned/Decommissioned' THEN FALSE
             WHEN mapped_potable='no' THEN FALSE ELSE TRUE END AS candidate_included,
        CASE WHEN v.status_clean='Abandoned/Decommissioned' THEN 'lifecycle:abandoned'
             WHEN mapped_potable='no' THEN 'reported_not_potable' ELSE NULL END AS exclusion_reason
        FROM wpdx_shared_decisions d JOIN wpdx_shared_input v USING (_input_row)""")
    attr_projection = ",".join(
        f"d.{quote(n)} AS {quote(n)}"
        for n in attribute_names
        if n not in ("potable", "availability", "evidence", "classification_rule", "classification_confidence")
    )
    con.execute(f"""CREATE OR REPLACE TEMP TABLE wpdx_candidates AS SELECT t.* EXCLUDE (_input_row) REPLACE (
        'wpdx'::VARCHAR AS source, 'wpdx:'||v.{quote(id_column)} AS feature_id,
        CASE WHEN regexp_full_match(v.report_date,'[0-9]{{4}}(-(0[1-9]|1[0-2]))?')
             THEN v.report_date ELSE strftime(d.report_timestamp,'%Y-%m-%d') END AS observed,
        {attr_projection}, d.mapped_potable AS potable, d.mapped_availability AS availability,
        d.mapped_country AS country,d.mapped_region AS region,
        d.candidate_included AS included,d.candidate_included AS kept,d.exclusion_reason AS reason,
        {raw_json} AS raw,
        json_object('version','{VERSION}','classification_rule',d.classification_rule,
          'attribute_evidence',d.evidence,'status_evidence',d.status_evidence,'quality_evidence',d.quality_evidence,
          'confidence',d.classification_confidence,'status_detail',d.status_detail,
          'status_clean',v.status_clean,'status_id',v.status_id,'facility_type',v.facility_type,
          'facility_type_policy','audit_only_not_copied','report_date_original',v.report_date,
          'date_flag',CASE WHEN d.report_timestamp IS NULL THEN 'missing_or_invalid' WHEN strftime(d.report_timestamp,'%Y-%m-%d')='1900-01-01' THEN 'suspected_placeholder_review'
                           WHEN year(d.report_timestamp)<2000 THEN 'historical_date_review' ELSE 'parsed' END,
          'region_rule','shared_finishing_all_regions','dedup_stage','within_source_exact_coordinates',
          'id_rule','prefixed_{id_column}','original_admin1',v.clean_adm1,
          'object_type_review',CASE WHEN d.feature_type='water_point' THEN 'shared_taxonomy_gap_or_source_ambiguity' ELSE NULL END)::VARCHAR AS evidence,
        CAST('POINT ('||CAST(t.lon AS VARCHAR)||' '||CAST(t.lat AS VARCHAR)||')' AS {geom_type}) AS geometry),
        to_json(struct_pack({full_struct}))::VARCHAR AS wpdx_record,
        COALESCE('raw:'||nullif(lower(trim(v.water_source)),''),
                 'clean:'||v.water_source_clean,'unstated:'||v.{quote(id_column)}) AS _stated_source
        FROM wpdx_target_checked t JOIN wpdx_shared_input v USING (_input_row)
        JOIN wpdx_shared_selection d USING (_input_row) JOIN wpdx_original o USING (_input_row)""")
    deduplicate_observations(con)
    from .wpdx_schema import WPDX_NAMES

    projection = ",".join(
        "l.duplicate_of"
        if n == "duplicate_of"
        else "l.dup_rule"
        if n == "dup_rule"
        else "(c.included AND l.duplicate_of IS NULL) AS kept"
        if n == "kept"
        else f"c.{quote(n)}"
        for n in WPDX_NAMES
    )
    con.execute(
        f"CREATE OR REPLACE TEMP VIEW wpdx_export AS SELECT {projection} "
        "FROM wpdx_candidates c LEFT JOIN wpdx_duplicate_links l USING (feature_id)"
    )
    require(
        con.execute("SELECT count(*) FROM wpdx_export").fetchall()[0][0]
        == con.execute("SELECT count(*) FROM wpdx_valid").fetchall()[0][0],
        "Shared mapping lost/duplicated rows",
    )


def validate_contract(con, view="wpdx_exported", conform=True):
    """Production columns/invariants, global identity/link checks, bounded conform batches.

    `Table.conform` sees every actual record, not just sampled rows. No complete
    WPdx GeoDataFrame is allocated. SQL also checks constraints across batches.
    """
    from .convert_wpdx import quote, require
    from .wpdx_schema import WPDX_NAMES, WpdxDrinkingWater

    types = {row[0]: row[1] for row in con.execute(f"DESCRIBE {view}").fetchall()}
    names = list(types)
    require(names == WPDX_NAMES, "WPdx columns/order must follow WpdxDrinkingWater")
    for column in WpdxDrinkingWater.columns():
        dtype = {"str": "VARCHAR", "bool": "BOOLEAN", "float64": "DOUBLE"}.get(column.dtype)
        require(
            types[column.name] == dtype if dtype else types[column.name].startswith("GEOMETRY"),
            f"{column.name}: incompatible physical type {types[column.name]}",
        )
        if not column.nullable:
            missing = con.execute(f"SELECT count(*) FROM {view} WHERE {quote(column.name)} IS NULL").fetchone()[0]
            require(missing == 0, f"{column.name}: {missing} missing values")
        if column.values is not None or column.pattern:
            values = [row[0] for row in con.execute(f"SELECT DISTINCT {quote(column.name)} FROM {view}").fetchall()]
            problems = column.problems(pd.Series(values, dtype=object))
            require(not problems, "; ".join(problems))
    bad = con.execute(f"""SELECT count(*) FROM {view} WHERE source<>'wpdx'
        OR feature_id NOT LIKE 'wpdx:_%' OR kept IS DISTINCT FROM (included AND duplicate_of IS NULL)
        OR (included AND reason IS NOT NULL) OR (NOT included AND reason IS NULL)
        OR ((duplicate_of IS NULL) IS DISTINCT FROM (dup_rule IS NULL))
        OR duplicate_of=feature_id""").fetchone()[0]
    require(bad == 0, "Identity, selection or duplicate-link invariants failed")
    bad = con.execute(f"""SELECT count(*) FROM {view} WHERE
        (country IS NOT NULL AND NOT regexp_full_match(country,'[A-Z]{{2}}'))
        OR (region IS NOT NULL AND (country IS NULL OR
            NOT regexp_full_match(region,'[A-Z]{{2}}(-[A-Za-z0-9]+)?') OR left(region,2)<>country))
        OR ((region IS NULL) IS DISTINCT FROM (country IS NULL))""").fetchone()[0]
    require(bad == 0, "Country/region must be shared keys, not source names")
    bad = con.execute(f"""SELECT count(*) FROM {view} WHERE geometry IS NULL
        OR lon IS NULL OR lat IS NULL OR NOT isfinite(lon) OR NOT isfinite(lat)
        OR lon NOT BETWEEN -180 AND 180 OR lat NOT BETWEEN -90 AND 90
        OR ST_AsWKB(geometry) IS DISTINCT FROM ST_AsWKB(
            CAST('POINT ('||CAST(lon AS VARCHAR)||' '||CAST(lat AS VARCHAR)||')' AS GEOMETRY))""").fetchone()[0]
    require(bad == 0, "Invalid geometry, coordinate range or geometry/lon/lat disagreement")
    pairs = con.execute(f"SELECT DISTINCT feature_type,layer FROM {view}").fetchall()
    require(all(F(ft).layer.value == layer for ft, layer in pairs), "layer is not the layer of feature_type")
    count, unique = con.execute(f"SELECT count(*),count(DISTINCT feature_id) FROM {view}").fetchone()
    require(count == unique, "feature_id is not globally unique in this export")
    bad = con.execute(f"""SELECT count(*) FROM {view} d LEFT JOIN {view} r ON d.duplicate_of=r.feature_id
        WHERE d.duplicate_of IS NOT NULL AND (r.feature_id IS NULL OR NOT r.kept
          OR d.lon IS DISTINCT FROM r.lon OR d.lat IS DISTINCT FROM r.lat
          OR d.observed>r.observed OR NOT d.included)""").fetchone()[0]
    require(bad == 0, "Duplicate link is missing, chained, excluded, older or at a different coordinate")
    bad = con.execute(f"""SELECT count(*) FROM {view} WHERE NOT json_valid(raw) OR NOT json_valid(evidence)
        OR NOT json_valid(wpdx_record) OR json_type(raw)<>'OBJECT' OR json_type(wpdx_record)<>'OBJECT'
        OR json_type(evidence)<>'OBJECT' """).fetchone()[0]
    require(bad == 0, "Invalid source/provenance JSON")
    raw_headers = con.execute(f"SELECT DISTINCT j.key FROM {view},json_each(raw) j").fetchall()
    require(
        all(
            (key.startswith("#") and key not in DERIVED_HASH_FIELDS) or key in ORIGINAL_FIELDS for (key,) in raw_headers
        ),
        "raw contains a derived or non-survey field",
    )
    # Exhaust the result before returning or switching to the batch cursor.
    # DuckDB 2 refuses relation queries on a connection with an unfinished result.
    null_values = con.execute(f"SELECT count(*) FROM {view},json_each(raw) j WHERE j.type='NULL'").fetchall()[0][0]
    require(null_values == 0, "raw contains null members")
    checked = 0
    if conform:
        cursor = con.cursor()
        projection = ",".join("ST_AsWKB(geometry) AS geometry" if n == "geometry" else quote(n) for n in WPDX_NAMES)
        cursor.execute(f"SELECT {projection} FROM {view}")
        try:
            while rows := cursor.fetchmany(8192):
                frame = pd.DataFrame.from_records(rows, columns=WPDX_NAMES)
                frame["geometry"] = shapely.from_wkb(frame.geometry.to_list())
                frame = gpd.GeoDataFrame(frame, geometry="geometry", crs=4326)
                WpdxDrinkingWater.conform(frame)
                checked += len(frame)
        finally:
            cursor.close()
        require(checked == count, "Production conform did not visit every record")
    return {"rows": count, "conform_rows": checked, "problems": []}
