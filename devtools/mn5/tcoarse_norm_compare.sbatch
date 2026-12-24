#!/bin/bash
#SBATCH --job-name=tcoarse_norm
#SBATCH --account=bsc72
#SBATCH --qos=acc_debug
#SBATCH --gres=gpu:1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=20
#SBATCH --time=01:00:00
#SBATCH --output=/gpfs/scratch/bsc72/acanella/tcoarse_verify/norm/norm_%j.out
#SBATCH --error=/gpfs/scratch/bsc72/acanella/tcoarse_verify/norm/norm_%j.err
#
# Does normalizing the ESMC embeddings change the predictions?
#
# inference.nf generates them un-normalized and the plugin's blocks match it.
# The author's own emb_generator.sh passes -norm. Which of the two the shipped
# classifiers were trained on is not recorded anywhere, and job 50506393 gave a
# reason to care: on un-normalized embeddings every one of the eleven TCRs
# scored tcoarse_seq between 0.9993 and 0.99999.
#
# The same input, the same node, the same model, the same kernels, twice --
# only the -norm flag differs. The run after this one is a question for the
# author, not a conclusion: nothing here says which answer is correct, because
# neither repository holds a reference output.

set -euo pipefail
trap 'echo "FAILED at line $LINENO (exit $?)" >&2' ERR

RUN_ROOT=/gpfs/scratch/bsc72/acanella/tcoarse_verify
TCOARSE_MN5=/gpfs/projects/bsc72/acanella/Repos/TCoaRse
ENV_PY=/gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/bin/python
HARNESS_PY="$RUN_ROOT/harness_venv/bin/python"
HARNESS="$RUN_ROOT/plugin/devtools/run_tcoarse_examples.py"
ESMC_LINK="$RUN_ROOT/esmc_link"

module purge
ml intel mkl python cuda singularity/4.1.5

# After the modules, never before (see devtools/mn5/README.md).
unset PYTHONPATH PYTHONHOME
export PATH=/gpfs/projects/bsc72/conda_envs/hmm/bin:$PATH
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export HORUS_PATH="$RUN_ROOT/horus"
export PYTHONPATH="$RUN_ROOT/plugin/devtools/mn5/sdpa_fix"

echo "Start   : $(date -Is)"
echo "Host    : $(hostname)  Job: ${SLURM_JOB_ID:-none}"
cat "$RUN_ROOT/plugin/VERSION.txt" 2>/dev/null || echo "VERSION.txt absent"

CUDNN_SDP=$("$ENV_PY" -c "import torch; print(torch.backends.cuda.cudnn_sdp_enabled())" | tail -n 1)
echo "cudnn_sdp_enabled: $CUDNN_SDP"
if [ "$CUDNN_SDP" != "False" ]; then
    echo "FAIL: the cuDNN attention backend is still on"; exit 1
fi

run_one() {
    # $1 = work folder, $2.. = extra harness arguments
    local work="$1"; shift
    rm -rf "$work"
    "$HARNESS_PY" "$HARNESS" \
        --layout test_af3 \
        --steps esmc \
        --esmc-weights "$ESMC_LINK" \
        --device cuda \
        --cpus "${SLURM_CPUS_PER_TASK:-20}" \
        --tcoarse "$TCOARSE_MN5" \
        --python "$ENV_PY" \
        --work "$work" \
        "$@"
}

A_RC=0
B_RC=0

echo "=============================================================="
echo "A: un-normalized, as inference.nf and the blocks"
echo "=============================================================="
run_one "$RUN_ROOT/norm/un_normalized" || A_RC=$?
echo "A exit $A_RC"

echo "=============================================================="
echo "B: normalized, as the author's emb_generator.sh"
echo "=============================================================="
run_one "$RUN_ROOT/norm/normalized" --normalized || B_RC=$?
echo "B exit $B_RC"

if [ "$A_RC" -eq 0 ] && [ "$B_RC" -eq 0 ]; then
    echo "=============================================================="
    echo "Side by side"
    echo "=============================================================="
    "$HARNESS_PY" "$RUN_ROOT/plugin/devtools/mn5/compare_predictions.py" \
        "$RUN_ROOT/norm/un_normalized/final_results/tcoarse_predictions.csv" \
        "$RUN_ROOT/norm/normalized/final_results/tcoarse_predictions.csv" \
        --labels un-normalized normalized

    # The embeddings themselves, so the comparison is anchored in what actually
    # changed and not only in what the classifiers made of it.
    "$ENV_PY" - <<'PY'
import h5py
import numpy as np

root = "/gpfs/scratch/bsc72/acanella/tcoarse_verify/norm"
for label in ("un_normalized", "normalized"):
    path = f"{root}/{label}/results/example_embeddings.h5"
    with h5py.File(path, "r") as handle:
        keys = list(handle.keys())
        sample = np.asarray(handle[keys[0]][()], dtype=np.float64).ravel()
    print(f"{label:14} keys {len(keys):4}  first key '{keys[0]}'  "
          f"L2 {np.linalg.norm(sample):.4f}  mean {sample.mean():+.5f}  "
          f"absmax {np.abs(sample).max():.4f}")
PY
else
    echo "One of the runs failed; not comparing."
fi

cd "$TCOARSE_MN5"
sha256sum -c ../TCoaRse.manifest.sha256 --quiet || echo "ABOVE: files differ from the manifest"
echo "CHECKOUT CLEAN CHECK DONE"

echo "End     : $(date -Is)"
[ "$A_RC" -eq 0 ] && [ "$B_RC" -eq 0 ]
