#!/usr/bin/env bash
#SBATCH --job-name=ui-pipeline
#SBATCH --time=02:00:00
#SBATCH --cpus-per-task=6
#SBATCH --mem=24G
# Merged records + regions + HRSL ($WATER_DATA/population/hrsl/) of $WATER_AREA -> derived/ui/<area>/ for the map.
set -euo pipefail
source slurm/activate.sh
echo "$(date) $(hostname): $(nproc) cores, mem ${SLURM_MEM_PER_NODE:-?} MB"
python -m ui_pipeline check  # again on the compute node: mounts differ from the login node
UI_WORKERS=4 python -m ui_pipeline run  # africa: ~14 min, ~7 GB peak with 4 workers
