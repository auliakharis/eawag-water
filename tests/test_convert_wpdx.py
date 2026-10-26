"""Integration checks using the local reference metadata; no data downloads."""
import contextlib
import csv
import io
from pathlib import Path
import tempfile
import unittest

import duckdb
from scripts.convert_wpdx import ROOT, build_pipeline, harmonize, export_and_validate


class BasicCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'input.csv'
        self.con = duckdb.connect()
        self.addCleanup(self.con.close)
        self.reference = ROOT / 'data/reference/osm_world_drinking_water.parquet'
        if not self.reference.exists():
            self.skipTest('Local OSmWater reference unavailable')

    def write(self, fields, rows):
        with self.path.open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(fields)
            writer.writerows(rows)

    def run_pipeline(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return build_pipeline(self.con, self.path, self.reference, **kwargs)

    def test_basic_aliases_and_record_identity(self):
        self.write(['row_id', '#activity_id', '#lat_deg', '#lon_deg', '#report_date',
                    'water_source_clean', 'water_tech_clean', 'water_tech_category',
                    'status_clean', 'clean_country_name', 'clean_adm1'],
                   [['01,234', 'reused', '1', '2', '2008 Dec 15 12:00:00 AM',
                     'Protected Well', 'Hand Pump', 'Hand Pump',
                     'Functional, not in use', 'Example', 'Region'],
                    ['001', 'reused', '0', '0', '', '', '', '', '', '', '']])
        self.assertEqual(self.run_pipeline(), {'total': 2, 'valid': 2, 'rejected': 0})
        self.assertEqual(self.con.sql('SELECT feature_id, observed, layer, availability '
                                     'FROM wpdx_target_checked ORDER BY _input_row').fetchall(),
                         [('01,234', '2008 Dec 15 12:00:00 AM', 'access_point',
                           'Functional, not in use'), ('001', None, 'access_point', None)])
        self.assertEqual(self.con.sql('SELECT "#activity_id" FROM wpdx_original').fetchall(),
                         [('reused',), ('reused',)])
        self.assertEqual(self.con.sql('SELECT _water_tech_category FROM wpdx_normalized '
                                     'ORDER BY _input_row').fetchall(), [('Hand Pump',), (None,)])
        self.assertEqual(self.con.sql('SELECT count(*) FROM wpdx_transformed WHERE '
                                     'jmp_class IS NOT NULL OR raw IS NOT NULL OR '
                                     'matched IS NOT NULL OR geometry IS NOT NULL').fetchall()[0][0], 0)
        with self.assertRaisesRegex(ValueError, 'nonmissing and unique'):
            self.run_pipeline(id_column='activity_id')

    def test_unverified_basic_id_is_null(self):
        self.write(['row_id', '#lat_deg', '#lon_deg'], [['x', 0, 0], ['x', 1, 1]])
        self.run_pipeline()
        self.assertEqual(self.con.sql('SELECT count(feature_id) FROM wpdx_transformed').fetchall()[0][0], 0)

    def test_plus_preserves_repeated_location_ids_and_rejects_bad_coordinates(self):
        self.write(['wpdx_id', 'lat_deg', 'lon_deg'],
                   [['same', 90, 180], ['same', -90, -180], ['bad', 'NaN', 0],
                    ['bad', 'wrong', 0], ['bad', 91, 0], ['bad', '', 0]])
        self.assertEqual(self.run_pipeline(), {'total': 6, 'valid': 2, 'rejected': 4})
        self.assertEqual(self.con.sql('SELECT feature_id FROM wpdx_transformed').fetchall(),
                         [('same',), ('same',)])
        self.assertEqual({row[0] for row in self.con.sql('SELECT lat_error FROM wpdx_rejected').fetchall()},
                         {'non-finite', 'nonnumeric', 'out-of-range', 'missing'})

    def test_harmonized_export_roundtrip(self):
        rows = [
            ['001', '1', '2', 'Protected Well', 'Hand Pump', 'Functional, needs repair'],
            ['002', '0', '0', 'Protected Well', 'Public Tapstand', 'Functional, not in use'],
            ['003', '-90', '-180', 'Piped Water', 'Public Tapstand', 'Non-Functional, dry season'],
            ['004', '90', '180', 'Undefined Well', '', 'Others'],
            ['005', '1', '2', 'Packaged Water', '', 'Functional'],
            ['006', '1', '2', 'Sand or Sub-surface Dam', '', 'Functional'],
            ['007', '1', '2', '', 'Public Tapstand', 'Functional'],
            ['008', 'bad', '2', 'Protected Well', '', 'Functional'],
        ]
        self.write(['row_id', '#lat_deg', '#lon_deg', 'water_source_clean',
                    'water_tech_clean', 'status_clean'], rows)
        stats = self.run_pipeline(id_column='row_id')
        self.assertEqual(stats, {'total': 8, 'valid': 7, 'rejected': 1})
        harmonize(self.con)
        self.assertEqual(self.con.execute('SELECT feature_type,jmp_source,jmp_class '
                                         'FROM wpdx_export ORDER BY feature_id').fetchall(), [
            ('water_well', 'protected_well', 'improved'),
            ('water_point', None, None),
            ('water_tap', 'public_tap', 'improved'),
            ('water_well', None, None),
            ('water_point', None, 'improved'),
            ('water_point', None, None),
            ('water_tap', 'public_tap', 'improved'),
        ])
        output = Path(self.tmp.name) / 'export.parquet'
        report = Path(self.tmp.name) / 'report.md'
        with contextlib.redirect_stdout(io.StringIO()):
            result = export_and_validate(self.con, output, self.reference, stats, report)
        self.assertEqual(result['rows'], 7)
        self.assertEqual(self.con.execute(
            "SELECT json_extract_string(raw, '$.row_id'), "
            "json_extract_string(matched, '$.classification_rule'), ST_AsText(geometry) "
            "FROM wpdx_exported WHERE feature_id='003'").fetchone(),
            ('003', 'piped_public_tap', 'POINT (-180 -90)'))
        self.assertTrue(report.is_file())
        self.assertEqual(self.con.execute('SELECT count(*) FROM wpdx_rejected').fetchone()[0], 1)

    def test_alias_collision_rejected(self):
        self.write(['#lat_deg', 'lat_deg', 'lon_deg'], [[0, 0, 0]])
        with self.assertRaisesRegex(ValueError, 'aliases collide'):
            self.run_pipeline()


if __name__ == '__main__':
    unittest.main()
