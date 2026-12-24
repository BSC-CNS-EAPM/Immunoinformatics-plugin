#!/bin/bash
#SBATCH --job-name=tcoarse_esmcA
#SBATCH --account=bsc72
#SBATCH --qos=acc_debug
#SBATCH --gres=gpu:1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=20
#SBATCH --time=01:30:00
#SBATCH --output=/gpfs/scratch/bsc72/acanella/tcoarse_verify/jobA/jobA_%j.out
#SBATCH --error=/gpfs/scratch/bsc72/acanella/tcoarse_verify/jobA/jobA_%j.err
#
# Job A of docs/superpowers/plans/2026-12-24-tcoarse-mn5-debug-verification.md.
#
# Runs the three TCoaRse steps that have never executed -- ESMC Embeddings,
# Sequence Predictor, Bimodal Predictor -- plus everything the bimodal one
# reads, through the plugin's own command builders.
#
# What it establishes: that TCoaRse's scripts accept the commands the plugin
# builds, that the weights override decides which checkpoint is read, and that
# a missing weights folder fails fast on a node with no internet. What it does
# NOT establish: whether any prediction is correct. There is no reference
# output in either repository to compare a score against.
#
# Submit from alogin (the ACC module tree). acc_debug allows one job per user,
# running or pending.

set -euo pipefail
trap 'echo "FAILED at line $LINENO (exit $?)" >&2' ERR

RUN_ROOT=/gpfs/scratch/bsc72/acanella/tcoarse_verify
TCOARSE_MN5=/gpfs/projects/bsc72/acanella/Repos/TCoaRse
ENV_PY=/gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/bin/python
HARNESS_PY="$RUN_ROOT/harness_venv/bin/python"
HARNESS="$RUN_ROOT/plugin/devtools/run_tcoarse_examples.py"
ESMC_LINK="$RUN_ROOT/esmc_link"
SIF_SHA=aba0b2793f749865c694f52728d419d0c2157abc651303eae883e50a11e29715

# The modules Alex's own emb_generator.sh loads. python/3.12.1 refuses to load
# without intel and mkl; singularity is what pyDock runs inside.
module purge
ml intel mkl python cuda singularity/4.1.5

# AFTER the modules, never before: the python module exports PYTHONHOME and
# PYTHONPATH pointing at /apps, and with those set the venv silently imports
# the system transformers 4.44.0 instead of the Biohub fork that is the only
# one able to read this checkpoint.
unset PYTHONPATH PYTHONHOME

# anarci shells out to hmmscan, which is not in the env.
export PATH=/gpfs/projects/bsc72/conda_envs/hmm/bin:$PATH
# A compute node has no internet. Say so, so that a fallback to the hub fails
# immediately instead of hanging on a connection it will never get.
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export HORUS_PATH="$RUN_ROOT/horus"

echo "=============================================================="
echo "Start   : $(date -Is)"
echo "Host    : $(hostname)"
echo "Job     : ${SLURM_JOB_ID:-none}  CPUs: ${SLURM_CPUS_PER_TASK:-?}"
echo "=============================================================="

nvidia-smi || echo "WARNING: nvidia-smi failed"

echo "--- interpreters"
echo "harness : $HARNESS_PY"
echo "tcoarse : $ENV_PY"
# The guard that matters most: if this prints a path under /apps, the module
# environment won the import and nothing below is worth reading.
TRANSFORMERS_AT=$("$ENV_PY" -c "import transformers; print(transformers.__file__)")
echo "transformers: $TRANSFORMERS_AT"
case "$TRANSFORMERS_AT" in
    /gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/*) ;;
    *) echo "FAIL: transformers resolved outside the esmc env"; exit 1 ;;
esac

"$ENV_PY" -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda, 'available', torch.cuda.is_available())"

echo "--- what is being run"
cat "$RUN_ROOT/plugin/VERSION.txt" 2>/dev/null || echo "VERSION.txt absent"
echo -n "pydock.sif: "
if echo "$SIF_SHA  $TCOARSE_MN5/pydock/pydock.sif" | sha256sum -c --quiet; then
    echo "matches the laptop image"
else
    echo "FAIL: pydock.sif is not the expected image"; exit 1
fi

echo "=============================================================="
echo "Weight load check (Review Focus 6)"
echo "=============================================================="
"$ENV_PY" "$RUN_ROOT/plugin/devtools/mn5/check_esmc_weights.py" "$ESMC_LINK" --device cuda

echo "=============================================================="
echo "Main run: the esmc group on test_af3"
echo "=============================================================="
rm -rf "$RUN_ROOT/jobA/run"
"$HARNESS_PY" "$HARNESS" \
    --layout test_af3 \
    --steps esmc \
    --esmc-weights "$ESMC_LINK" \
    --device cuda \
    --cpus "${SLURM_CPUS_PER_TASK:-20}" \
    --tcoarse "$TCOARSE_MN5" \
    --python "$ENV_PY" \
    --work "$RUN_ROOT/jobA/run"

echo "=============================================================="
echo "Negative control: weights that are not there"
echo "=============================================================="
# Expected: a fast, non-zero exit. A zero exit means it reached the hub, and a
# 124 means it hung trying to -- either way the override is not protecting an
# offline node the way the plugin assumes. This must not abort the job.
rm -rf "$RUN_ROOT/jobA/negative"
set +e
timeout 600 "$HARNESS_PY" "$HARNESS" \
    --layout test_af3_server \
    --steps copy,metadata,embeddings \
    --esmc-weights "$RUN_ROOT/does_not_exist" \
    --device cuda \
    --cpus "${SLURM_CPUS_PER_TASK:-20}" \
    --tcoarse "$TCOARSE_MN5" \
    --python "$ENV_PY" \
    --work "$RUN_ROOT/jobA/negative"
echo "NEGATIVE CONTROL exit $?"
set -e

echo "=============================================================="
echo "Did anything write into TCoaRse?"
echo "=============================================================="
cd "$TCOARSE_MN5"
sha256sum -c ../TCoaRse.manifest.sha256 --quiet || echo "ABOVE: files differ from the manifest"
echo "CHECKOUT CLEAN CHECK DONE"

echo "End     : $(date -Is)"
