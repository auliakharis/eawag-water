#!/usr/bin/env bash
#SBATCH --job-name=osm-discover
#SBATCH --time=04:00:00
#SBATCH --cpus-per-task=2
#SBATCH --mem=24G
# Alias candidates for review: one tag-count pass over the full source (optional, independent of the pipeline).
set -euo pipefail
source slurm/activate.sh
python -m osm_pipeline discover
