#!/usr/bin/env bash
# Full-resolution global run: WorldPop 100 m for every country, ADM1/ADM2 ladders, and population estimates
# for every feature of the team's OSM file; then the deliverable in deliverables/population_served_100m/
# (the 1 km package is left untouched).
#
#   nohup scripts/run_overnight.sh > data/processed/global/run_100m.log 2>&1 &
#
# ~12-15 GB of downloads (cached in data/raw/worldpop/), a few hours in total. Resumable: countries
# already done are skipped, so rerun the same command after an interruption or a failed download.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
OSM=osm_world_drinking_water.parquet
$PY scripts/prefetch_worldpop.py --resolution 100m --points "$OSM"
# up to three passes: later passes only retry countries that failed (mostly download timeouts)
for pass in 1 2 3; do
  echo "=== pass $pass $(date)"
  $PY scripts/global_subnational.py --resolution 100m --workers 6 --points "$OSM"
done
$PY scripts/build_database.py --resolution 100m
echo "=== done $(date)"
