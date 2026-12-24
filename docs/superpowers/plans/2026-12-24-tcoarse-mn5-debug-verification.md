# TCoaRse on MareNostrum 5: debug-queue verification plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run, for the first time, the three ESMC steps (ESMC Embeddings,
Sequence Predictor, Bimodal Predictor) and a real Horus-block submission on
MareNostrum 5's debug queues, and prove that the ESMC weights override
(`write_esmc_config`) is the thing that decides which weights are loaded.

**Architecture:** Two kinds of job, run one at a time. **Job A** runs the
existing harness (`devtools/run_tcoarse_examples.py`, extended here with the
`bi` step and the ESMC shim) inside a hand-written `acc_debug` sbatch: it checks
that TCoaRse's scripts accept the plugin's ESMC commands on a GPU node. **Job B**
(and optionally **Job C**) are submitted *by the plugin's own blocks* from a
running Horus, so that `launchCalculationAction`, `bsc_calculations.mn5`, the
uploads, the module and conda lines and `downloadResultsAction` run for real.
The weights override is made observable by pointing it at a **symlink** whose
path differs from TCoaRse's hardcoded one, so the loader's log line names which
config won.

**Tech Stack:** Python 3.10 TCoaRse environment on MN5 (torch + transformers),
SLURM via `bsc_calculations.mn5`, Singularity for pyDock, Horus with this
plugin built from `feat/tcoarse-inference`.

**Spec:** `docs/superpowers/reports/2026-12-23-tcoarse-plugin-update.md`
("What is still unchecked", items 1 and the cluster half of 3) and the harness
plan it followed, `docs/superpowers/plans/2026-12-23-tcoarse-example-verification.md`.

---

## Pre-flight values

Every task below reads these. **Task 0 fills this table from MN5; no later
task starts while a row is empty.** The "Expected" column is what the vault and
the code suggest, not a confirmed fact.

| Key | Expected | Confirmed |
|---|---|---|
| `ESMC_WEIGHTS` | `/gpfs/projects/bsc72/weights/ESMC-6B`, a Hugging Face snapshot (`config.json`, tokenizer files, `*.safetensors`, and any custom modelling `.py` that `trust_remote_code=True` needs) | **Present, readable, 24 GB**, 6 shards, owner `bsc449190`, dated 2 Jul. **Old checkpoint format**: `ESMCForMaskedLM`, `d_model`/`n_layers`, no `auto_map`, no `.py`. See [findings](#pre-flight-findings-2026-12-24) |
| `TCOARSE_MN5` | a clone at `ae599e4` under `/gpfs/projects/bsc72/acanella/Repos/TCoaRse`, with `pydock/pydock.sif` as a real 347 MB file, not a Git LFS pointer **Staged 2026-12-24** at `/gpfs/projects/bsc72/acanella/Repos/TCoaRse`: an rsync copy of the laptop `ae599e4`, not a git checkout, `pydock.sif` checksum-verified. See `devtools/mn5/README.md` |
| `ENV_PY` | a TCoaRse env under `/gpfs/projects/bsc72/conda_envs/`, with torch built for the ACC driver, transformers, anarci, h5py, xgboost, pdb-tools None in `bsc72/conda_envs/`. **Use the author's: `/gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/bin/python`**, read-only. See [resolution](#resolution-the-authors-environment) |
| `ACCOUNT` | `bsc72` | `bsc72` (QoS: acc_bscls, acc_debug, acc_interactive, gp_bscls, gp_debug, gp_hbm, gp_interactive) |
| `GPU_QOS` / walltime / per-user cap | `acc_debug` / 2 h / one job in any state | `acc_debug` / `02:00:00` / **MaxSubmitPU 1, MaxJobsPU 1**, ≤ 8 nodes |
| `CPU_QOS` / walltime | `gp_debug` / 2 h | `gp_debug` / `02:00:00` / MaxJobsPU 1 (MaxSubmitPU 366) |
| `CPUS_PER_GPU` | 20 (80 cores, 4 GPUs per ACC node) | 20 requested with `gpu:1`; `--test-only` reports "40 processors" (SMT), partition `acc` |
| `GPU_SUBMIT_HOST` | `alogin1/2` (ACC module tree); whether `glogin` may submit to `acc_debug` at all | `--test-only` accepted from **both** `alogin2` and `glogin2`. Submit from `alogin2` anyway: the job inherits the login node's module tree |
| `SINGULARITY_MODULE` | `singularity`, available on the ACC tree | `singularity/3.11.5` or `singularity/4.1.5`, on both trees; no binary without the module |
| `HORUS` | which Horus runs the blocks (laptop app or `ml Horus` on MN5), its `bsc_calculations` version, and the names of its MN5 remotes (dispatch matches `glogin`/`alogin` **in the remote's name**, `slurm_utils.py:452`) | **Open: user to say.** No `horus` binary on the laptop's `PATH`; the laptop `horus` env lacks `bsc_calculations` |
| `RUN_ROOT` | `/gpfs/scratch/bsc72/acanella/tcoarse_verify` | **created**, holds `plugin/`, `horus/`, `harness_venv/`, `esmc_link`, `probe/` |
| `HARNESS_PY` | — | `$RUN_ROOT/harness_venv/bin/python` (3.9.21, pydantic + pathvalidate). **Runs the harness**; `ENV_PY` runs TCoaRse and is what `--python` names |
| `ESMC_LINK` | `$RUN_ROOT/esmc_link` → `$ESMC_WEIGHTS` | **created**, and the override verified: see `devtools/mn5/README.md` |

### Pre-flight findings (2026-12-24)

**Blocker: the environment the plugin documents cannot load the MN5 weights.**

- With `devtools/tcoarse-env.yml`'s `transformers==5.14.1` and no `esm`,
  `AutoConfig.from_pretrained(<MN5 config>, local_files_only=True, trust_remote_code=True)`
  fails offline: *model type `esmc` … Transformers does not recognize this
  architecture*. (Tested on the laptop with the four small JSON files copied
  from MN5; no weights loaded.)
- TCoaRse's `requirements.txt` asks for `esm>=3.4.1,<3.5` "Required by the
  current ESMC Hub remote code", and `transformers>=4.57.6`. The plugin's env
  file has no `esm` at all.
- The **Hub** revision `17c9587` (modified 2026-12-07) is a different checkpoint
  layout: `auto_map` → `modeling_esmc_remote.py`, `EsmcForMaskedLM`,
  `hidden_size`/`num_hidden_layers`. Its 1048 tensor names share **0** with the
  MN5 snapshot's 1048 (`esmc.embed.weight`, `esmc.transformer.blocks.N.…` versus
  `esmc.embed_tokens.weight`, `esmc.layers.N.…`).
- So the current Hub remote code would not find these tensors. If it loads at
  all, transformers initialises the missing ones **at random** and prints a
  warning, and the pipeline then "succeeds" with garbage embeddings. Review
  Focus 6 pins this.
- The MN5 snapshot's README says to install `esm` from `Biohub/esm@main` and
  load it with `AutoModelForMaskedLM`. Whether a 3.4.x `esm` registers the old
  `esmc` type with transformers, when `emb_generator.py` never imports `esm`,
  is **not established**.
- The hardcoded `ESMC_DIR` means TCoaRse's author ran against this folder on
  MN5 with *some* working environment. That environment is the one to find, not
  rebuild by guesswork. Owner of the weights folder: `bsc449190`.
- Which checkpoint the shipped `tcoarse_seq.json` / `tcoarse_bi.json` were
  trained on is unknown, and it decides which weights Job A must use. A
  question for the author, next to the normalisation one.

### Resolution: the author's environment

Found under `/gpfs/projects/bsc72/aascunce` (the user pointed at it). Checked on
`alogin2`, config and tokenizer only, no weights loaded:

| | Finding |
|---|---|
| Env | `aascunce/f_conda_envs/esmc`: a **venv** (not conda) on `/apps/ACC/PYTHON/3.12.1/INTEL`, Python 3.12.1 |
| transformers | **4.57.6 from `Biohub/transformers` @ `ef32577`** (a fork; `esmc` is in its auto registry). This is why the MN5 snapshot loads and PyPI 5.14.1 does not |
| Others | torch `2.11.0+cu130` (needs a CUDA 13 driver on the node, unverified), esm 3.5.0 (TCoaRse asks `<3.5`), anarci, h5py, xgboost 3.4.0, sklearn 1.9.0, pandas 3.0.3, Bio 1.81, scipy, joblib, yaml: every import of the ESMC-group scripts resolves |
| Offline load of the MN5 snapshot | `AutoConfig` → `ESMCConfig`, `AutoTokenizer` → `ESMCTokenizer`, with `HF_HUB_OFFLINE=1`. **Model weights not yet loaded**: Review Focus 6 still applies |
| Modules it needs | `module purge; ml intel mkl python cuda` (as in the author's `old_scripts_but_useful/scripts/slurm/emb_generator.sh`). `python/3.12.1` refuses to load without `intel` and `mkl`; without it: `libpython3.12.so.1.0` / `libimf.so` not found |
| **The `python` module poisons the venv** | It sets `PYTHONHOME=/apps/ACC/PYTHON/3.12.1/INTEL` and `PYTHONPATH=…/site-packages`. With them set, the venv imports **system transformers 4.44.0 and numpy 1.26.0**; with both unset, its own fork and numpy 1.26.4. Must be unset *after* the module load |
| The env was moved | Created as `aascunce/conda_envs/esmc` (no longer exists). `bin/activate` and every console-script shebang (`pip`, `pdb_*`) point at the old path. `bin/python` works; **do not use `tcoarse_conda_env`/`source activate`**, and the `pdb_*` tools are broken (they matter only to the quality and consensus analyses, not to this plan's steps) |
| `hmmscan` (anarci needs it) | Not in the env; the author's job puts `$HOME/.local/hmmer-3.3.2/bin` on `PATH` (not readable by us). Use `/gpfs/projects/bsc72/conda_envs/hmm/bin` (HMMER 3.1b2, anarci's minimum) |
| Normalisation evidence | The author's own embeddings job runs `emb_generator.py … -norm`; `inference.nf:15` does not. Evidence for the open question, not an answer |

How the plugin carries this, with **no code change**: `bsc_calculations.mn5`
writes the job's exports *after* its `module load` lines (`mn5.py:918-934`),
so the block's environment variables `PYTHONPATH=` and `PYTHONHOME=` (empty, which
Python treats as unset) and the `PATH` export land after the modules. The
shim's `PYTHONPATH=tcoarse_config:$PYTHONPATH` then yields
`tcoarse_config:`, whose empty entry is the working directory: harmless.

`TCOARSE_MN5` is still absent: the author's `0_dev/TCoaRse-ESMC` is the
pre-`ae599e4` layout. Clone `ae599e4` on glogin4 (Task 2 Step 2).

## What this plan establishes, and what it does not

| Question | Settled by | After this plan |
|---|---|---|
| Do `emb_generator.py`, `predictor_tcoarse_seq.py`, `predictor_tcoarse_bi.py` accept the plugin's commands? | Job A | yes / no, with exit codes |
| Does the ESMC override decide which weights load? | Job A loader line names `ESMC_LINK`, not `ESMC_WEIGHTS` | yes / no |
| Does a missing weights folder fail fast on an offline node, rather than hang or download? | Job A negative control | yes / no |
| Do the blocks submit, run and download on MN5 (bsc_calculations path, `--qos`, `--gres`, account, modules, conda)? | Job B (all-in-one), Job C (standalone ESMC block) | yes / no |
| Are seq and bi predictions produced for every TCR, finite, in [0, 1]? | Jobs A, B | shape and range only |
| Do the blocks reproduce the harness's numbers? | Job B vs Job A | agreement, not correctness |
| Is the structure path environment-independent? | Job A `tcoarse_str` vs the committed laptop reference | agreement, not correctness |
| **Are any of the predictions correct?** | nothing here | **not established.** There is no reference output in either repository |
| The generic SLURM branch, the setup page | out of scope | unchanged: unverified |

## Global Constraints

- `/home/albertcs/GitHub/TCoaRse` (`ae599e4`) is **read-only**. On MN5, work on
  the copy; nothing in this plan edits TCoaRse files anywhere. The MN5 copy
  carries no `.git`, so the after-job check is
  `cd $TCOARSE_MN5 && sha256sum -c ../TCoaRse.manifest.sha256 --quiet`, which
  must print nothing.
- **No watcher.** Every job task ends at "submit, report the job id, stop". The
  next task starts only when the user says the job has ended. No `squeue` loop,
  no `Monitor`, no `ScheduleWakeup`. (Horus waiting on its own job inside a
  block is the system under test, not a watcher of ours.)
- **One `acc_debug` job at a time**, running or pending: a second submission is
  refused (`QOSMaxSubmitJobPerUserLimit`).
- **No open-ended `find`/`grep` on `/gpfs`.** Every path in this plan is named;
  if one is wrong, ask the user.
- **Only glogin4 has internet** (clone, env build). From the laptop, if DNS
  fails: `ssh -o HostKeyAlias=glogin4.bsc.es <user>@212.128.225.11`.
- **No compute on login nodes.** Login-node commands here are `ls`, `git`,
  `sacctmgr`, `module avail`, and a Python import that loads no model.
- Commands come from `tcoarse_steps`; the harness never hand-writes a TCoaRse
  command line.
- Every job sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and unsets
  `PYTHONHOME`; Job A also unsets `PYTHONPATH` before the harness sets its own.
- Push and PR comments need the user's go-ahead; commits on the branch do not.

## Review Focus

1. **The shim's path is relative.** `embeddings_command` prefixes
   `PYTHONPATH=tcoarse_config:$PYTHONPATH`, resolved against the job's working
   directory; the block uploads the folder with `remote.sendData`. If the
   folder lands anywhere but `<runDir>/tcoarse_config`, the shim is silently
   ignored and TCoaRse's own path wins — which on MN5 *also works*, so success
   would hide the failure. Pinned by Job B/C step "loader line names `ESMC_LINK`".
2. **Horus's interpreter leaking into the job.** The shim *prepends* to
   whatever `PYTHONPATH` the job inherits; a Horus 3.12 `site-packages` there
   breaks torch/numpy (`numpy._core._multiarray_umath`). Pinned by Task 6's
   check of the generated script and the job's `.err`.
3. **The hub fallback on an offline node.** `emb_generator.py:36` falls back to
   `biohub/ESMC-6B` when the folder is absent. Expected: a fast, non-zero exit.
   Pinned by the Job A negative control.
4. **Writes into the shared checkout** (`af3_staging`, pyDock's config,
   `__pycache__` aside). Pinned by the manifest check after each job.
5. **The MN5 "Partition" field is the QoS.** `bsc_calculations.mn5` writes the
   block's *Partition* as `#SBATCH --qos=` (`mn5.py:886`), writes `--gres` only
   when `"acc" in partition`, and ignores the block's *QoS* field. So the block
   must get `Partition = acc_debug`. Pinned by Task 6's script check.
6. **Weights that load at random.** A checkpoint whose tensor names do not
   match the model class loads with freshly initialised weights and a warning,
   and every later step succeeds. Pinned by a Job A/B criterion: the job's
   output must contain no `newly initialized` / `were not used when
   initializing` warning. Job A's diagnostics also load the model once with
   `output_loading_info=True` and fail the job if `missing_keys` is not empty.

---

### Task 0: Pre-flight on MN5

Read-only. Fills the table above. Run on a login node, short commands only.

**Files:**
- Modify: this plan, the "Confirmed" column

- [ ] **Step 1: Weights folder exists, is readable, is a full snapshot**

```bash
ls -la /gpfs/projects/bsc72/weights/ESMC-6B
test -r /gpfs/projects/bsc72/weights/ESMC-6B/config.json && echo readable
ls /gpfs/projects/bsc72/weights/ESMC-6B/*.py 2>/dev/null
```
Expected: `config.json`, tokenizer files, `*.safetensors` (+ index), `readable`.
If the model needs `trust_remote_code` and no `.py` is there, `local_files_only`
loading will fail offline: stop and tell the user.

- [ ] **Step 2: Account and debug QoS limits**

```bash
sacctmgr -n show assoc user=$USER format=account%12,qos%80
sacctmgr -n show qos acc_debug,gp_debug format=name%12,maxwall,maxtrespu%30,maxsubmitpu,maxjobspu
bsc_queues 2>/dev/null
```
Expected: `bsc72` with `acc_debug` and `gp_debug`; maxwall `02:00:00`.

- [ ] **Step 3: Which login node may submit to `acc_debug`**

From `alogin1`: `sbatch --test-only -A bsc72 -q acc_debug --gres=gpu:1 -c 20 -t 00:05:00 --wrap hostname`.
From `glogin1`: the same. `--test-only` queues nothing.
Expected: accepted on `alogin`; record what `glogin` says.

- [ ] **Step 4: TCoaRse checkout and environment**

```bash
ls /gpfs/projects/bsc72/acanella/Repos/
ls /gpfs/projects/bsc72/conda_envs/
```
If a TCoaRse clone exists: `git -C <it> log --oneline -1` and
`ls -la <it>/pydock/pydock.sif`. If an env looks like TCoaRse's:
`<env>/bin/python -c "import torch, transformers, anarci, h5py, xgboost; print(torch.__version__, torch.version.cuda, transformers.__version__)"`
and `ls <env>/bin/pdb_selchain`.
If either is missing, **ask the user** which of the Task 2 options to take.

- [ ] **Step 5: Singularity module on the ACC tree**

From `alogin1`: `module avail singularity 2>&1 | tail -5`.

- [ ] **Step 6: Horus and its remotes**

Ask the user which Horus runs Job B, then in it read the remote names and the
`bsc_calculations` version it imports (`python -c "import bsc_calculations, os; print(os.path.dirname(bsc_calculations.__file__))"` in Horus's interpreter).
The laptop's `horus` env has no `bsc_calculations`, and no `horus` binary is on
`PATH` here.

- [ ] **Step 7: Fill the table and tell the user what changed from "Expected"**

---

### Task 1: The harness runs the bimodal step and exercises the shim

**Files:**
- Modify: `devtools/run_tcoarse_examples.py`
- Create: `Tests/test_run_tcoarse_examples.py`

**Interfaces:**
- Consumes: `steps.write_esmc_config(root: str, weights: str) -> str`,
  `steps.embeddings_command(..., config_dir)`,
  `steps.predictor_bi_command(block, merged_csv, embeddings_h5, predictions, model)`,
  `tcoarse_utils.bi_model(block) -> str` (`tcoarse_utils.py:174`),
  `steps.final_output_command(..., bi_predictions=...)`.
- Produces: harness flags `--esmc-weights PATH`, `--device {cuda,cpu}`, step
  `bi`, group `esmc` =
  `copy, metadata, contacts, pydock, scorer, merge, embeddings, str, seq, bi, final`.
  Path key `bi_pred` = `results/example_bi_predictions.csv`.

Note on the request: the harness has **no** `bi` builder today (not just "in
no group"), passes `config_dir=None` to `embeddings_command` — so on MN5 it
would read TCoaRse's hardcoded path and look like success — and hardcodes the
device to `cuda`.

- [ ] **Step 1: Write the failing tests**

`Tests/test_run_tcoarse_examples.py`, running the harness as a subprocess with
the horus interpreter, `--layout test_af3 --dry-run --work <tempdir>`:

```python
def test_esmc_group_with_weights_uses_the_shim():
    out = harness("--steps", "esmc", "--esmc-weights", "/w/ESMC-6B")
    assert "PYTHONPATH=tcoarse_config:$PYTHONPATH" in out
    assert "emb_generator.py" in out and " -d cuda" in out
    assert "predictor_tcoarse_bi.py" in out and " -emb " in out
    assert "-tcoarse_bi " in out   # Final Output is given the bi predictions
    shim = open(os.path.join(work, "tcoarse_config", "config.py")).read()
    assert 'ESMC_DIR = "/w/ESMC-6B"' in shim

def test_esmc_group_without_weights_says_the_shim_is_not_exercised():
    out = harness("--steps", "esmc")
    assert "PYTHONPATH=tcoarse_config" not in out
    assert "shim not exercised" in out

def test_device_flag_reaches_the_command():
    out = harness("--steps", "embeddings", "--device", "cpu")
    assert " -d cpu" in out
```

- [ ] **Step 2: Run, expect failure**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_run_tcoarse_examples.py -v`
Expected: 3 FAIL (`No such step(s): bi` / unknown group `esmc` / unknown flag).

- [ ] **Step 3: Implement**

Add the two flags, the `bi` builder, the `bi_pred` path, the `esmc` group, and
pass `paths["bi_pred"] if "bi" in chosen else None` to Final Output. Build the
shim lazily inside the `embeddings` builder (as `pydock_config` is), only when
`--esmc-weights` is given; otherwise print
`ESMC weights: TCoaRse's own src/config.py (shim not exercised)` in the header.
Print the shim's `ESMC_DIR` in the header when it is used. Add `bi_pred` and
`seq_pred` to the row-count summary.

- [ ] **Step 4: Run the new tests and the existing 60**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/ -v`
Expected: 63 passed.

- [ ] **Step 5: Commit**

```bash
git add devtools/run_tcoarse_examples.py Tests/test_run_tcoarse_examples.py
git commit -m "devtools: run the bimodal step and the ESMC weights shim in the harness"
```

---

### Task 2: A laptop reference for the structure path, and the MN5 staging

**Files:**
- Create: `devtools/mn5/reference/test_af3_str_predictions.csv`
- Create: `devtools/mn5/README.md` (what is staged where, and how)

- [ ] **Step 1: Produce the laptop reference**

Run: `~/micromamba/envs/tcoarse/bin/python devtools/run_tcoarse_examples.py --layout test_af3 --steps structure --work /tmp/claude-1000/s/148657462242/scratchpad/ref_af3`
Expected: all ok, 11 prediction rows. Copy `results/example_str_predictions.csv`
to the reference path. It is a regression reference across machines, **not**
a correct answer.

- [ ] **Step 2: Stage TCoaRse on MN5** (only if Task 0 found none at `ae599e4`)

The option the user picked in Task 0: either on glogin4
`git clone https://github.com/Alexasparis/TCoaRse $TCOARSE_MN5 && git -C $TCOARSE_MN5 checkout ae599e4 && git -C $TCOARSE_MN5 lfs pull`,
or `rsync -a --exclude .git` of the laptop clone (then record that it is not a
git checkout, and replace the `git status` checks with a checksum listing taken
before Job A).
Expected: `ls -la $TCOARSE_MN5/pydock/pydock.sif` shows ~347 MB.

- [ ] **Step 3: The environment: the author's, used read-only**

Do **not** build one from `devtools/tcoarse-env.yml`: it cannot load the MN5
weights (see the pre-flight findings). `ENV_PY` =
`/gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/bin/python`, never written to.
Record in the report that the plugin's env file lacks the Biohub
`transformers` fork and `esm`, as a defect to fix after this plan.

- [ ] **Step 4: Stage the plugin checkout and the weights symlink**

```bash
rsync -a --exclude node_modules --exclude Immunoinformatics/deps \
  ~/GitHub/Immunoinformatics-plugin/ <mn5>:$RUN_ROOT/plugin/
ssh <mn5> "ln -sfn $ESMC_WEIGHTS $RUN_ROOT/esmc_link && ls -la $RUN_ROOT/esmc_link/config.json"
```
The harness also imports `HorusAPI`; rsync `~/GitHub/horus/HorusAPI` to
`$RUN_ROOT/horus/HorusAPI` and set `HORUS_PATH=$RUN_ROOT/horus` in Job A.

- [ ] **Step 5: Prove the shim wins the import, on the login node (no model load)**

```bash
cd $RUN_ROOT/probe && $ENV_PY - <<EOF
import sys
sys.path.insert(0, "$RUN_ROOT/horus")   # tcoarse_steps imports HorusAPI
sys.path.insert(0, "$RUN_ROOT/plugin/Immunoinformatics/Include")
import tcoarse_steps; tcoarse_steps.write_esmc_config("$TCOARSE_MN5", "$ESMC_LINK")
EOF
PYTHONPATH=tcoarse_config $ENV_PY -c "import sys; sys.path.append('$TCOARSE_MN5/src'); import config; print(config.__file__, config.ESMC_DIR)"
```
Expected: `.../probe/tcoarse_config/config.py $RUN_ROOT/esmc_link`. This
mirrors `emb_generator.py:15-16` exactly (append, then `from config import`).

- [ ] **Step 6: Commit**

```bash
git add devtools/mn5/reference/test_af3_str_predictions.csv devtools/mn5/README.md
git commit -m "devtools: laptop reference and MN5 staging notes for the ESMC run"
```

---

### Task 3: Job A — the ESMC path through the harness, on `acc_debug`

**Files:**
- Create: `devtools/mn5/tcoarse_esmc_harness.sbatch`

**Interfaces:**
- Consumes: Task 1 flags; Task 0 values.
- Produces: `$RUN_ROOT/jobA/run/` (harness work dir), `$RUN_ROOT/jobA/negative/`,
  logs `$RUN_ROOT/jobA/jobA_%j.{out,err}`.

- [ ] **Step 1: Write the script**

Directives, exactly: `--job-name=tcoarse_esmcA`, `--account=$ACCOUNT`,
`--qos=$GPU_QOS`, `--gres=gpu:1`, `--ntasks=1`, `--cpus-per-task=$CPUS_PER_GPU`,
`--time=01:00:00`, separate `--output`/`--error` with `%j`. `set -euo pipefail`
and an `ERR` trap that prints the failing line. Body, in order:

1. `module purge; ml intel mkl python cuda singularity/4.1.5`, **then**
   `unset PYTHONPATH PYTHONHOME`;
   `export PATH=/gpfs/projects/bsc72/conda_envs/hmm/bin:$PATH HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HORUS_PATH=$RUN_ROOT/horus`.
   Print `$ENV_PY -c "import transformers; print(transformers.__file__)"`: it
   must be under `f_conda_envs/esmc`, else stop.
   Also a load check: `AutoModelForMaskedLM.from_pretrained($ESMC_LINK, …, output_loading_info=True)`
   and exit 1 if `missing_keys` or `unexpected_keys` is non-empty (Review Focus 6).
2. Diagnostics: `hostname`, `nvidia-smi`, `$ENV_PY -c` printing
   `torch.__version__, torch.version.cuda, torch.cuda.is_available()`,
   `sha256sum pydock/pydock.sif` (must be `aba0b2793f…`), plugin `git log --oneline -1`.
3. Main run: `$HARNESS_PY $RUN_ROOT/plugin/devtools/run_tcoarse_examples.py --layout test_af3 --steps esmc --esmc-weights $ESMC_LINK --device cuda --cpus $SLURM_CPUS_PER_TASK --tcoarse $TCOARSE_MN5 --python $ENV_PY --work $RUN_ROOT/jobA/run`. Note the two interpreters: `$HARNESS_PY` builds the commands, `$ENV_PY` runs TCoaRse.
4. Negative control, which must not abort the script:
   `timeout 600 $HARNESS_PY <same harness args> --layout test_af3_server --steps copy,metadata,embeddings --esmc-weights $RUN_ROOT/does_not_exist --work $RUN_ROOT/jobA/negative || echo "NEGATIVE CONTROL exit $?"`.
5. `cd $TCOARSE_MN5 && sha256sum -c ../TCoaRse.manifest.sha256 --quiet; echo "CHECKOUT CLEAN CHECK DONE"`.

- [ ] **Step 2: Check it without queueing**

From `$GPU_SUBMIT_HOST`: `sbatch --test-only devtools/mn5/tcoarse_esmc_harness.sbatch`
Expected: "Job ... to start at ...", no error.

- [ ] **Step 3: Commit**

```bash
git add devtools/mn5/tcoarse_esmc_harness.sbatch
git commit -m "devtools: acc_debug job for the ESMC harness run"
```

- [ ] **Step 4: Submit, report the job id, stop**

`sbatch $RUN_ROOT/plugin/devtools/mn5/tcoarse_esmc_harness.sbatch` from
`$GPU_SUBMIT_HOST`, after re-syncing the plugin checkout. Tell the user the job
id and the log paths. **End the session's work here** until the user says it
has ended.

---

### Task 4: Read Job A

Starts when the user says Job A has ended.

- [ ] **Step 1: How it ended**

`sacct -j <id> --format=JobID,State,ExitCode,Elapsed,Timelimit,MaxRSS,NodeList`
Expected: `COMPLETED 0:0`. If not, diagnose per the slurm-bsc skill (first
failure in `.err`, not the last line) before changing anything.

- [ ] **Step 2: Pass criteria, each reported yes/no with the evidence line**

| Criterion | Evidence |
|---|---|
| GPU was used | `.out`: `Using device: cuda` and `GPU: ...` |
| **The shim decided the weights** | `.out`: `Loading $RUN_ROOT/esmc_link (dtype=...)`. `Loading /gpfs/projects/bsc72/weights/ESMC-6B` = shim ignored; `Loading biohub/ESMC-6B` = fallback taken |
| Every step ran | harness summary: all of the `esmc` group `ok` |
| No rows lost | metadata 55, merged 55, `seq_pred` 11, `bi_pred` 11 |
| Scores sane | `tcoarse_seq`, `tcoarse_bi` in `final_results/` finite and in [0, 1], one per TCR |
| Structure path environment-independent | `tcoarse_str` equals `devtools/mn5/reference/test_af3_str_predictions.csv` to 1e-6 per TCR; report the largest difference |
| Offline fallback fails fast | `NEGATIVE CONTROL exit N`, N ≠ 0 and ≠ 124 (124 = timed out, i.e. hung), with an offline/`local_files_only` error in its output |
| Checkout untouched | nothing between the `sha256sum -c` call and `CHECKOUT CLEAN CHECK DONE` |

- [ ] **Step 3: Record** timings per step, peak GPU memory if the log shows it,
and ESMC load time, in the results section of the Task 8 report.

---

### Task 5: Job B — the all-in-one block, submitted by Horus

Starts only after Job A passes the shim criterion (otherwise Job B cannot tell
the user anything Job A did not).

**Files:** none in the repository; the flow lives in the Horus instance from Task 0.

- [ ] **Step 1: Build and install the plugin**

Run `./build_plugin.sh` on the branch head; install the produced plugin into
`$HORUS`. Record the plugin build's commit.

- [ ] **Step 2: Plugin settings**

`tcoarse_dir = $TCOARSE_MN5`, `tcoarse_python = $ENV_PY`,
`tcoarse_conda_env` **empty** (the venv's `activate` points at a path that no
longer exists), `tcoarse_modules = intel,mkl,python,cuda,singularity/4.1.5`,
`tcoarse_esmc_weights = $ESMC_LINK`. On the block, environment variables
`PYTHONPATH` = empty, `PYTHONHOME` = empty, and module purge on.

Also add `PATH` = `/gpfs/projects/bsc72/conda_envs/hmm/bin:$PATH` for
`hmmscan`. The launcher already exports `PATH=<env bin>:$PATH`; the block's
entries come after it in `jobExports`, so the script gets two `export PATH=`
lines. Task 6 Step 1 confirms both are there, unquoted, after the module lines.

- [ ] **Step 3: The flow**

One TCoaRse block on the `alogin` remote. Input: `$TCOARSE_MN5/examples/inference/test_af3`
(read in place on MN5; the block never uploads it). Chain map `D:E:C:A:B`.
Models `str,seq,bi`. All three analyses off (they ran locally). Device `cuda`.
Variables: **Partition = `acc_debug`** (see Review Focus 5), GPUs 1,
CPUs = `$CPUS_PER_GPU`, walltime `01:00:00`, account `$ACCOUNT`, delete
intermediates **off**.

- [ ] **Step 4: Run it, report the job id, stop**

The block log prints `Simulation running with job ID <id>`. Report it and the
remote run dir (`Created simulation folder in the remote at ...`). Stop.

---

### Task 6: Read Job B

- [ ] **Step 1: The generated script** (`calculation_script.sh` in the flow
folder, and the copy in the remote run dir)

Expected lines: `#SBATCH --qos=acc_debug`, `#SBATCH --gres gpu:1`,
`#SBATCH --account=bsc72`, `#SBATCH --time=01:00:00`, `module purge` if the
block asked for it, `module load $SINGULARITY_MODULE`, `source activate <env>`
(and that `source activate` resolves without an `anaconda` module — check the
`.err`), and the export `PATH=<env>/bin:$PATH`. Nothing that puts Horus's
`site-packages` on `PYTHONPATH`.

- [ ] **Step 2: The remote run dir**

`ls <runDir> <runDir>/tcoarse_config`. Expected: `tcoarse_config/config.py`
**directly under the run dir** (Review Focus 1), the pyDock config, the status
TSV.

- [ ] **Step 3: Pass criteria**

| Criterion | Evidence |
|---|---|
| Job ended clean | `sacct` `COMPLETED 0:0` |
| The shim decided the weights, through the block | job `.out`: `Loading $RUN_ROOT/esmc_link` |
| Every built step ran | `<prefix>_pipeline_status.tsv`, all rows ok |
| Horus downloaded the deliverables | `final_results/tcoarse_predictions.csv` in the **local** flow folder; the block shows the predictions table |
| Block = harness | per TCR, `tcoarse_str` equal to Job A to 1e-6; `tcoarse_seq`, `tcoarse_bi` within 1e-3 (bf16 on GPU need not be bit-identical; report the largest difference either way) |
| Checkout untouched | `sha256sum -c ../TCoaRse.manifest.sha256 --quiet` silent |

---

### Task 7: Job C (optional) — the standalone ESMC block

Worth running only if Job B passed. It covers the one upload path Job B does
not: `Embeddings.py` uploads `[metadata_csv, tcoarse_config]` itself and
downloads one `.h5`.

- [ ] **Step 1: Flow:** ESMC Embeddings (input: Job A's
`results/example_metadata.csv`, copied into the flow) on the `alogin` remote,
Partition `acc_debug`, GPUs 1 → Sequence Predictor on the `glogin` remote,
Partition `$CPU_QOS`. Two submissions, one after the other; the second is CPU,
so it does not collide with the `acc_debug` limit.

- [ ] **Step 2: Run, report each job id as it appears, stop.**

- [ ] **Step 3: Read:** the Embeddings job's `.out` names `ESMC_LINK`; the `.h5`
arrived in the local flow folder; the seq predictions equal Job A's to 1e-3;
the CPU job's script has `--qos=$CPU_QOS` and no `--gres`.

---

### Task 8: Report

**Files:**
- Create: `docs/superpowers/reports/2026-12-XX-tcoarse-mn5-verification.md`
  (dated the day it is written)
- Modify: `docs/superpowers/reports/2026-12-23-tcoarse-plugin-update.md`, the
  "What is still unchecked" list: strike or amend item 1 and the MN5 half of
  item 3, linking the new report.

- [ ] **Step 1: Write it** in the house style of the 2026-12-23 report: method
next to each result, the "establishes / does not establish" table above with
the outcomes filled in, every criterion with its evidence line, job ids and
dates, and an explicit line that no score was checked against a reference.

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/reports/
git commit -m "docs: what the MN5 debug-queue run established"
```

- [ ] **Step 3: Ask the user** whether to push the branch and post a summary
comment on PR #15.
