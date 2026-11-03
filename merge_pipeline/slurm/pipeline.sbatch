#!/usr/bin/env bash
#SBATCH --job-name=merge-pipeline
#SBATCH --time=01:00:00
#SBATCH --mem=16G
# Every source's drinking-water dataset of $WATER_AREA -> derived/merged/ (merged table, candidate pairs) + report.
set -euo pipefail
source slurm/activate.sh
echo "$(date) $(hostname): $(nproc) cores, mem ${SLURM_MEM_PER_NODE:-?} MB"
python -m merge_pipeline check  # again on the compute node: mounts differ from the login node
python -m merge_pipeline run
