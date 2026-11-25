#!/usr/bin/env bash
#SBATCH --job-name=ui-walking-africa
#SBATCH --time=04:00:00
#SBATCH --partition=jobs
#SBATCH --account=dslab_jobs
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
# Submit from this checkout's root. Never source the shared cluster configuration.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
export WALKING_ENV_PREFIX=/work/courses/dslab/team-02/morris/miniforge3/envs/eawag-water
export PATH="$WALKING_ENV_PREFIX/bin:$PATH"
export WATER_DATA="${WATER_DATA:-$PWD/data}"
export WATER_AREA=africa
export UI_WORKERS=4
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 GDAL_NUM_THREADS=1
export TIPPECANOE_MAX_THREADS=4
export PYTHONPATH="$PWD/water_core/src:$PWD/ui_pipeline/src${PYTHONPATH:+:$PYTHONPATH}"
export MPLCONFIGDIR="${TMPDIR:-/tmp}/eawag-matplotlib-${SLURM_JOB_ID:-local}"
# Prevent concurrent writers from sharing deterministic atomic temporary/cache paths.
mkdir -p "$WATER_DATA/derived/ui/cache/africa"
exec 9>"$WATER_DATA/derived/ui/cache/africa/walking.lock"
flock -n 9 || { echo "Another Africa walking job is already running" >&2; exit 1; }
echo "$(date) $(hostname): walking Africa; data $WATER_DATA; workers $UI_WORKERS; memory ${SLURM_MEM_PER_NODE:-unknown} MiB"
trap 'echo "Walking/UI job interrupted or failed; rerun the same command to reuse completed cache windows." >&2' ERR TERM
python -m ui_pipeline check --area africa --walking
python -m ui_pipeline run --area africa --walking
