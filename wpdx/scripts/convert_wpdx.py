#!/usr/bin/env python3
"""WPdx → OSmWater inspection, conservative harmonization, and GeoParquet export.

build_pipeline(connection, input_path, reference_path) leaves inspectable DuckDB
relations on the supplied connection. The CLI uses an ephemeral connection.
"""
import argparse
import json
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TARGET_NAMES = '''source feature_id name observed feature_type layer potable
jmp_source jmp_class who_source who_intake who_abstraction who_treatment
who_distribution who_household availability evidence country region lon lat
kept included reason duplicate_of dup_rule raw matched geometry'''.split()
DIRECT = {
    'feature_id': 'wpdx_id', 'observed': 'report_date',
    'feature_type': 'water_source_clean', 'availability': 'status_clean',
    'country': 'clean_country_name', 'region': 'clean_adm1',
    'lon': 'lon_value', 'lat': 'lat_value',
}
RELEVANT = '''wpdx_id row_id activity_id location_id lat_deg lon_deg report_date water_source_clean
water_source_category water_tech_clean _water_tech_category status_clean
clean_country_name clean_adm1 source'''.split()


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def coordinate_reason(field, limit):
    return f"""CASE
        WHEN {field}_deg IS NULL THEN 'missing'
        WHEN {field}_value IS NULL THEN 'nonnumeric'
        WHEN NOT isfinite({field}_value) THEN 'non-finite'
        WHEN {field}_value NOT BETWEEN -{limit} AND {limit} THEN 'out-of-range'
        END"""


def build_pipeline(con, input_path, reference_path, id_column=None):
    """Build and validate relations; return counts. Paths may be str or Path."""
    input_path, reference_path = str(input_path), str(reference_path)
    con.read_parquet(reference_path).create_view('osm_reference', replace=True)
    schema = [(r[0], r[1]) for r in con.execute('DESCRIBE osm_reference').fetchall()]
    require([n for n, _ in schema] == TARGET_NAMES,
            'Reference columns differ from the expected 29-column contract; review mapping.')
    for name, dtype in schema[:-1]:
        expected = 'DOUBLE' if name in ('lon', 'lat') else (
            'BOOLEAN' if name in ('kept', 'included') else 'VARCHAR')
        require(dtype == expected, f'Unexpected reference type: {name} {dtype}')
    require(schema[-1][1].startswith('GEOMETRY'), 'Reference geometry is not spatial GEOMETRY.')
    metadata = con.execute('SELECT key, value FROM parquet_kv_metadata(?)', [reference_path]).fetchall()
    geo = json.loads(next(v for k, v in metadata if k == b'geo'))
    geom_meta = geo['columns']['geometry']
    require(geom_meta['crs']['id'] == {'authority': 'EPSG', 'code': 4326},
            'Expected reference geometry CRS EPSG:4326.')
    reference_count = con.execute('SELECT sum(num_rows) FROM parquet_file_metadata(?)',
                                  [reference_path]).fetchone()[0]
    layers = con.execute('SELECT layer, count(*) FROM osm_reference GROUP BY layer ORDER BY layer').fetchall()
    print(f'Reference: {reference_count:,} rows; {len(schema)} columns; GeoParquet {geo["version"]}; '
          f'{geom_meta["encoding"]}; EPSG:4326')
    print('Reference layers:', layers)
    require('access_point' in [layer for layer, _ in layers], 'Reference lacks access_point layer.')
    print('Layer: access_point (provisional team decision).')

    # Inference is diagnostic only. Text ingestion prevents date/ID reformatting
    # and allows bad coordinates to be retained and diagnosed with TRY_CAST.
    inferred = con.read_csv(input_path, header=True).columns
    inferred_types = con.read_csv(input_path, header=True).types
    print('Input inferred schema:', ', '.join(f'{n}: {t}' for n, t in zip(inferred, inferred_types)))
    con.read_csv(input_path, header=True, all_varchar=True).create_view('wpdx_csv', replace=True)
    columns = [r[0] for r in con.execute('DESCRIBE wpdx_csv').fetchall()]
    require('_input_row' not in columns, 'Reserved input column: _input_row')
    con.execute('CREATE OR REPLACE TEMP TABLE wpdx_original AS '
                'SELECT row_number() OVER () AS _input_row, * FROM wpdx_csv')
    # Basic exports prefix source fields with #. Preserve the untouched headers
    # in wpdx_original; normalize only these documented export differences.
    aliases = {n: n.removeprefix('#') for n in columns}
    aliases = {n: '_water_tech_category' if canonical == 'water_tech_category'
               else canonical for n, canonical in aliases.items()}
    require(len(set(aliases.values())) == len(columns), 'Input header aliases collide.')
    reserved = {'_input_row', 'lat_value', 'lon_value', 'lat_error', 'lon_error'}
    require(not reserved.intersection(aliases.values()), 'Input uses a reserved internal column.')
    print('Header aliases:', {n: v for n, v in aliases.items() if n != v})
    expressions = [f"CASE WHEN trim({quote(n)}) = '' THEN NULL ELSE {quote(n)} END AS {quote(v)}"
                   for n, v in aliases.items()]
    missing = [n for n in RELEVANT if n not in aliases.values()]
    expressions += [f'NULL::VARCHAR AS {quote(n)}' for n in missing]
    con.execute('CREATE OR REPLACE TEMP VIEW wpdx_normalized AS SELECT _input_row, ' +
                ', '.join(expressions) + ' FROM wpdx_original')
    total = con.execute('SELECT count(*) FROM wpdx_original').fetchone()[0]
    print(f'Input: {total:,} rows × {len(columns)} columns; absent relevant fields: {missing or "none"}')
    for field in RELEVANT:
        usable = con.execute(f'SELECT count({quote(field)}) FROM wpdx_normalized').fetchone()[0]
        print(f'  {field}: {usable}/{total} nonempty' + (' (unusable)' if not usable else ''))
    # Uniqueness is measured over ALL input observations, before coordinate filtering.
    profiles = {}
    id_candidates = list(dict.fromkeys(['wpdx_id', 'activity_id', 'row_id', 'location_id'] +
                                       ([id_column] if id_column else [])))
    for field in id_candidates:
        require(field in aliases.values() or field in RELEVANT,
                f'Identifier column is absent: {field}; use a normalized header name.')
        nonnull, distinct = con.execute(
            f'SELECT count({quote(field)}), count(DISTINCT {quote(field)}) '
            'FROM wpdx_normalized').fetchone()
        profiles[field] = (nonnull, distinct)
        print(f'Identifier {field}: missing={total-nonnull}, distinct={distinct}, '
              f'repeated nonnull rows={nonnull-distinct}')
    # Preserve the WPdx+ location ID workflow even when IDs repeat. Basic row_id
    # is only an export record key, selected automatically if complete and unique.
    selected_id = id_column or ('wpdx_id' if profiles['wpdx_id'][0] else (
        'row_id' if total and profiles['row_id'] == (total, total) else None))
    if id_column:
        require(profiles[id_column] == (total, total),
                'Explicit identifier must be nonmissing and unique within this input.')
    direct = dict(DIRECT)
    if selected_id:
        direct['feature_id'] = selected_id
    else:
        del direct['feature_id']
    print(f'feature_id source: {selected_id or "NULL (no verified record identifier)"}; '
          'uniqueness in this file does not establish global stability or facility identity.')
    candidates = [n for n in aliases.values() if 'name' in n.lower() and n not in
                  ('country_name', 'clean_country_name')]
    print('Possible name fields requiring semantic review:', candidates or 'none')
    print('name remains NULL; no water-point name field has been confirmed.')

    con.execute('''CREATE OR REPLACE TEMP VIEW wpdx_coordinates AS
        SELECT *, TRY_CAST(lat_deg AS DOUBLE) AS lat_value,
                  TRY_CAST(lon_deg AS DOUBLE) AS lon_value FROM wpdx_normalized''')
    con.execute(f'''CREATE OR REPLACE TEMP VIEW wpdx_checked AS SELECT *,
        {coordinate_reason('lat', 90)} AS lat_error,
        {coordinate_reason('lon', 180)} AS lon_error FROM wpdx_coordinates''')
    con.execute('''CREATE OR REPLACE TEMP VIEW wpdx_rejected AS
        SELECT * FROM wpdx_checked WHERE lat_error IS NOT NULL OR lon_error IS NOT NULL''')
    con.execute('''CREATE OR REPLACE TEMP VIEW wpdx_valid AS
        SELECT * FROM wpdx_checked WHERE lat_error IS NULL AND lon_error IS NULL''')
    rejected = con.execute('SELECT count(*) FROM wpdx_rejected').fetchone()[0]
    valid = total - rejected
    print(f'Coordinates: total={total}, valid={valid}, rejected={rejected}')
    for axis in ('lat', 'lon'):
        print(f'  {axis} rejection reasons:', con.execute(
            f'SELECT {axis}_error, count(*) FROM wpdx_rejected WHERE {axis}_error IS NOT NULL '
            f'GROUP BY {axis}_error ORDER BY {axis}_error').fetchall())
    print('Conversion errors (nonnumeric coordinates):', con.execute('''SELECT
        count(*) FILTER (WHERE lat_error = 'nonnumeric'),
        count(*) FILTER (WHERE lon_error = 'nonnumeric') FROM wpdx_checked''').fetchone())

    # Separate direct-field mapping from ordered target-schema projection.
    mapped = {'source': "'WPdx'::VARCHAR", 'layer': "'access_point'::VARCHAR",
              **{n: quote(src) for n, src in direct.items()}}
    con.execute('CREATE OR REPLACE TEMP VIEW wpdx_mapped AS SELECT _input_row, ' +
                ', '.join(f'{expr} AS {quote(n)}' for n, expr in mapped.items()) + ' FROM wpdx_valid')
    projection = ', '.join(f'CAST({quote(n) if n in mapped else "NULL"} AS {t}) AS {quote(n)}'
                           for n, t in schema)
    # Internal row key supports preservation checks without using feature_id as unique.
    con.execute('CREATE OR REPLACE TEMP VIEW wpdx_target_checked AS SELECT _input_row, ' +
                projection + ' FROM wpdx_mapped')
    con.execute('CREATE OR REPLACE TEMP VIEW wpdx_transformed AS SELECT * EXCLUDE (_input_row) '
                'FROM wpdx_target_checked')
    actual = [(r[0], r[1]) for r in con.execute('DESCRIBE wpdx_transformed').fetchall()]
    require(actual == schema, 'Target schema differs from reference (names/order/types).')
    count, distinct_rows = con.execute('SELECT count(*), count(DISTINCT _input_row) '
                                      'FROM wpdx_target_checked').fetchone()
    require(count == distinct_rows == valid, 'Rows were lost or duplicated during mapping.')
    comparisons = [f't.{quote(n)} IS DISTINCT FROM v.{quote(src)}' for n, src in direct.items()]
    comparisons.append("t.source IS DISTINCT FROM 'WPdx'")
    comparisons.append("t.layer IS DISTINCT FROM 'access_point'")
    mismatches = con.execute('SELECT count(*) FROM wpdx_target_checked t JOIN wpdx_valid v '
                             'USING (_input_row) WHERE ' + ' OR '.join(comparisons)).fetchone()[0]
    require(mismatches == 0, 'Direct mappings changed values or nulls.')
    unmapped = [n for n, _ in schema if n not in mapped]
    require(con.execute('SELECT count(*) FROM wpdx_transformed WHERE ' +
                        ' OR '.join(f'{quote(n)} IS NOT NULL' for n in unmapped)).fetchone()[0] == 0,
            'Unsupported fields must remain NULL.')
    print('Validation PASS: 29 columns; exact reference names/order/types including CRS-aware '
          'GEOMETRY; direct values/nulls preserved; unsupported fields NULL; no row multiplication.')
    print('Mapped:', ', '.join(mapped))
    print('NULL:', ', '.join(unmapped))
    print('Five Steps 1–5 examples before export harmonization (geometry excluded):')
    result = con.execute('SELECT * EXCLUDE (_input_row, geometry) FROM wpdx_target_checked '
                         'ORDER BY _input_row LIMIT 5')
    names = [d[0] for d in result.description]
    for row in result.fetchall():
        print(json.dumps(dict(zip(names, row)), ensure_ascii=False))
    return {'total': total, 'valid': valid, 'rejected': rejected}



# Exact labels reviewed for the Basic snapshot; no fuzzy or prefix matching.
PUMP_TECHNOLOGIES = [
    'Hand Pump', 'Hand Pump - Afridev', 'Hand Pump - India Mark',
    'Hand Pump - No. 6', 'Hand Pump - Bush Type', 'Hand Pump - Nira',
    'Hand Pump - Tara', 'Hand Pump - Vergnet', 'Hand Pump - Rope',
    'Hand Pump - Temple/Mandir', 'Hand Pump - Mono', 'Hand Pump - Kardia',
    'Hand Pump - SWN 80', 'Hand Pump - Consallen', 'Hand Pump - PB Mark II',
    'Hand Pump - Malda', 'Hand Pump - Blue', 'Hand Pump - Canzee',
    'Hand Pump - Climax', 'Hand Pump - Walimi', 'Hand Pump - EMAS',
    'Hand Pump - Indus', 'Motorized Pump', 'Motorized Pump - Electric',
    'Motorized Pump - Solar', 'Motorized Pump - Diesel',
]
# (rule ID, feature type, JMP source, JMP source class)
CLASSIFICATION_RULES = [
    ('borehole', 'water_well', 'borehole', 'improved'),
    ('protected_well', 'water_well', 'protected_well', 'improved'),
    ('unprotected_well', 'water_well', 'unprotected_well', 'unimproved'),
    ('undefined_well', 'water_well', None, None),
    ('protected_spring', 'spring', 'protected_spring', 'improved'),
    ('undefined_spring', 'spring', None, None),
    ('piped_public_tap', 'water_tap', 'public_tap', 'improved'),
    ('technology_public_tap', 'water_tap', 'public_tap', 'improved'),
    ('piped', 'water_point', 'piped', 'improved'),
    ('rainwater', 'water_point', 'rainwater', 'improved'),
    ('delivered', 'water_point', 'delivered', 'improved'),
    ('packaged', 'water_point', None, 'improved'),
    ('surface_water', 'water_point', 'surface_water', 'surface_water'),
    ('ambiguous_or_unmapped', 'water_point', None, None),
]


def harmonize(con):
    """Legacy v1 relation for inspection only; production export rejects it."""
    require(con.execute('SELECT count(*) FROM wpdx_target_checked t JOIN wpdx_valid v '
                        'USING (_input_row) WHERE t.feature_id IS NULL '
                        'OR t.feature_id IS DISTINCT FROM v.row_id').fetchone()[0] == 0,
            'Basic harmonization requires feature_id mapped from row_id.')
    con.execute('CREATE OR REPLACE TEMP TABLE wpdx_pump_technologies (label VARCHAR PRIMARY KEY)')
    con.executemany('INSERT INTO wpdx_pump_technologies VALUES (?)', [(x,) for x in PUMP_TECHNOLOGIES])
    con.execute("""CREATE OR REPLACE TEMP TABLE wpdx_rules (
        rule_id VARCHAR PRIMARY KEY, feature_type VARCHAR, jmp_source VARCHAR, jmp_class VARCHAR)""")
    con.executemany('INSERT INTO wpdx_rules VALUES (?, ?, ?, ?)', CLASSIFICATION_RULES)
    for field in ('feature_type', 'jmp_source', 'jmp_class'):
        require(con.execute(f'SELECT count(*) FROM wpdx_rules WHERE {field} IS NOT NULL '
                            f'AND {field} NOT IN (SELECT {field} FROM osm_reference '
                            f'WHERE {field} IS NOT NULL)').fetchone()[0] == 0,
                f'Mapping uses values outside the reference {field} taxonomy.')
    # Technology guards apply before assigning source classes: incompatible,
    # unlisted, kiosk, and hydram combinations all fall through to ambiguity.
    con.execute("""CREATE OR REPLACE TEMP VIEW wpdx_classified AS
        SELECT v.*, CASE
        WHEN (water_tech_clean IS NULL OR water_tech_clean = 'Rope and Bucket'
              OR water_tech_clean IN (SELECT label FROM wpdx_pump_technologies))
             AND water_source_clean = 'Borehole/Tubewell' THEN 'borehole'
        WHEN (water_tech_clean IS NULL OR water_tech_clean = 'Rope and Bucket'
              OR water_tech_clean IN (SELECT label FROM wpdx_pump_technologies))
             AND water_source_clean = 'Protected Well' THEN 'protected_well'
        WHEN (water_tech_clean IS NULL OR water_tech_clean = 'Rope and Bucket'
              OR water_tech_clean IN (SELECT label FROM wpdx_pump_technologies))
             AND water_source_clean = 'Unprotected Well' THEN 'unprotected_well'
        WHEN (water_tech_clean IS NULL OR water_tech_clean = 'Rope and Bucket'
              OR water_tech_clean IN (SELECT label FROM wpdx_pump_technologies))
             AND water_source_clean = 'Undefined Well' THEN 'undefined_well'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Protected Spring' THEN 'protected_spring'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Undefined Spring' THEN 'undefined_spring'
        WHEN water_tech_clean = 'Public Tapstand' AND water_source_clean = 'Piped Water' THEN 'piped_public_tap'
        WHEN water_tech_clean = 'Public Tapstand' AND water_source_clean IS NULL THEN 'technology_public_tap'
        WHEN (water_tech_clean IS NULL OR water_tech_clean IN (SELECT label FROM wpdx_pump_technologies))
             AND water_source_clean = 'Piped Water' THEN 'piped'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Rainwater Harvesting' THEN 'rainwater'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Delivered Water' THEN 'delivered'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Packaged Water' THEN 'packaged'
        WHEN water_tech_clean IS NULL AND water_source_clean = 'Surface Water (River/Stream/Lake/Pond/Dam)'
             THEN 'surface_water'
        ELSE 'ambiguous_or_unmapped' END AS rule_id FROM wpdx_valid v""")
    geometry_type = con.execute('DESCRIBE osm_reference').fetchall()[-1][1]
    original_columns = [r[0] for r in con.execute('DESCRIBE wpdx_original').fetchall() if r[0] != '_input_row']
    original_struct = ', '.join(f'{quote(n)} := o.{quote(n)}' for n in original_columns)
    con.execute(f"""CREATE OR REPLACE TEMP VIEW wpdx_export AS SELECT
        t.* EXCLUDE (_input_row) REPLACE (
            r.feature_type AS feature_type, r.jmp_source AS jmp_source, r.jmp_class AS jmp_class,
            to_json(struct_pack({original_struct}))::VARCHAR AS raw,
            json_object('version', 'wpdx-conservative-v1', 'classification_rule', c.rule_id,
                'layer_rule', 'wpdx_access_point', 'feature_id_rule', 'basic_row_id_provisional',
                'water_source_clean', c.water_source_clean, 'water_tech_clean', c.water_tech_clean,
                'water_source_category', c.water_source_category,
                'water_tech_category', c._water_tech_category,
                'availability_rule', 'preserve_status_clean',
                'geometry_rule', 'point_lon_lat_assumed_wgs84')::VARCHAR AS matched,
            CAST('POINT (' || CAST(t.lon AS VARCHAR) || ' ' || CAST(t.lat AS VARCHAR) || ')'
                 AS {geometry_type}) AS geometry)
        FROM wpdx_target_checked t JOIN wpdx_classified c USING (_input_row)
        JOIN wpdx_rules r ON r.rule_id = c.rule_id
        JOIN wpdx_original o USING (_input_row)""")


def export_and_validate(con, output, reference, stats, report, common_schema=True):
    """Write the production WPdx table and validate every actual exported record."""
    from wpdx.scripts.wpdx_mapping import validate_contract, VERSION
    from wpdx.scripts.wpdx_schema import WPDX_NAMES, WpdxDrinkingWater
    require(common_schema, 'Legacy prototype exports are not production conformant; use shared mapping')
    output, reference, report = Path(output), Path(reference), Path(report)
    require(output.resolve() != reference.resolve(), 'Output must not overwrite the reference.')
    require(not output.exists(), f'Output already exists: {output}; choose a new path or move it first.')
    output.parent.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    # The Basic integration artifact requires verified row_id, not an inferred facility key.
    total, nonnull, unique = con.execute('SELECT count(*), count(feature_id), '
                                       'count(DISTINCT feature_id) FROM wpdx_export').fetchone()
    require(total == stats['valid'] and total == nonnull == unique,
            'Integration export requires one complete, unique record identifier per valid row.')
    reference_types = dict((r[0], r[1]) for r in con.execute('DESCRIBE osm_reference').fetchall())
    # matched belongs to OsmDrinkingWater, not DrinkingWater. WPdx adds its own
    # source column. All 28 shared columns retain reference types and order.
    schema = [(name, 'VARCHAR' if name == 'wpdx_record' else reference_types[name]) for name in WPDX_NAMES]
    require([(r[0], r[1]) for r in con.execute('DESCRIBE wpdx_export').fetchall()] == schema,
            'Pre-export schema differs from WpdxDrinkingWater/reference shared types.')
    validate_contract(con, 'wpdx_export', conform=False)
    # GeoParquet 1.0 WKB is compatible with the reference 1.1 reader contract.
    # No extra bbox columns are introduced.
    con.execute("COPY wpdx_export TO ? (FORMAT PARQUET, COMPRESSION ZSTD, "
                "GEOPARQUET_VERSION 'V1', ROW_GROUP_SIZE 16384)", [str(output)])
    con.read_parquet(str(output)).create_view('wpdx_exported', replace=True)
    actual_schema = [(r[0], r[1]) for r in con.execute('DESCRIBE wpdx_exported').fetchall()]
    require(actual_schema == schema, 'Exported schema differs from reference.')
    actual_count, ids = con.execute('SELECT count(*), count(DISTINCT feature_id) FROM wpdx_exported').fetchone()
    require(actual_count == ids == stats['valid'], 'Exported count/identifier uniqueness failed.')
    geo = json.loads(con.execute("SELECT value FROM parquet_kv_metadata(?) WHERE key = 'geo'",
                                [str(output)]).fetchone()[0])
    gm = geo['columns']['geometry']
    require(geo['primary_column'] == 'geometry' and gm['encoding'] == 'WKB'
            and gm['geometry_types'] == ['Point']
            and gm['crs']['id'] == {'authority': 'EPSG', 'code': 4326},
            'Exported geometry metadata is incompatible.')
    # Each geometry must be exactly the finite, nonempty 2D Point represented by
    # its lon/lat values. WKB equality checks axis order without lossy JSON rounding.
    bad_geometry = con.execute("""SELECT count(*) FROM wpdx_exported WHERE geometry IS NULL
        OR lon IS NULL OR lat IS NULL OR NOT isfinite(lon) OR NOT isfinite(lat)
        OR lon NOT BETWEEN -180 AND 180 OR lat NOT BETWEEN -90 AND 90
        OR ST_AsWKB(geometry) IS DISTINCT FROM ST_AsWKB(
            CAST('POINT (' || CAST(lon AS VARCHAR) || ' ' || CAST(lat AS VARCHAR) || ')' AS GEOMETRY))""").fetchone()[0]
    require(bad_geometry == 0, 'Export contains invalid, empty, non-Point or reversed coordinates.')
    # Exact comparisons, including original-attribute JSON and rule provenance.
    # DuckDB can spill the join; no full dataset crosses the Python boundary.
    checks = [f'e.{quote(n)} IS DISTINCT FROM x.{quote(n)}' for n, _ in schema if n != 'geometry']
    mismatch = con.execute('SELECT count(*) FROM wpdx_exported e FULL OUTER JOIN wpdx_export x '
                           'USING (feature_id) WHERE e.feature_id IS NULL OR x.feature_id IS NULL OR '
                           + ' OR '.join(checks)).fetchone()[0]
    require(mismatch == 0, 'Export changed mapped values, raw attributes, rules or NULLs.')
    nulls = dict(zip(WPDX_NAMES, con.execute('SELECT ' + ', '.join(
        f'count(*) FILTER (WHERE {quote(n)} IS NULL)' for n in WPDX_NAMES) + ' FROM wpdx_exported').fetchone()))
    contract = validate_contract(con)
    distributions = {}
    for field in ('feature_type', 'jmp_source', 'jmp_class', 'availability', 'included', 'kept', 'reason', 'dup_rule'):
        distributions[field] = con.execute(f'SELECT {quote(field)}, count(*) FROM wpdx_exported '
                                            f'GROUP BY {quote(field)} ORDER BY count(*) DESC').fetchall()
    distributions['rule'] = con.execute("SELECT json_extract_string(evidence, '$.classification_rule'), "
                                        'count(*) FROM wpdx_exported GROUP BY 1 ORDER BY count(*) DESC').fetchall()
    required = [c.name for c in WpdxDrinkingWater.columns() if not c.nullable]
    require(all(nulls[n] == 0 for n in required), 'Required column contains NULL')
    lines = [f'# WPdx export validation ({VERSION})', '', f'Artifact: `{output.relative_to(ROOT) if output.is_relative_to(ROOT) else output}`', '',
             f"Input **{stats['total']:,}**; valid **{stats['valid']:,}**; rejected **{stats['rejected']:,}**; "
             f'exported **{actual_count:,}**. Older exact-coordinate observations are flagged, never dropped.', '',
             '**PASS**: all 28 production shared columns in order with reference types; WPdx adds wpdx_record '
             'instead of OSM-only matched. Required fields, vocabularies and invariants pass production '
             f'Table.conform for **{contract["conform_rows"]:,}** actual exported records in batches. '
             'unique provisional record IDs; all geometries finite nonempty 2D Points with X=lon/Y=lat; '
             'exact exported values/provenance/NULL preservation; valid JSON.', '',
             f'GeoParquet {geo["version"]}, WKB, EPSG:4326. Bounding box: `{gm.get("bbox")}`. '
             f'File size: {output.stat().st_size:,} bytes.', '',
             'Required unknowns use undetermined/conflicting/not_applicable. Sparse raw contains only non-null '
             'original survey fields; wpdx_record preserves the complete CSV record; evidence records rules. '
             'Country/region assignment uses the production polygons without a source-country restriction. '
             'row_id is only a snapshot key; WPdx+ can use a complete unique wpdx_id. Improved is not potable '
             'or household Basic/Limited/Safely Managed.', '',
             '**Team review remains:** no exact shared feature types exist for kiosks/rainwater/surface-water '
             'collection; existing generic water_point mappings remain flagged in evidence, not silently '
             'presented as resolved. Borehole + tapstand follows the existing shared resolver '
             '(water_tap, conflicting JMP source, improved class); changing that source precedence needs '
             'team agreement. Within-source exact-coordinate links are provisional physical matches; '
             'cross-source deduplication is deferred. See WPdx_conversion_review.md.', '']
    for field, rows in distributions.items():
        lines += [f'## {field}', '', '| Value | Records |', '|---|---:|']
        lines += [f'| {value if value is not None else "NULL"} | {count:,} |' for value, count in rows]
        lines += ['']
    lines += ['## NULL counts', '', '| Column | NULL records |', '|---|---:|']
    lines += [f'| {n} | {nulls[n]:,} |' for n in WPDX_NAMES]
    report.write_text('\n'.join(lines) + '\n')
    print(f'Export validation PASS: {actual_count:,} rows; geometry errors={bad_geometry}; '
          f'value mismatches={mismatch}. File: {output}; report: {report}')
    return {'rows': actual_count, 'geometry_errors': bad_geometry, 'nulls': nulls, **contract}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=Path('data/raw/wpdx/wpdx_plus_kenya_sample.csv'))
    parser.add_argument('--reference', type=Path, default=Path('data/reference/osm_world_drinking_water.parquet'))
    parser.add_argument('--id-column', help='Normalized identifier column; requires complete, unique values')
    parser.add_argument('--output', type=Path, help='Enable Basic harmonization and GeoParquet export')
    parser.add_argument('--report', type=Path, default=Path('wpdx/docs/WPdx_validation.md'))
    parser.add_argument('--mapping-version', choices=['shared'], default='shared', help='Production water_core mapping; legacy v1 exports are no longer permitted')
    parser.add_argument('--regions', type=Path, help='Shared world admin GeoParquet (iso,country,geometry)')
    args = parser.parse_args()
    paths = [p if p.is_absolute() else ROOT / p for p in (args.input, args.reference)]
    for path in paths:
        if not path.is_file():
            parser.error(f'File not found: {path}')
    if args.output and args.output.resolve() in [p.resolve() for p in paths]:
        parser.error('Output cannot overwrite input or reference')
    spill = ROOT/'data/derived/wpdx/conversion_spill'
    spill.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(config={'memory_limit': '2GB', 'threads': 2, 'temp_directory':str(spill)}) as con:
        selected_id = args.id_column
        stats = build_pipeline(con, *paths, id_column=selected_id)
        if args.output:
            if args.mapping_version == 'shared':
                from wpdx.scripts.wpdx_mapping import harmonize_shared
                region_candidates = [ROOT/'data/derived/regions/world.parquet', ROOT/'data/reference/world.parquet', Path('/work/courses/dslab/team-02/aulia/eawag-water/data/world.parquet')]
                region_path = args.regions or next((p for p in region_candidates if p.is_file()), None)
                require(region_path is not None, 'Provide --regions with the shared world admin boundaries')
                if not region_path.is_absolute(): region_path = ROOT/region_path
                harmonize_shared(con, region_path, id_column=selected_id)
            output = args.output if args.output.is_absolute() else ROOT / args.output
            report = args.report if args.report.is_absolute() else ROOT / args.report
            require(report.resolve() not in [p.resolve() for p in paths] + [output.resolve()],
                    'Report cannot overwrite data files')
            export_and_validate(con, output, paths[1], stats, report, common_schema=args.mapping_version=='shared')


if __name__ == '__main__':
    main()
