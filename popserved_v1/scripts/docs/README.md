Regenerate `Population_Served_Schema.docx` from a built package (needs `pip install python-docx`):

```bash
.venv/bin/python scripts/docs/collect_doc_stats.py deliverables/population_served_100m stats.json
python scripts/docs/make_schema_doc.py deliverables/population_served_100m/Population_Served_Schema.docx stats.json
```
