"""Input inspection and identity checks on tiny synthetic CSVs; no data downloads."""

import contextlib
import csv
import io
import tempfile
import unittest
from pathlib import Path

import duckdb

from wpdx_pipeline.convert_wpdx import build_pipeline


class BasicCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "input.csv"
        self.con = duckdb.connect()
        self.addCleanup(self.con.close)

    def write(self, fields, rows):
        with self.path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(fields)
            writer.writerows(rows)

    def run_pipeline(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return build_pipeline(self.con, self.path, **kwargs)

    def test_basic_aliases_and_record_identity(self):
        self.write(
            [
                "row_id",
                "#activity_id",
                "#lat_deg",
                "#lon_deg",
                "#report_date",
                "water_source_clean",
                "water_tech_clean",
                "water_tech_category",
                "status_clean",
                "clean_country_name",
                "clean_adm1",
            ],
            [
                [
                    "01,234",
                    "reused",
                    "1",
                    "2",
                    "2008 Dec 15 12:00:00 AM",
                    "Protected Well",
                    "Hand Pump",
                    "Hand Pump",
                    "Functional, not in use",
                    "Example",
                    "Region",
                ],
                ["001", "reused", "0", "0", "", "", "", "", "", "", ""],
            ],
        )
        self.assertEqual(self.run_pipeline(), {"total": 2, "valid": 2, "rejected": 0})
        self.assertEqual(
            self.con.sql(
                "SELECT feature_id, observed, layer, availability FROM wpdx_target_checked ORDER BY _input_row"
            ).fetchall(),
            [
                ("01,234", "2008 Dec 15 12:00:00 AM", "access_point", "Functional, not in use"),
                ("001", None, "access_point", None),
            ],
        )
        self.assertEqual(
            self.con.sql('SELECT "#activity_id" FROM wpdx_original').fetchall(), [("reused",), ("reused",)]
        )
        self.assertEqual(
            self.con.sql("SELECT _water_tech_category FROM wpdx_normalized ORDER BY _input_row").fetchall(),
            [("Hand Pump",), (None,)],
        )
        self.assertEqual(
            self.con.sql(
                "SELECT count(*) FROM wpdx_transformed WHERE "
                "jmp_class IS NOT NULL OR raw IS NOT NULL OR "
                "geometry IS NOT NULL"
            ).fetchall()[0][0],
            0,
        )
        with self.assertRaisesRegex(ValueError, "nonmissing and unique"):
            self.run_pipeline(id_column="activity_id")

    def test_unverified_basic_id_is_null(self):
        self.write(["row_id", "#lat_deg", "#lon_deg"], [["x", 0, 0], ["x", 1, 1]])
        self.run_pipeline()
        self.assertEqual(self.con.sql("SELECT count(feature_id) FROM wpdx_transformed").fetchall()[0][0], 0)

    def test_plus_preserves_repeated_location_ids_and_rejects_bad_coordinates(self):
        self.write(
            ["wpdx_id", "lat_deg", "lon_deg"],
            [
                ["same", 90, 180],
                ["same", -90, -180],
                ["bad", "NaN", 0],
                ["bad", "wrong", 0],
                ["bad", 91, 0],
                ["bad", "", 0],
            ],
        )
        self.assertEqual(self.run_pipeline(), {"total": 6, "valid": 2, "rejected": 4})
        self.assertEqual(self.con.sql("SELECT feature_id FROM wpdx_transformed").fetchall(), [("same",), ("same",)])
        self.assertEqual(
            {row[0] for row in self.con.sql("SELECT lat_error FROM wpdx_rejected").fetchall()},
            {"non-finite", "nonnumeric", "out-of-range", "missing"},
        )

    def test_alias_collision_rejected(self):
        self.write(["#lat_deg", "lat_deg", "lon_deg"], [[0, 0, 0]])
        with self.assertRaisesRegex(ValueError, "aliases collide"):
            self.run_pipeline()


if __name__ == "__main__":
    unittest.main()
