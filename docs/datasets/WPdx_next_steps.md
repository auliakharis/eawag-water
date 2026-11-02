# WPdx: group decisions and next steps

Prepared for the team discussion on 27 October 2026.

## Where we are now

We have converted the available WPdx-Basic export into
`data/processed/wpdx_basic.parquet`. It contains **838,209 records** and matches
the OSmWater reference's 29-column structure and data types. Every record has a
Point geometry labelled WGS84. Original attributes are stored in `raw`, and the
conversion rules applied to each record are stored in `matched`.

The file passed technical validation: no coordinates were rejected by the
numeric/range checks, no records were lost, and the exported values match the
conversion results. This makes it ready for an integration trial. It does **not**
mean that every location or classification has been independently verified, or
that each row represents a different physical water point. No deduplication has
been performed.

## What is already agreed

We use `access_point` as the provisional layer and conservative source-type
mappings. When evidence is ambiguous, we use `water_point` and leave JMP fields
NULL, meaning unresolved. We preserve operational statuses such as “Functional,
needs repair” and “Functional, not in use”. We do not infer potability, household
service levels, or detailed WHO classifications. These decisions do not need to
be reopened before the first integration trial.

## What we need to agree on as a group

| Decision | Why it matters | Suggested starting point |
|---|---|---|
| **What does one database record represent?** An observation at a date, or one physical facility? | Two records can describe the same well in different years. Treating them as separate facilities would inflate infrastructure counts. | Keep source observations intact; agree how a later facility-level view will connect them. |
| **How do we identify records across sources and updates?** | Basic `row_id` is unique in this export, but its stability across downloads is unconfirmed. It is not a verified physical-facility ID. | Use `(source, feature_id)` to identify records within this snapshot. Record the input version; verify ID stability before combining later snapshots. |
| **What do `kept` and `included` mean?** | Different interpretations across OSM, mWater, and WPdx would produce inconsistent filtering. For example, a non-functional well may still be relevant infrastructure. | Define each flag, the exclusion criteria, and how reasons are recorded. Until then, keep the flags NULL. |
| **How will we handle repeated observations and cross-source duplicates?** | Nearby points may be the same facility, different facilities, or different parts of one system. | Agree candidate-matching criteria and review a small set together before deleting or merging anything. Do not choose a distance threshold without examples. |
| **Which source wins when attributes disagree?** | OSM might call a location a tap while WPdx calls it a well. A newer report may also give a different operational status. | Preserve both records and their dates first. Agree how location, date, contributor, and evidence affect any later combined value. |
| **How much classification detail do we require?** | 158,215 records use the ambiguous/unmapped fallback. Another record can be a known well while its protection level remains unknown. | Keep conservative NULLs initially. Review frequent source/technology combinations before adding rules; do not fill gaps merely to reduce missing values. |
| **What does “unknown” look like in the shared database?** | WPdx uses NULL for unresolved classifications; the OSM reference also contains labels such as `undetermined` and `not_applicable`. | Agree their meanings and query behaviour across all three pipelines. Do not silently treat unknown as false or excluded. |

For example, “Borehole/Tubewell” together with “Public Tapstand” may describe the
source and outlet of a system. We currently avoid choosing one interpretation.
Also, a JMP class of `improved` describes source design; it does not establish
that the water is safe to drink or that households receive a particular service
level.

## Next steps for the WPdx work

1. **Run a small integration trial with the teammates.** Read the WPdx, OSM, and
   mWater files through the intended shared workflow. Check column compatibility,
   geometry handling, NULL behaviour, and source-specific record IDs. Keep the
   source files unchanged. Success means the files can be queried together
   without losing records or changing their meanings.

2. **Verify the remaining source assumptions.** Confirm WPdx's coordinate
   reference system from its documentation and investigate `row_id` stability.
   Record the download date, source URL, and an input checksum for reproducibility.
   Check the terms before redistributing the combined dataset. These checks do
   not require inventing new IDs or changing coordinates.

3. **Inspect geographic and time coverage.** Produce country counts, observation
   date ranges, and a map of unusual locations. Valid numeric coordinates can
   still be misplaced. Parse dates into a separate analysis field while retaining
   the original date text. Establish what this particular export covers before
   describing it as a complete or current global inventory.

4. **Review ambiguous classifications.** Count the most common unresolved
   source/technology combinations and bring representative examples to the
   group. Agree new rules only where evidence supports them. Version any revised
   rules and retain their history in `matched`.

5. **Prototype matching after the group decisions.** Start with one manageable
   overlapping area. Separate repeated WPdx observations from possible OSM/mWater
   matches, inspect examples, and measure mistaken matches before scaling up.
   Preserve the original records and report how proposed merges affect counts.

6. **Publish a versioned integration input.** Once approved changes are made,
   regenerate a new output file and validation report. Check record counts,
   rejected coordinates, schema, geometry, classifications, provenance, and NULL
   counts again. Keep the current export as the baseline for comparison.

For the meeting, aim to leave with definitions for records and inclusion flags,
a small area for the integration trial, and an owner for each follow-up. Detailed
WHO mappings and population-served estimates can remain later work.

Implementation details: [WPdx mapping](WPdx_mapping.md).
Measured export results: [WPdx validation](WPdx_validation.md).
