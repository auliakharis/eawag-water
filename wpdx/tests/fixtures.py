"""Tiny OSM-compatible metadata fixture; no private dataset required."""
from pyproj import CRS
from wpdx.scripts.convert_wpdx import TARGET_NAMES


def reference(con, path):
    crs = CRS.from_epsg(4326).to_json().replace("'", "''")
    fields = []
    for name in TARGET_NAMES:
        if name == 'geometry':
            value = f"CAST('POINT(32 0)' AS GEOMETRY('{crs}'))"
        elif name in ('lon', 'lat'):
            value = '0::DOUBLE'
        elif name in ('included', 'kept'):
            value = 'TRUE::BOOLEAN'
        else:
            value = "'access_point'::VARCHAR" if name == 'layer' else 'NULL::VARCHAR'
        fields.append(f'{value} AS "{name}"')
    con.execute('COPY (SELECT '+','.join(fields)+') TO ? (FORMAT PARQUET)', [str(path)])
    return path
