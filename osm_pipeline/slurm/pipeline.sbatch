#!/usr/bin/env bash
#SBATCH --job-name=osm-pipeline
#SBATCH --time=08:00:00
#SBATCH --cpus-per-task=2
#SBATCH --mem=24G
# Source -> prefilter (one pass, cached under $WATER_DATA) -> regions -> category features.
# Every step reuses its cached output, so resubmitting resumes where a failed job stopped.
set -euo pipefail
source slurm/activate.sh
echo "$(date) $(hostname): $(nproc) cores, mem ${SLURM_MEM_PER_NODE:-?} MB, TMPDIR=${TMPDIR:-unset}"
python -m osm_pipeline check  # again on the compute node: $TMPDIR and mounts differ from the login node
python -m osm_pipeline prefilter
python -m osm_pipeline extract
