"""Reproducible before/after WPdx field, combination and schema documentation audit."""
import argparse
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.convert_wpdx import quote
from scripts.wpdx_mapping import VERSION, SOURCE, RAW_SOURCE, TECH_CODES
from scripts.wpdx_schema import WpdxDrinkingWater, WPDX_NAMES as TARGET_NAMES
from water_core.columns import Marker
from water_core.drinking_water import FeatureType
from water_core.who import Who, COMPONENTS

RULES = {
    'source': ('constant lowercase wpdx','high','No missing values expected'),
    'feature_id': ('wpdx: + verified snapshot row_id; original text retained','conditional','Stability across exports unverified'),
    'name': ('No confirmed point-name field; notes/admin names are not names','review','Not supplied'),
    'observed': ('Parse report_date to ISO day; retain original and date flag','conditional','Only invalid/missing dates; historical dates retained'),
    'feature_type': ('Explicit cleaned/exact raw source and outlet rules; water_core.FeatureType','conditional','Unknown object uses generic water_point'),
    'layer': ('FeatureType.layer; explicit supply structures are infrastructure','conditional','No missing values expected'),
    'potable': ('Reported positive faecal result or exact Not for drinking -> no; otherwise undetermined','conditional','Unknown safety is a marker; negative test alone is insufficient'),
    'jmp_source': ('Shared source resolver from exact statements; conflicting/undetermined markers','conditional','Unknown source/protection or unresolved source vs outlet'),
    'jmp_class': ('Shared source classes; conflicting statements give class only if all agree','conditional','Protection or collection-source ambiguity'),
    'who_source': ('Only source component implied by explicit source evidence','conditional','No source evidence or contradictory natural sources'),
    'who_intake': ('Only documented source intake implications from shared Source taxonomy','conditional','No intake evidence; contradictory protection marked conflicting'),
    'who_abstraction': ('Exact technology allowlist; human/engine/solar/electric/ram only as stated','conditional','No abstraction evidence; motorized alone -> A'),
    'who_treatment': ('No treatment technologies explicitly established by these WPdx fields','high','undetermined; clean/improved is not treatment'),
    'who_distribution': ('Kiosk D.3; piped/public tap D.4/D.5; explicit tank D.6','conditional','No distribution evidence; alternatives do not assert full system'),
    'who_household': ('No household treatment/storage evidence','high','undetermined; point record is not household survey'),
    'availability': ('Explicit status; empty-original Non-Functional is ignored; approved Yes/No presence fallback; conflicts flagged','conditional','Others/default without usable presence is undetermined; historical availability only'),
    'evidence': ('Source fields used in classification, status and quality decisions','high','Optional only if no supporting evidence'),
    'country': ('Shared finishing assignment over all region polygons, ISO alpha-2','conditional','Outside shared boundaries; source-country labels do not restrict assignment'),
    'region': ('Shared region key from water_core.regions.assign, not admin name','conditional','Outside/unmatched boundaries; do not infer keys from names'),
    'lon': ('Validated finite DOUBLE lon_deg','high','Coordinate rejects remain upstream'),
    'lat': ('Validated finite DOUBLE lat_deg','high','Coordinate rejects remain upstream'),
    'included': ('Candidate inclusion: exclude explicit abandonment and reported unsafe water','review','Boolean policy, not a claim of functional/public supply'),
    'kept': ('included AND duplicate_of IS NULL after exact-coordinate observation linking','conditional','Cross-source finishing must recompute'),
    'reason': ('First lifecycle/quality exclusion; NULL iff included','review','Expected NULL on included records'),
    'duplicate_of': ('Latest included dated report at the exact coordinate; tied date requires agreeing source','conditional','Distinct simultaneous sources, unknown dates and ambiguous candidates stay unlinked'),
    'dup_rule': ('Exact-coordinate latest or same-date/source rule; no near-point matching','conditional','NULL when no duplicate link'),
    'raw': ('Only original non-null survey fields; excludes cleaned/processing derivations','high','Empty survey record is {}; no data invented'),
    'wpdx_record': ('Lossless complete WPdx CSV row, including derived columns and nulls','high','No missing records expected; replaces OSM-only matched extension'),
    'geometry': ('Validated Point(lon lat), reference WGS84 type, WKB GeoParquet','high','Coordinate rejects are counted separately'),
}


def audit(before,after,out,docs):
    out.mkdir(parents=True,exist_ok=True)
    con=duckdb.connect(config={'enable_geoparquet_conversion':False,'memory_limit':'2GB','threads':1})
    con.read_parquet(str(before)).create_view('before_original')
    con.read_parquet(str(after)).create_view('after')
    before_names = con.execute('DESCRIBE before_original').fetchall()
    missing = [n for n in TARGET_NAMES if n not in {r[0] for r in before_names}]
    con.execute('CREATE VIEW before AS SELECT *'+''.join(f',NULL::VARCHAR AS {quote(n)}' for n in missing)+' FROM before_original')
    n=con.execute('SELECT count(*) FROM after').fetchall()[0][0]
    assert con.execute('SELECT count(*) FROM before').fetchall()[0][0]==n
    contracts={c.name:c for c in WpdxDrinkingWater.columns()}
    rows=[]
    for field in TARGET_NAMES:
        rule,confidence,remaining=RULES[field]
        values={view:con.execute(f'SELECT {quote(field)},count(*) FROM {view} GROUP BY {quote(field)}').fetchall()
                for view in ['before','after']} if field not in ['raw','wpdx_record','geometry','feature_id','evidence','name'] else None
        def counts(view):
            if values is None:
                filled=con.execute(f'SELECT count({quote(field)}) FROM {view}').fetchall()[0][0]
                if field=='feature_id':
                    known=con.execute(f"SELECT count(*) FROM {view} WHERE feature_id LIKE 'wpdx:%'").fetchall()[0][0]
                else:known=filled
                return filled,known,0,0,0
            filled=known=undetermined=conflicting=not_applicable=0
            for value,count in values[view]:
                if value is None:continue
                filled+=count
                if value==Marker.undetermined:undetermined+=count;continue
                if value==Marker.conflicting:conflicting+=count;continue
                if value==Marker.not_applicable:not_applicable+=count;continue
                col=contracts.get(field)
                valid=not col.problems(pd.Series([value],dtype=object)) if col else True
                if field=='country':valid=isinstance(value,str) and len(value)==2
                if field=='region':valid=any(v==value for v,_ in values['after'] if v is not None)
                if valid:known+=count
            return filled,known,undetermined,conflicting,not_applicable
        b,bk,_,_,_=counts('before');a,ak,u,c,na=counts('after')
        rows.append(dict(field=field,before_mapped=b,before_mapped_pct=100*b/n,after_mapped=a,after_mapped_pct=100*a/n,
                         before_supported_value=bk,before_supported_pct=100*bk/n,after_supported_value=ak,after_supported_pct=100*ak/n,
                         remaining_null=n-a,undetermined=u,conflicting=c,not_applicable=na,
                         mapping_source_rule=rule,remaining_reason=remaining,confidence=confidence))
    field_audit=pd.DataFrame(rows)
    field_audit.to_csv(out/'field_audit.csv',index=False)
    # Keep only the small set of useful source attributes in an audit table.
    fields=['water_source_clean','water_source_category','water_tech_clean','water_tech_category','facility_type',
            'status_clean','clean_country_name','clean_country_id','clean_adm1']
    raw=['water_source','water_tech','status','status_id','source','adm1','adm2','adm3','country_id','report_date','install_year',
         'fecal_coliform_presence','fecal_coliform_value','subjective_quality_clean']
    def extraction(field,hashed=False):
        key='#'+field if hashed else field
        return f"json_extract_string(wpdx_record, '$.\"{key}\"') AS {quote('original_'+field if hashed else field)}"
    expressions=[extraction(f) for f in fields]+[extraction(f,True) for f in raw]
    con.execute('CREATE TEMP TABLE records AS SELECT feature_id,feature_type,layer,jmp_source,jmp_class,who_source,who_abstraction,'
                'potable,availability,country,region,observed,lon,lat,'
                "json_extract_string(wpdx_record,'$.row_id') AS row_id,"
                "json_extract_string(evidence,'$.status_detail') AS status_detail,"
                "json_extract_string(evidence,'$.classification_rule') AS class_rule,"
                "json_extract_string(evidence,'$.date_flag') AS date_flag,"
                +','.join(expressions)+' FROM after')
    queries={
        'source_technology_combinations': '''SELECT water_source_clean,water_tech_clean,water_source_category,water_tech_category,
            original_water_source,original_water_tech,facility_type,feature_type,layer,jmp_source,jmp_class,who_source,who_abstraction,
            class_rule,count(*) AS records FROM records GROUP BY ALL ORDER BY records DESC''',
        'unresolved_combinations': '''SELECT water_source_clean,water_tech_clean,original_water_source,original_water_tech,
            facility_type,jmp_source,jmp_class,who_source,who_abstraction,count(*) AS records,
            CASE WHEN jmp_source='conflicting' THEN 'Review source/outlet level or cleaned/raw contradiction; preserve conflict'
                 WHEN water_tech_clean='Kiosk' THEN 'Kiosk D.3 is known; JMP source/class not established without supply evidence'
                 WHEN water_source_clean='Undefined Well' THEN 'Groundwater known; protection unknown; keep undetermined'
                 ELSE 'Keep undetermined; exact additional evidence required' END AS recommended_default
            FROM records WHERE jmp_source IN ('undetermined','conflicting') OR jmp_class IN ('undetermined','conflicting')
            GROUP BY ALL ORDER BY records DESC''',
        'status_audit': '''SELECT status_clean,original_status_id,original_status,availability,status_detail,count(*) AS records
            FROM records GROUP BY ALL ORDER BY records DESC''',
        'others_status_detail': '''SELECT original_status_id,original_status,availability,status_detail,count(*) AS records
            FROM records WHERE status_clean='Others' GROUP BY ALL ORDER BY records DESC''',
        'availability_by_year': '''SELECT year(try_cast(observed AS DATE)) AS year,availability,status_detail,count(*) AS records
            FROM records GROUP BY ALL ORDER BY year,availability''',
        'historical_dates': '''SELECT row_id,observed,original_report_date,original_install_year,original_source,
            status_clean,date_flag FROM records WHERE observed<'2000-01-01' ORDER BY observed,row_id''',
        'missing_region_cases': '''SELECT row_id,clean_country_name,clean_country_id,original_country_id,
            clean_adm1,original_adm1,original_adm2,original_source,lon,lat,country,region,
            'Coordinates put these records in Antarctica; original-country/admin disagreement needs source correction' AS issue
            FROM records WHERE clean_adm1 IS NULL ORDER BY row_id''',
        'unassigned_regions': '''SELECT clean_country_name,clean_country_id,count(*) AS records FROM records WHERE region IS NULL GROUP BY ALL ORDER BY records DESC''',
        'quality_audit': '''SELECT original_fecal_coliform_presence,try_cast(original_fecal_coliform_value AS DOUBLE)>0 AS positive_value,
            original_subjective_quality_clean,potable,count(*) AS records FROM records GROUP BY ALL ORDER BY records DESC''',
        'facility_type_check': '''SELECT facility_type,jmp_class,count(*) AS records FROM records GROUP BY ALL ORDER BY records DESC''',
    }
    for name,sql in queries.items():
        con.execute(f'COPY ({sql}) TO ? (HEADER,FORMAT CSV)',[str(out/f'{name}.csv')])
    audit_lines=['# WPdx before/after mapping audit','',f'Baseline: `{before.name}`. Shared result: `{after.name}`. **{n:,} rows each.**','',
        'Filled counts mean non-NULL. Supported counts exclude markers and check the shared vocabulary/format; they do not establish truth or current service. '
        'A required `undetermined` value fills the schema without increasing known information. Before IDs/dates/admin names and availability were not in the common format.','',
        '| Field | Filled before | Filled after | Supported before → after | NULL after | Unknown / conflict / N.A. after | Confidence |',
        '|---|---:|---:|---:|---:|---|---|']
    for r in rows:
        audit_lines.append(f"| {r['field']} | {r['before_mapped']:,} ({r['before_mapped_pct']:.1f}%) | {r['after_mapped']:,} ({r['after_mapped_pct']:.1f}%) | {r['before_supported_value']:,} → {r['after_supported_value']:,} | {r['remaining_null']:,} | {r['undetermined']:,} / {r['conflicting']:,} / {r['not_applicable']:,} | {r['confidence']} |")
    audit_lines+=['','Full rules, remaining-NULL reasons and percentages: `outputs/wpdx_mapping/field_audit.csv`. '
                  'Unresolved source/technology combinations, ordered by frequency: `outputs/wpdx_mapping/unresolved_combinations.csv`.']
    (docs/'WPdx_mapping_audit.md').write_text('\n'.join(audit_lines)+'\n')
    # Schema-shaped documentation, with precisely the same required flags/vocabularies as code.
    schema=['# WPdx fit to the common OSM/mWater schema','',
        f'Generated from `water_core.schema.DrinkingWater`, `water_core.who` and the measured `{VERSION}` output. '
        'All 28 common columns match production order/reference types. OSM adds matched; WPdx instead adds wpdx_record. '
        'WPdx rule provenance is in evidence. The WPdx table has 29 columns.','',
        '**Required attributes use their vocabulary or `undetermined`, `conflicting`, `not_applicable`; they are never NULL. '
        'Filled ≠ known. No household basic/limited/safely-managed level is inferred.**','']
    group_order=['identity','attributes','location','status','source','geometry']
    for group in group_order:
        schema += [f'## {group.upper()}','', '| Column | Type | Required | Meaning and WPdx fit | WPdx filled | Supported |', '|---|---|---|---|---:|---:|']
        for r in rows:
            name=r['field'];col=contracts.get(name)
            g=col.group if col else 'source'
            if g!=group:continue
            dtype=col.dtype if col else 'str'
            if dtype=='geometry':dtype='WKB / GEOMETRY, EPSG:4326'
            required='yes' if col and not col.nullable else 'optional'
            if name=='feature_id':required='yes, unique'
            meaning=(col.description+'. ' if col else 'WPdx-specific applied-rule JSON; OSM uses a selector string. ')+r['mapping_source_rule']
            filled=f"{r['after_mapped_pct']:.2f}%"
            if name in ('included','kept'):
                true_count=con.execute(f'SELECT count(*) FROM after WHERE {name}').fetchall()[0][0]
                filled+=f" filled; {100*true_count/n:.2f}% true"
            schema.append(f"| `{name}` | {dtype} | {required} | {meaning.replace('|','/')} | {filled} | {r['after_supported_pct']:.2f}% |")
    schema += ['', '## Exact vocabularies', '',
               'All closed attributes additionally accept the three markers above. WHO multi-values use `;` for multiple codes and `/` for alternatives, e.g. `A.4;A.11` and `D.4/D.5`.']
    for name,col in contracts.items():
        if col.values and not name.startswith('who_'):
            schema += ['', f'**{name}:** '+', '.join(f'`{v}`' for v in col.values if v not in list(Marker))+'.']
    schema += ['', '| Feature type | Layer | Object meaning |', '|---|---|---|']
    for ft in FeatureType:schema.append(f'| `{ft.value}` | `{ft.layer.value}` | {ft.description} |')
    schema += ['', '## WHO components (not JMP household service classes)', '',
               'The six fields describe only stated system components. They do not assert that a point represents an entire system. '
               'Code labels below are the repository contract. [WHO Compendium](https://www.who.int/publications/i/item/9789240113992).', '',
               '| Component | Allowed code | Repository meaning |', '|---|---|---|']
    for w in Who:schema.append(f'| who_{COMPONENTS[w.component]} | `{w.value}` | {w.label} |')
    schema += ['', '## Stage ownership and limits', '',
        '`included` is the candidate exclusion verdict; `reason` records its first exclusion. '
        '`kept` is calculated at finishing as `included AND duplicate_of IS NULL`. '
        'This output applies explicit abandonment/negative-quality exclusions and exact-coordinate observation links. '
        'Same-date reports collapse only when their stated source agrees. Multiple distinct latest sources leave '
        'ambiguous older reports separate; no observation is dropped. Cross-source finishing must recompute '
        '`duplicate_of`, `dup_rule` and `kept` under an agreed policy.', '',
        '`country` and `region` use the same shared region keys through `water_core.regions.assign`. '
        'All shared polygons are searched regardless of the stated country. Original administrative names remain '
        'in raw/wpdx_record. Unmatched points remain NULL; source names are never used as region keys.', '',
        'See [mapping rules and decisions](WPdx_mapping.md) and [before/after audit](WPdx_mapping_audit.md).']
    (docs/'WPdx_schema.md').write_text('\n'.join(schema)+'\n')
    # Machine-readable per-field rules also support notebook display.
    pd.DataFrame([dict(field=f,mapping_source_rule=r[0],confidence=r[1],remaining_reason=r[2]) for f,r in RULES.items()]).to_csv(out/'field_rules.csv',index=False)
    print('Audit written:',out,'; schema and before/after Markdown:',docs)
    con.close()
    return field_audit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--before',type=Path,default=ROOT/'data/processed/wpdx_basic.parquet')
    p.add_argument('--after',type=Path,default=ROOT/'data/wpdx_basic.parquet')
    p.add_argument('--out',type=Path,default=ROOT/'outputs/wpdx_mapping')
    a=p.parse_args();audit(a.before,a.after,a.out,ROOT/'docs/datasets')


if __name__=='__main__':main()
