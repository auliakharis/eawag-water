#!/usr/bin/env bash
#SBATCH --job-name=wpdx-pipeline
#SBATCH --time=01:00:00
#SBATCH --mem=8G
# $WATER_DATA/raw/wpdx/wpdx_basic_global.csv -> derived/wpdx/features/world/drinking_water.parquet + audit tables.
set -euo pipefail
source slurm/activate.sh
echo "$(date) $(hostname): $(nproc) cores, mem ${SLURM_MEM_PER_NODE:-?} MB"
python -m wpdx_pipeline check  # again on the compute node: mounts differ from the login node
python -m wpdx_pipeline run    # ~10 min, ~3.5 GB peak (DuckDB capped at 2 GB, spills to derived/wpdx/cache)
python -m wpdx_pipeline audit
