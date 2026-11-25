"""Evidence-sensitive shared-schema mappings; no raw dataset needed."""
import unittest
from wpdx.scripts.wpdx_mapping import classify, status_mapping


class SharedMappingTests(unittest.TestCase):
    def test_borehole_pump_components(self):
        r=classify('Borehole/Tubewell','Hand Pump - Afridev')
        self.assertEqual((r['feature_type'],r['jmp_source'],r['jmp_class']),('water_well','borehole','improved'))
        self.assertEqual((r['who_source'],r['who_intake'],r['who_abstraction']),('S.2','I.6','A.4;A.11'))
        self.assertEqual(r['who_treatment'],'undetermined')

    def test_outlet_upstream_ambiguity_uses_shared_resolver(self):
        r=classify('Borehole/Tubewell','Public Tapstand')
        self.assertEqual((r['feature_type'],r['jmp_source'],r['jmp_class']),('water_tap','conflicting','improved'))
        self.assertEqual(r['who_source'],'S.2')
        self.assertEqual(r['who_distribution'],'D.4/D.5')
        r=classify('Surface Water (River/Stream/Lake/Pond/Dam)','Public Tapstand')
        self.assertEqual(r['jmp_class'],'undetermined')
        self.assertEqual(r['who_source'],'S.4/S.5')

    def test_kiosk_without_source_not_guessed(self):
        r=classify(None,'Kiosk')
        self.assertEqual((r['jmp_source'],r['jmp_class'],r['who_distribution']),('undetermined','undetermined','D.3'))

    def test_raw_public_tap_and_unprotected_spring(self):
        self.assertEqual(classify(source_raw='Yard tap for public use')['jmp_source'],'public_tap')
        r=classify(source_raw='Unprotected spring')
        self.assertEqual((r['feature_type'],r['jmp_class']),('spring','unimproved'))

    def test_supply_facility_no_treatment_inferred(self):
        r=classify(source_raw='Waterworks')
        self.assertEqual((r['feature_type'],r['layer'],r['jmp_source']),('water_works','infrastructure','not_applicable'))
        self.assertEqual(r['who_treatment'],'undetermined')

    def test_pump_does_not_establish_protection(self):
        r=classify('Undefined Well','Motorized Pump - Electric')
        self.assertEqual((r['jmp_class'],r['who_abstraction']),('undetermined','A.14'))
        r=classify('Unprotected Well','Hand Pump')
        self.assertEqual(r['jmp_class'],'unimproved')
        self.assertEqual(classify(None,'Hand Pump')['jmp_class'],'undetermined')

    def test_contradictory_protection_not_claimed_as_intake(self):
        r=classify('Unprotected Well',source_raw='Protected well')
        self.assertEqual((r['jmp_source'],r['jmp_class'],r['who_intake']),('conflicting','undetermined','conflicting'))

    def test_others_water_presence_does_not_mean_functional(self):
        self.assertEqual(status_mapping('Others','No funds','Yes')[0],'undetermined')
        self.assertEqual(status_mapping('Others','Shut down by management','No')[0],'non_functional')
        self.assertEqual(status_mapping('Non-Functional','Fully Functional','Yes')[0],'conflicting')

    def test_exact_protected_hand_dug_well_and_generic_conflict(self):
        self.assertEqual(classify('Undefined Well',source_raw='Protected Hand Dug Well')['jmp_source'],'protected_well')
        r=classify('Protected Well',source_raw='Protected spring')
        self.assertEqual((r['feature_type'],r['who_source']),('water_point','conflicting'))

    def test_exact_river_and_roof_component_refinement(self):
        self.assertEqual(classify('Surface Water (River/Stream/Lake/Pond/Dam)',source_raw='River')['who_source'],'S.4')
        self.assertEqual(classify('Rainwater Harvesting',source_raw='Roof catchment')['who_intake'],'I.1')

    def test_status_nuance_preserved(self):
        self.assertEqual(status_mapping('Functional, needs repair')[0:2],('functional','functional_needs_repair'))
        self.assertEqual(status_mapping('Functional, not in use')[0:2],('functional','functional_not_in_use'))
        self.assertEqual(status_mapping('Non-Functional, dry season')[0],'seasonal')
        self.assertEqual(status_mapping('Abandoned/Decommissioned')[1],'abandoned_decommissioned')



class SharedExportTests(unittest.TestCase):
    def test_common_contract_quality_dates_regions_and_rejections(self):
        import contextlib
        import csv
        import io
        import tempfile
        from pathlib import Path
        import duckdb
        from wpdx.scripts.convert_wpdx import ROOT, build_pipeline, export_and_validate
        from wpdx.scripts.wpdx_mapping import harmonize_shared
        reference=ROOT/'data/reference/osm_world_drinking_water.parquet'
        if not reference.exists():self.skipTest('Local OSM reference unavailable')
        with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:
            folder=Path(tmp);data=folder/'sample.csv';regions=folder/'regions.parquet'
            with data.open('w',newline='') as f:
                writer=csv.writer(f)
                writer.writerow(['row_id','#lat_deg','#lon_deg','#report_date','clean_country_id',
                                 'water_source_clean','water_tech_clean','status_clean','#status','#status_id',
                                 '#fecal_coliform_presence'])
                writer.writerows([
                    ['001',.3,32,'2015 Jan 01 12:00:00 AM','UGA','Borehole/Tubewell','Hand Pump - Afridev',
                     'Functional, needs repair','Functional','Yes','Present'],
                    ['002',.4,32.1,'1900 Jan 01 12:00:00 AM','UGA','Undefined Well','Motorized Pump - Electric',
                     'Non-Functional','Fully Functional','Yes','Absent'],
                    ['003','bad',32,'2015 Jan 01 12:00:00 AM','UGA','Protected Well','','Functional','','Yes','']])
            con.execute("COPY (SELECT 'UG-TEST' AS iso,'Test' AS name,'UG' AS country, "
                        "CAST('POLYGON((30 -2,35 -2,35 2,30 2,30 -2))' AS GEOMETRY) AS geometry) "
                        "TO ? (FORMAT PARQUET)",[str(regions)])
            with contextlib.redirect_stdout(io.StringIO()):
                stats=build_pipeline(con,data,reference,id_column='row_id')
                harmonize_shared(con,regions)
                result=export_and_validate(con,folder/'out.parquet',reference,stats,folder/'report.md',common_schema=True)
            self.assertEqual(stats,{'total':3,'valid':2,'rejected':1})
            self.assertEqual(result['rows'],2)
            first=con.execute("SELECT source,feature_id,observed,country,region,potable,included,kept,who_source,who_abstraction FROM wpdx_exported WHERE feature_id='wpdx:001'").fetchone()
            self.assertEqual(first,('wpdx','wpdx:001','2015-01-01','UG','UG-TEST','no',False,False,'S.2','A.4;A.11'))
            self.assertEqual(con.execute("SELECT observed,availability,potable,json_extract_string(evidence,'$.date_flag') FROM wpdx_exported WHERE feature_id='wpdx:002'").fetchone(),
                             ('1900-01-01','conflicting','undetermined','suspected_placeholder_review'))
            self.assertEqual(con.execute("SELECT json_extract_string(raw,'$.\"#report_date\"') FROM wpdx_exported WHERE feature_id='wpdx:001'").fetchone()[0],
                             '2015 Jan 01 12:00:00 AM')

if __name__=='__main__':
    unittest.main()
