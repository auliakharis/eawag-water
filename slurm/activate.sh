# Sourced by the job scripts and submit.sh (from the repo root): cluster settings + the env.
source slurm/config.sh
if [[ ! -x $MAMBA_ROOT_PREFIX/bin/micromamba || ! -d $ENV_PREFIX ]]; then
  echo "env not found at $ENV_PREFIX: run 'bash slurm/setup_env.sh' on a login node first" >&2
  exit 1
fi
set +u  # conda activation scripts read unset variables
eval "$("$MAMBA_ROOT_PREFIX/bin/micromamba" shell hook -s bash)"
micromamba activate "$ENV_PREFIX"
set -u
