"""WPdx CSV -> shared drinking-water GeoParquet: inspection, harmonization (`wpdx_mapping`), export and validation.

build_pipeline(connection, input_path) leaves inspectable DuckDB relations on the supplied connection; the target
columns and types come from `water_core.schema.DrinkingWater`. `run` is the whole conversion (`python -m wpdx_pipeline
run`).
"""

import json
import tempfile
from pathlib import Path

import duckdb
import geopandas as gpd
import shapely

from water_core.schema import DrinkingWater

TARGET_NAMES = [column.name for column in DrinkingWater.columns()]
DUCKDB_TYPES = {"str": "VARCHAR", "bool": "BOOLEAN", "float64": "DOUBLE"}
DIRECT = {
    "feature_id": "wpdx_id",
    "observed": "report_date",
    "feature_type": "water_source_clean",
    "availability": "status_clean",
    "country": "clean_country_name",
    "region": "clean_adm1",
    "lon": "lon_value",
    "lat": "lat_value",
}
RELEVANT = """wpdx_id row_id activity_id location_id lat_deg lon_deg report_date water_source_clean
water_source_category water_tech_clean _water_tech_category status_clean
clean_country_name clean_adm1 source""".split()


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def geometry_type(con) -> str:
    """DuckDB's CRS-aware GEOMETRY type for WGS84, exactly as geopandas (every team pipeline) writes it."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "crs.parquet"
        gpd.GeoDataFrame(geometry=[shapely.Point(0, 0)], crs=4326).to_parquet(path)
        relation = con.read_parquet(str(path))
        return str(relation.types[relation.columns.index("geometry")])


def target_schema(con) -> list[tuple[str, str]]:
    """(name, DuckDB type) of the shared `DrinkingWater` columns, in order."""
    geometry = geometry_type(con)
    return [(c.name, geometry if c.dtype == "geometry" else DUCKDB_TYPES[c.dtype]) for c in DrinkingWater.columns()]


def coordinate_reason(field, limit):
    return f"""CASE
        WHEN {field}_deg IS NULL THEN 'missing'
        WHEN {field}_value IS NULL THEN 'nonnumeric'
        WHEN NOT isfinite({field}_value) THEN 'non-finite'
        WHEN {field}_value NOT BETWEEN -{limit} AND {limit} THEN 'out-of-range'
        END"""


def build_pipeline(con, input_path, id_column=None):
    """Build and validate relations; return counts. The path may be str or Path."""
    input_path = str(input_path)
    schema = target_schema(con)
    print(f"Target: {len(schema)} shared DrinkingWater columns; geometry WGS84 (EPSG:4326)")

    # Inference is diagnostic only. Text ingestion prevents date/ID reformatting
    # and allows bad coordinates to be retained and diagnosed with TRY_CAST.
    inferred = con.read_csv(input_path, header=True).columns
    inferred_types = con.read_csv(input_path, header=True).types
    print("Input inferred schema:", ", ".join(f"{n}: {t}" for n, t in zip(inferred, inferred_types, strict=True)))
    con.read_csv(input_path, header=True, all_varchar=True).create_view("wpdx_csv", replace=True)
    columns = [r[0] for r in con.execute("DESCRIBE wpdx_csv").fetchall()]
    require("_input_row" not in columns, "Reserved input column: _input_row")
    con.execute(
        "CREATE OR REPLACE TEMP TABLE wpdx_original AS SELECT row_number() OVER () AS _input_row, * FROM wpdx_csv"
    )
    # Basic exports prefix source fields with #. Preserve the untouched headers
    # in wpdx_original; normalize only these documented export differences.
    aliases = {n: n.removeprefix("#") for n in columns}
    aliases = {
        n: "_water_tech_category" if canonical == "water_tech_category" else canonical
        for n, canonical in aliases.items()
    }
    require(len(set(aliases.values())) == len(columns), "Input header aliases collide.")
    reserved = {"_input_row", "lat_value", "lon_value", "lat_error", "lon_error"}
    require(not reserved.intersection(aliases.values()), "Input uses a reserved internal column.")
    print("Header aliases:", {n: v for n, v in aliases.items() if n != v})
    expressions = [
        f"CASE WHEN trim({quote(n)}) = '' THEN NULL ELSE {quote(n)} END AS {quote(v)}" for n, v in aliases.items()
    ]
    missing = [n for n in RELEVANT if n not in aliases.values()]
    expressions += [f"NULL::VARCHAR AS {quote(n)}" for n in missing]
    con.execute(
        "CREATE OR REPLACE TEMP VIEW wpdx_normalized AS SELECT _input_row, "
        + ", ".join(expressions)
        + " FROM wpdx_original"
    )
    total = con.execute("SELECT count(*) FROM wpdx_original").fetchone()[0]
    print(f"Input: {total:,} rows × {len(columns)} columns; absent relevant fields: {missing or 'none'}")
    for field in RELEVANT:
        usable = con.execute(f"SELECT count({quote(field)}) FROM wpdx_normalized").fetchone()[0]
        print(f"  {field}: {usable}/{total} nonempty" + (" (unusable)" if not usable else ""))
    # Uniqueness is measured over ALL input observations, before coordinate filtering.
    profiles = {}
    id_candidates = list(
        dict.fromkeys(["wpdx_id", "activity_id", "row_id", "location_id"] + ([id_column] if id_column else []))
    )
    for field in id_candidates:
        require(
            field in aliases.values() or field in RELEVANT,
            f"Identifier column is absent: {field}; use a normalized header name.",
        )
        nonnull, distinct = con.execute(
            f"SELECT count({quote(field)}), count(DISTINCT {quote(field)}) FROM wpdx_normalized"
        ).fetchone()
        profiles[field] = (nonnull, distinct)
        print(
            f"Identifier {field}: missing={total - nonnull}, distinct={distinct}, repeated nonnull rows={nonnull - distinct}"
        )
    # Preserve the WPdx+ location ID workflow even when IDs repeat. Basic row_id
    # is only an export record key, selected automatically if complete and unique.
    selected_id = id_column or (
        "wpdx_id" if profiles["wpdx_id"][0] else ("row_id" if total and profiles["row_id"] == (total, total) else None)
    )
    if id_column:
        require(
            profiles[id_column] == (total, total),
            "Explicit identifier must be nonmissing and unique within this input.",
        )
    direct = dict(DIRECT)
    if selected_id:
        direct["feature_id"] = selected_id
    else:
        del direct["feature_id"]
    print(
        f"feature_id source: {selected_id or 'NULL (no verified record identifier)'}; "
        "uniqueness in this file does not establish global stability or facility identity."
    )
    candidates = [
        n for n in aliases.values() if "name" in n.lower() and n not in ("country_name", "clean_country_name")
    ]
    print("Possible name fields requiring semantic review:", candidates or "none")
    print("name remains NULL; no water-point name field has been confirmed.")

    con.execute("""CREATE OR REPLACE TEMP VIEW wpdx_coordinates AS
        SELECT *, TRY_CAST(lat_deg AS DOUBLE) AS lat_value,
                  TRY_CAST(lon_deg AS DOUBLE) AS lon_value FROM wpdx_normalized""")
    con.execute(f"""CREATE OR REPLACE TEMP VIEW wpdx_checked AS SELECT *,
        {coordinate_reason("lat", 90)} AS lat_error,
        {coordinate_reason("lon", 180)} AS lon_error FROM wpdx_coordinates""")
    con.execute("""CREATE OR REPLACE TEMP VIEW wpdx_rejected AS
        SELECT * FROM wpdx_checked WHERE lat_error IS NOT NULL OR lon_error IS NOT NULL""")
    con.execute("""CREATE OR REPLACE TEMP VIEW wpdx_valid AS
        SELECT * FROM wpdx_checked WHERE lat_error IS NULL AND lon_error IS NULL""")
    rejected = con.execute("SELECT count(*) FROM wpdx_rejected").fetchone()[0]
    valid = total - rejected
    print(f"Coordinates: total={total}, valid={valid}, rejected={rejected}")
    for axis in ("lat", "lon"):
        print(
            f"  {axis} rejection reasons:",
            con.execute(
                f"SELECT {axis}_error, count(*) FROM wpdx_rejected WHERE {axis}_error IS NOT NULL "
                f"GROUP BY {axis}_error ORDER BY {axis}_error"
            ).fetchall(),
        )

    # Separate direct-field mapping from ordered target-schema projection.
    mapped = {
        "source": "'WPdx'::VARCHAR",
        "layer": "'access_point'::VARCHAR",
        **{n: quote(src) for n, src in direct.items()},
    }
    con.execute(
        "CREATE OR REPLACE TEMP VIEW wpdx_mapped AS SELECT _input_row, "
        + ", ".join(f"{expr} AS {quote(n)}" for n, expr in mapped.items())
        + " FROM wpdx_valid"
    )
    projection = ", ".join(f"CAST({quote(n) if n in mapped else 'NULL'} AS {t}) AS {quote(n)}" for n, t in schema)
    # Internal row key supports preservation checks without using feature_id as unique.
    con.execute(
        "CREATE OR REPLACE TEMP VIEW wpdx_target_checked AS SELECT _input_row, " + projection + " FROM wpdx_mapped"
    )
    con.execute(
        "CREATE OR REPLACE TEMP VIEW wpdx_transformed AS SELECT * EXCLUDE (_input_row) FROM wpdx_target_checked"
    )
    actual = [(r[0], r[1]) for r in con.execute("DESCRIBE wpdx_transformed").fetchall()]
    require(actual == schema, "Target schema differs from DrinkingWater (names/order/types).")
    count, distinct_rows = con.execute(
        "SELECT count(*), count(DISTINCT _input_row) FROM wpdx_target_checked"
    ).fetchone()
    require(count == distinct_rows == valid, "Rows were lost or duplicated during mapping.")
    comparisons = [f"t.{quote(n)} IS DISTINCT FROM v.{quote(src)}" for n, src in direct.items()]
    comparisons.append("t.source IS DISTINCT FROM 'WPdx'")
    comparisons.append("t.layer IS DISTINCT FROM 'access_point'")
    mismatches = con.execute(
        "SELECT count(*) FROM wpdx_target_checked t JOIN wpdx_valid v USING (_input_row) WHERE "
        + " OR ".join(comparisons)
    ).fetchone()[0]
    require(mismatches == 0, "Direct mappings changed values or nulls.")
    unmapped = [n for n, _ in schema if n not in mapped]
    require(
        con.execute(
            "SELECT count(*) FROM wpdx_transformed WHERE " + " OR ".join(f"{quote(n)} IS NOT NULL" for n in unmapped)
        ).fetchone()[0]
        == 0,
        "Unsupported fields must remain NULL.",
    )
    print(
        f"Validation PASS: {len(schema)} columns; exact DrinkingWater names/order/types including CRS-aware "
        "GEOMETRY; direct values/nulls preserved; unsupported fields NULL; no row multiplication."
    )
    print("Mapped:", ", ".join(mapped))
    print("NULL:", ", ".join(unmapped))
    print("Five examples before harmonization (geometry excluded):")
    # fetchall also completes the connection's result: DuckDB 2 refuses relation queries after an unfinished one
    result = con.execute("SELECT * EXCLUDE (_input_row, geometry) FROM wpdx_target_checked ORDER BY _input_row LIMIT 5")
    names = [d[0] for d in result.description]
    for row in result.fetchall():
        print(json.dumps(dict(zip(names, row, strict=True)), ensure_ascii=False))
    return {"total": total, "valid": valid, "rejected": rejected}


def export_and_validate(con, output, stats, report):
    """Write the production WPdx table and validate every actual exported record."""
    from .wpdx_mapping import VERSION, validate_contract
    from .wpdx_schema import WPDX_NAMES, WpdxDrinkingWater

    output, report = Path(output), Path(report)
    require(not output.exists(), f"Output already exists: {output}; choose a new path or move it first.")
    output.parent.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    # The Basic integration artifact requires verified row_id, not an inferred facility key.
    total, nonnull, unique = con.execute(
        "SELECT count(*), count(feature_id), count(DISTINCT feature_id) FROM wpdx_export"
    ).fetchone()
    require(
        total == stats["valid"] and total == nonnull == unique,
        "Integration export requires one complete, unique record identifier per valid row.",
    )
    shared = dict(target_schema(con))
    # All 28 shared columns keep their DrinkingWater types and order; WPdx adds its lossless wpdx_record.
    schema = [(name, "VARCHAR" if name == "wpdx_record" else shared[name]) for name in WPDX_NAMES]
    require(
        [(r[0], r[1]) for r in con.execute("DESCRIBE wpdx_export").fetchall()] == schema,
        "Pre-export schema differs from WpdxDrinkingWater/shared types.",
    )
    validate_contract(con, "wpdx_export", conform=False)
    # GeoParquet 1.0 WKB; no extra bbox columns are introduced.
    con.execute(
        "COPY wpdx_export TO ? (FORMAT PARQUET, COMPRESSION ZSTD, GEOPARQUET_VERSION 'V1', ROW_GROUP_SIZE 16384)",
        [str(output)],
    )
    con.read_parquet(str(output)).create_view("wpdx_exported", replace=True)
    actual_schema = [(r[0], r[1]) for r in con.execute("DESCRIBE wpdx_exported").fetchall()]
    require(actual_schema == schema, "Exported schema differs from WpdxDrinkingWater.")
    actual_count, ids = con.execute("SELECT count(*), count(DISTINCT feature_id) FROM wpdx_exported").fetchone()
    require(actual_count == ids == stats["valid"], "Exported count/identifier uniqueness failed.")
    geo = json.loads(
        con.execute("SELECT value FROM parquet_kv_metadata(?) WHERE key = 'geo'", [str(output)]).fetchone()[0]
    )
    gm = geo["columns"]["geometry"]
    require(
        geo["primary_column"] == "geometry"
        and gm["encoding"] == "WKB"
        and gm["geometry_types"] == ["Point"]
        and gm["crs"]["id"] == {"authority": "EPSG", "code": 4326},
        "Exported geometry metadata is incompatible.",
    )
    # Each geometry must be exactly the finite, nonempty 2D Point represented by
    # its lon/lat values. WKB equality checks axis order without lossy JSON rounding.
    bad_geometry = con.execute("""SELECT count(*) FROM wpdx_exported WHERE geometry IS NULL
        OR lon IS NULL OR lat IS NULL OR NOT isfinite(lon) OR NOT isfinite(lat)
        OR lon NOT BETWEEN -180 AND 180 OR lat NOT BETWEEN -90 AND 90
        OR ST_AsWKB(geometry) IS DISTINCT FROM ST_AsWKB(
            CAST('POINT (' || CAST(lon AS VARCHAR) || ' ' || CAST(lat AS VARCHAR) || ')' AS GEOMETRY))""").fetchone()[0]
    require(bad_geometry == 0, "Export contains invalid, empty, non-Point or reversed coordinates.")
    # Exact comparisons, including original-attribute JSON and rule provenance.
    # DuckDB can spill the join; no full dataset crosses the Python boundary.
    checks = [f"e.{quote(n)} IS DISTINCT FROM x.{quote(n)}" for n, _ in schema if n != "geometry"]
    mismatch = con.execute(
        "SELECT count(*) FROM wpdx_exported e FULL OUTER JOIN wpdx_export x "
        "USING (feature_id) WHERE e.feature_id IS NULL OR x.feature_id IS NULL OR " + " OR ".join(checks)
    ).fetchone()[0]
    require(mismatch == 0, "Export changed mapped values, raw attributes, rules or NULLs.")
    nulls = dict(
        zip(
            WPDX_NAMES,
            con.execute(
                "SELECT "
                + ", ".join(f"count(*) FILTER (WHERE {quote(n)} IS NULL)" for n in WPDX_NAMES)
                + " FROM wpdx_exported"
            ).fetchone(),
            strict=True,
        )
    )
    contract = validate_contract(con)
    distributions = {}
    for field in ("feature_type", "jmp_source", "jmp_class", "availability", "included", "kept", "reason", "dup_rule"):
        distributions[field] = con.execute(
            f"SELECT {quote(field)}, count(*) FROM wpdx_exported GROUP BY {quote(field)} ORDER BY count(*) DESC"
        ).fetchall()
    distributions["rule"] = con.execute(
        "SELECT json_extract_string(evidence, '$.classification_rule'), "
        "count(*) FROM wpdx_exported GROUP BY 1 ORDER BY count(*) DESC"
    ).fetchall()
    required = [c.name for c in WpdxDrinkingWater.columns() if not c.nullable]
    require(all(nulls[n] == 0 for n in required), "Required column contains NULL")
    lines = [
        f"# WPdx export validation ({VERSION})",
        "",
        f"Artifact: `{output}`",
        "",
        f"Input **{stats['total']:,}**; valid **{stats['valid']:,}**; rejected **{stats['rejected']:,}**; "
        f"exported **{actual_count:,}**. Older exact-coordinate observations are flagged, never dropped.",
        "",
        "**PASS**: all 28 shared DrinkingWater columns in order with their types; WPdx adds wpdx_record. Required "
        "fields, vocabularies and invariants pass production "
        f"Table.conform for **{contract['conform_rows']:,}** actual exported records in batches. "
        "Unique provisional record IDs; all geometries finite nonempty 2D Points with X=lon/Y=lat; "
        "exact exported values/provenance/NULL preservation; valid JSON.",
        "",
        f"GeoParquet {geo['version']}, WKB, EPSG:4326. Bounding box: `{gm.get('bbox')}`. "
        f"File size: {output.stat().st_size:,} bytes.",
        "",
    ]
    for field, rows in distributions.items():
        lines += [f"## {field}", "", "| Value | Records |", "|---|---:|"]
        lines += [f"| {value if value is not None else 'NULL'} | {count:,} |" for value, count in rows]
        lines += [""]
    lines += ["## NULL counts", "", "| Column | NULL records |", "|---|---:|"]
    lines += [f"| {n} | {nulls[n]:,} |" for n in WPDX_NAMES]
    report.write_text("\n".join(lines) + "\n")
    print(
        f"Export validation PASS: {actual_count:,} rows; geometry errors={bad_geometry}; "
        f"value mismatches={mismatch}. File: {output}; report: {report}"
    )
    return {"rows": actual_count, "geometry_errors": bad_geometry, "nulls": nulls, **contract}


def run(input_path, output, regions, report, spill, id_column=None):
    """The whole conversion: raw WPdx CSV -> validated GeoParquet at `output` (never overwritten)."""
    from .wpdx_mapping import harmonize_shared

    input_path, output, regions, report = map(Path, (input_path, output, regions, report))
    for path in (input_path, regions):
        require(path.is_file(), f"File not found: {path}")
    require(output.resolve() not in (input_path.resolve(), regions.resolve()), "Output cannot overwrite an input")
    require(report.resolve() not in (input_path.resolve(), regions.resolve(), output.resolve()),
            "Report cannot overwrite data files")  # fmt: skip
    Path(spill).mkdir(parents=True, exist_ok=True)
    with duckdb.connect(config={"memory_limit": "2GB", "threads": 2, "temp_directory": str(spill)}) as con:
        stats = build_pipeline(con, input_path, id_column=id_column)
        harmonize_shared(con, regions, id_column=id_column)
        return export_and_validate(con, output, stats, report)
