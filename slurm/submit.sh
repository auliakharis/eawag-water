#!/usr/bin/env bash
# Check inputs on the login node (seconds), then submit a pipeline's job script with the account and a log under logs/:
#   bash slurm/submit.sh osm_pipeline/slurm/pipeline.sbatch [extra sbatch options, e.g. --time=04:00:00]
# The pipeline is the job script's top folder; its `check` command runs first.
set -euo pipefail
cd "$(dirname "$0")/.."
job=${1:?usage: submit.sh <pipeline>/slurm/<job>.sbatch [sbatch options]}
shift
[[ -f $job ]] || { echo "no job script $job" >&2; exit 1; }
source slurm/activate.sh
python -m "${job%%/*}" check || { echo "preflight failed: not submitting" >&2; exit 1; }
mkdir -p logs
sbatch --account="$SLURM_ACCOUNT" --output="logs/%x-%j.out" "$@" "$job"
