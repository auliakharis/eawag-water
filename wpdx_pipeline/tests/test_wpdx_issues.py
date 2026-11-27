"""Regressions from the team review (archive/docs/wpdx_issues.md), checked against the actual production table."""

import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import duckdb

from wpdx_pipeline.convert_wpdx import build_pipeline, export_and_validate
from wpdx_pipeline.wpdx_mapping import classify, harmonize_shared, status_mapping, validate_contract
from wpdx_pipeline.wpdx_schema import WPDX_NAMES


class IssueRulesTests(unittest.TestCase):
    def test_default_nonfunctional_is_not_evidence(self):
        self.assertEqual(status_mapping("Non-Functional")[0], "undetermined")
        self.assertEqual(status_mapping("Non-Functional", None, "Yes")[:2], ("functional", "reported_water_presence"))
        self.assertEqual(status_mapping("Non-Functional", "", "No")[0], "non_functional")

    def test_presence_conflicts_and_seasonal_status(self):
        self.assertEqual(status_mapping("Functional", "Fully Functional", "No")[0], "conflicting")
        self.assertEqual(
            status_mapping("Non-Functional", "Fully Functional", "No")[0], "conflicting"
        )  # v4: raw vs presence
        self.assertEqual(status_mapping("Non-Functional", "Not working", "Yes")[0], "conflicting")
        self.assertEqual(status_mapping("Non-Functional, dry season", None, "No")[0], "seasonal")

    def test_packaged_sand_dam_and_pumps_use_shared_sources(self):
        self.assertEqual(classify("Packaged Water")["jmp_source"], "packaged")
        self.assertEqual(classify("Packaged Water")["jmp_class"], "improved")
        self.assertEqual(classify("Sand or Sub-surface Dam")["who_intake"], "I.3")
        for technology, code in [
            ("Hand Pump", "A.11"),
            ("Motorized Pump - Solar", "A.13"),
            ("Motorized Pump - Electric", "A.14"),
            ("Motorized Pump - Diesel", "A.15"),
        ]:
            with self.subTest(technology=technology):
                self.assertEqual(classify("Borehole/Tubewell", technology)["who_abstraction"], code)


class IssueExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.folder = Path(cls.tmp.name)
        cls.con = duckdb.connect()
        cls.addClassCleanup(cls.con.close)
        cls.regions = cls.folder / "regions.parquet"
        # Source says Tanzania; production geometry correctly assigns Uganda.
        cls.con.execute(
            "COPY (SELECT 'UG-TEST' AS iso,'UG' AS country, "
            "CAST('POLYGON((30 -2,35 -2,35 2,30 2,30 -2))' AS GEOMETRY) AS geometry) "
            "TO ? (FORMAT PARQUET)",
            [str(cls.regions)],
        )
        data = cls.folder / "source.csv"
        fields = [
            "row_id",
            "#lat_deg",
            "#lon_deg",
            "#report_date",
            "#water_source",
            "#status",
            "#status_id",
            "water_source_clean",
            "status_clean",
            "clean_country_id",
            "#notes",
            "#converted",
            "facility_type",
        ]
        records = [
            [
                "01",
                0,
                32,
                "2018 Jan 01 12:00:00 AM",
                "Protected well",
                "",
                "Yes",
                "Protected Well",
                "Non-Functional",
                "TZA",
                "",
                "derived",
                "Improved",
            ],
            [
                "02",
                0,
                32,
                "2020 Jan 01 12:00:00 AM",
                "Protected well",
                "Functional",
                "Yes",
                "Protected Well",
                "Functional",
                "TZA",
                "more evidence",
                "derived",
                "Improved",
            ],
            [
                "03",
                0,
                32,
                "2020 Jan 01 12:00:00 AM",
                "River",
                "Functional",
                "Yes",
                "Surface Water (River/Stream/Lake/Pond/Dam)",
                "Functional",
                "TZA",
                "",
                "",
                "Unimproved",
            ],
            [
                "04",
                0,
                32,
                "2020 Jan 01 12:00:00 AM",
                "Protected well",
                "Functional",
                "Yes",
                "Protected Well",
                "Functional",
                "TZA",
                "",
                "",
                "Improved",
            ],
            [
                "05",
                0,
                32,
                "2017 Jan 01 12:00:00 AM",
                "Rainwater",
                "Functional",
                "Yes",
                "Rainwater Harvesting",
                "Functional",
                "TZA",
                "",
                "",
                "Improved",
            ],
            [
                "06",
                0,
                32,
                "2022 Jan 01 12:00:00 AM",
                "Protected well",
                "Abandoned",
                "No",
                "Protected Well",
                "Abandoned/Decommissioned",
                "TZA",
                "",
                "",
                "Improved",
            ],
            [
                "07",
                0,
                32,
                "",
                "Protected well",
                "",
                "Yes",
                "Protected Well",
                "Non-Functional",
                "TZA",
                "",
                "",
                "Improved",
            ],
            ["08", 0, 32, "2020 Jan 01 12:00:00 AM", "", "", "Yes", "", "Non-Functional", "TZA", "", "", ""],
            ["09", 0, 32, "2020 Jan 01 12:00:00 AM", "", "", "Yes", "", "Non-Functional", "TZA", "", "", ""],
            ["10", "bad", 32, "2020 Jan 01 12:00:00 AM", "", "", "Yes", "", "Non-Functional", "TZA", "", "", ""],
            [
                "11",
                1,
                32,
                "2020-05",
                "Borehole",
                "",
                "Yes",
                "Borehole/Tubewell",
                "Non-Functional",
                "TZA",
                "",
                "",
                "Improved",
            ],
        ]
        with data.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(fields)
            writer.writerows(records)
        with contextlib.redirect_stdout(io.StringIO()):
            cls.stats = build_pipeline(cls.con, data, id_column="row_id")
            harmonize_shared(cls.con, cls.regions)
            cls.result = export_and_validate(cls.con, cls.folder / "out.parquet", cls.stats, cls.folder / "report.md")

    def test_actual_export_schema_identity_dates_and_nullability(self):
        self.assertEqual(self.stats, {"total": 11, "valid": 10, "rejected": 1})
        self.assertEqual(self.result["conform_rows"], 10)
        self.assertEqual([r[0] for r in self.con.execute("DESCRIBE wpdx_exported").fetchall()], WPDX_NAMES)
        self.assertNotIn("matched", WPDX_NAMES)
        self.assertEqual(
            self.con.execute(
                "SELECT source,feature_id,observed,country,region,availability "
                "FROM wpdx_exported WHERE feature_id='wpdx:01'"
            ).fetchone(),
            ("wpdx", "wpdx:01", "2018-01-01", "UG", "UG-TEST", "functional"),
        )
        self.assertEqual(
            self.con.execute("SELECT observed FROM wpdx_exported WHERE feature_id='wpdx:11'").fetchone()[0], "2020-05"
        )

    def test_sparse_raw_lossless_full_record_and_evidence(self):
        raw, record, evidence = self.con.execute(
            "SELECT raw,wpdx_record,evidence FROM wpdx_exported WHERE feature_id='wpdx:01'"
        ).fetchone()
        raw, record, evidence = map(json.loads, (raw, record, evidence))
        self.assertTrue(all(key.startswith("#") and value is not None for key, value in raw.items()))
        self.assertNotIn("#converted", raw)
        self.assertNotIn("#notes", raw)
        self.assertNotIn("row_id", raw)
        self.assertEqual(record["row_id"], "01")
        self.assertEqual(record["#converted"], "derived")
        self.assertEqual(record["facility_type"], "Improved")
        self.assertIn("classification_rule", evidence)
        self.assertEqual(raw["#report_date"], "2018 Jan 01 12:00:00 AM")

    def test_latest_exact_coordinate_and_tied_date_source_agreement(self):
        actual = dict(self.con.execute("SELECT feature_id,duplicate_of FROM wpdx_exported").fetchall())
        self.assertEqual(actual["wpdx:01"], "wpdx:02")
        self.assertEqual(actual["wpdx:04"], "wpdx:02")
        # Simultaneous contradictory sources, ambiguous older source, unknown
        # source, excluded latest report and undated report remain separate.
        for key in ["03", "05", "06", "07", "08", "09"]:
            self.assertIsNone(actual["wpdx:" + key])
        self.assertEqual(
            self.con.execute("SELECT included,kept,reason FROM wpdx_exported WHERE feature_id='wpdx:06'").fetchone(),
            (False, False, "lifecycle:abandoned"),
        )

    def test_validator_rejects_each_reported_format_problem(self):
        mutations = {
            "source": "'WPdx'::VARCHAR AS source",
            "id": "'01'::VARCHAR AS feature_id",
            "date": "'2008 Dec 15 12:00:00 AM'::VARCHAR AS observed",
            "potable": "NULL::VARCHAR AS potable",
            "jmp": "NULL::VARCHAR AS jmp_source",
            "availability": "'Functional'::VARCHAR AS availability",
            "included": "NULL::BOOLEAN AS included",
            "kept": "NULL::BOOLEAN AS kept",
            "invariant": "TRUE::BOOLEAN AS kept",
            "country": "'Uganda'::VARCHAR AS country",
            "region": "'Western'::VARCHAR AS region",
            "layer": "'infrastructure'::VARCHAR AS layer",
            "raw": '\'{"row_id":"x"}\'::VARCHAR AS raw',
            "raw_null": "'{\"#status\":null}'::VARCHAR AS raw",
            "geometry": "CAST('POINT(1 2)' AS GEOMETRY) AS geometry",
            "coordinate_type": "32::INTEGER AS lon",
            "bad_link": "'wpdx:missing'::VARCHAR AS duplicate_of",
        }
        for component in ["source", "intake", "abstraction", "treatment", "distribution", "household"]:
            mutations["who_" + component] = f"NULL::VARCHAR AS who_{component}"
        for label, mutation in mutations.items():
            with self.subTest(problem=label):
                self.con.execute(
                    "CREATE OR REPLACE TEMP VIEW broken AS SELECT * REPLACE (" + mutation + ") FROM wpdx_exported"
                )
                with self.assertRaises(ValueError):
                    validate_contract(self.con, "broken", conform=False)

    def test_wpdx_plus_uses_verified_unique_wpdx_id(self):
        with duckdb.connect() as con, contextlib.redirect_stdout(io.StringIO()):
            path = self.folder / "plus.csv"
            path.write_text("wpdx_id,lat_deg,lon_deg,report_date,status_id\nplus-id,0,32,2020,Yes\n")
            build_pipeline(con, path)
            harmonize_shared(con, self.regions)
            self.assertEqual(
                con.execute("SELECT feature_id,observed FROM wpdx_export").fetchone(), ("wpdx:plus-id", "2020")
            )

    def test_validator_leaves_connection_ready_for_relation_queries(self):
        for conform in (False, True):
            with self.subTest(batch_conform=conform):
                result = validate_contract(self.con, "wpdx_exported", conform=conform)
                self.assertEqual(result["rows"], 10)
                # Do not run execute() here: it would hide an unfinished result.
                self.assertEqual(self.con.sql("SELECT count(*) FROM wpdx_exported").fetchall(), [(10,)])


if __name__ == "__main__":
    unittest.main()
