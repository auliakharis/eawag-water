#!/usr/bin/env bash
# Install micromamba and the env of all pipelines into scratch. Run once on a login node:
#   bash slurm/setup_env.sh
# Re-running updates the env to environment.yml. Needs ~2 GB and ~60k files on scratch.
set -euo pipefail
cd "$(dirname "$0")/.."
source slurm/config.sh

mm=$MAMBA_ROOT_PREFIX/bin/micromamba
if [[ ! -x $mm ]]; then
  case $(uname -m) in
    x86_64) platform=linux-64 ;;
    aarch64) platform=linux-aarch64 ;;
    *) echo "unsupported architecture $(uname -m)" >&2; exit 1 ;;
  esac
  mkdir -p "$MAMBA_ROOT_PREFIX"
  curl -fsSL "https://micro.mamba.pm/api/micromamba/$platform/latest" | tar -xj -C "$MAMBA_ROOT_PREFIX" bin/micromamba
fi

if [[ -d $ENV_PREFIX ]]; then
  "$mm" update -y -p "$ENV_PREFIX" -f environment.yml
else
  "$mm" create -y -p "$ENV_PREFIX" -f environment.yml
fi
for project in */pyproject.toml; do  # water_core and every pipeline
  "$mm" run -p "$ENV_PREFIX" pip install --no-deps -e "$(dirname "$project")"
done
"$mm" clean --all -y  # drop the package cache: scratch is capped at 100 GiB / 1M files
"$mm" run -p "$ENV_PREFIX" python -m osm_pipeline schema > /dev/null && echo "env ready: $ENV_PREFIX"
du -sh "$MAMBA_ROOT_PREFIX"
