#!/usr/bin/env bash
#SBATCH --job-name=ui-walking
#SBATCH --time=04:00:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
# The map's files with the walking-adjusted Hybrid (Africa only; WALKING.md): inputs and outputs as for pipeline.sbatch,
# plus inputs.friction. From the repo root: bash slurm/submit.sh ui_pipeline/slurm/walking.sbatch
# Rerunning resumes from the completed routing tiles in the cache.
set -euo pipefail
source slurm/activate.sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 GDAL_NUM_THREADS=1  # one thread per worker process
echo "$(date) $(hostname): $(nproc) cores, mem ${SLURM_MEM_PER_NODE:-?} MB"
python -m ui_pipeline check --area africa --walking  # again on the compute node: mounts differ from the login node
UI_WORKERS=4 python -m ui_pipeline run --area africa --walking  # also writes walking-jmp.{csv,png,svg}
