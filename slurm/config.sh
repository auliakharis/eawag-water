# Cluster settings shared by setup_env.sh, submit.sh and the job scripts. Edit the paths to yours.
export SLURM_ACCOUNT=dslab_cpu  # CPU only, max 4 h per job; dslab / dslab_jobs add a GPU
export MAMBA_ROOT_PREFIX=/scratch/users/$USER/micromamba  # micromamba + env; package cache is cleaned after install
export ENV_PREFIX=$MAMBA_ROOT_PREFIX/envs/eawag-water
export WATER_DATA=/work/courses/dslab/team-02/ulysse/data  # regions, per-source caches and features, outputs
export WATER_AREA=world
export OSM_PBF=/scratch/users/$USER/planet-latest.osm.pbf  # the world extract
export PIP_NO_CACHE_DIR=1  # ~/.cache links to scratch
