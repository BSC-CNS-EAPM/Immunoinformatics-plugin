# TCoaRse example-set verification plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the commands the plugin builds against TCoaRse's own example sets,
on this laptop, so that the one thing 59 unit tests cannot check — whether
TCoaRse's scripts accept these command lines — is checked.

**Architecture:** A committed script that imports the plugin's real command
builders from `tcoarse_steps`, points a stand-in block at the local checkout and
the local environment, and runs each command in order in a throwaway folder. No
block runtime, no Horus, no cluster. It is a verification harness, not a test:
it is run by hand and reports, rather than asserting.

**Tech Stack:** Python 3.10 (`~/micromamba/envs/tcoarse`), Singularity 1.x for
pyDock, TCoaRse at `~/GitHub/TCoaRse` `ae599e4`.

**Spec:** `docs/superpowers/specs/2026-12-23-tcoarse-update.md` — this plan
verifies what that spec specified.

## Why this plan exists

An ad-hoc version of this harness was already run once, against `test_pdbs`,
and it found things the unit tests had no way to find:

- Steps 1–7 of the structure path run clean: 55 models copied, metadata,
  55 contact maps, pyDock 55/55 in Singularity (88 s), 55 energy rows, 55 merged
  rows, and predictions from the shipped `tcoarse_str.json`.
- **Replica Consensus fails with exit 127.** `pw_sim.py` shells out to
  `pdb-tools` (`pdb_selchain`, `pdb_chain`, `pdb_reres`, `pdb_delhetatm`). It is
  in TCoaRse's `requirements.txt`, so this is not an upstream bug — but it is
  **absent from the plugin's own `devtools/tcoarse-env.yml` and from the
  requirements table in `docs/TCoaRse.md`**, and `process_folder.py` needs it
  too. Two of the optional analyses die instantly without it.

That is one real documentation defect and one proven-good path, from a single
partial run. The rest is worth doing properly.

## Global Constraints

- TCoaRse at `~/GitHub/TCoaRse`, commit `ae599e4`, is **read-only**. No task
  edits anything in it.
- The environment is `~/micromamba/envs/tcoarse/bin/python` (Python 3.10.20).
  It already has Bio, numpy, pandas, scipy, sklearn, h5py, joblib, torch,
  transformers, DockQ, tcrdist, anarci, Levenshtein and xgboost.
- **Commands come from `tcoarse_steps`, never hand-written in the harness.** A
  harness that builds its own command lines verifies nothing.
- Runs go in a throwaway folder under the scratchpad, never in the repository.
- Every step's real exit code and output tail is reported. A step that is
  skipped is reported as skipped, never as passed.
- The harness is committed to `devtools/`, because its value is being re-runnable
  on the cluster where the missing pieces exist.

## What this machine can and cannot run

| Step | Runnable here | Why |
|---|---|---|
| Copy Models | yes | plain Python |
| Structure Metadata | yes | anarci present |
| Contact Maps | yes | plain Python |
| pyDock Energies | yes | Singularity present, `pydock.sif` 332 MB present |
| Energetic Scorer | yes | `pretrained_models/potentials/pot_7` present |
| Merge Energies | yes | plain Python |
| Structure Predictor | yes | `tcoarse_str.json` present |
| Quality Metrics | **after installing pdb-tools** | `process_folder.py` shells out to it |
| Quality Tier | yes | `rf_quality.pkl` present |
| Replica Consensus | **after installing pdb-tools** | `pw_sim.py` shells out to it |
| AF3 Similarities | yes | `data/pdbs` (269 structures) and the training CSV present |
| ESMC Embeddings | **no** | ESMC-6B weights are not on this machine and the model is ~6 B parameters |
| Sequence Predictor | **no** | needs the embeddings |
| Bimodal Predictor | **no** | needs the embeddings |
| Final Output | yes | plain Python |

So **eleven of fourteen steps** are reachable here, and the three that are not
are all downstream of one missing weights folder. The `seq` and `bi` paths can
only be verified on MareNostrum, or wherever those weights live.

## Review Focus

Input classes the spec implies that no task below exercises, most likely to bite
first:

- A folder holding **more than one layout at once** — `cp_models.py` counts each
  kind separately, and nothing says what it does with a mixture.
- A TCR whose identifier **contains underscores** (`TCR_12_A_3.pdb`), which is
  the upstream collision; the shipped examples are all `tcr_NN_M` and never
  trigger it.
- A **single-model TCR**, where Replica Consensus has no pair to compare.
- An input folder the job can read but **not write next to**, which is the normal
  case on a shared cluster filesystem.
- **Zero models found** — an empty or mis-pointed folder, where every later step
  receives an empty CSV rather than an error.

Tasks 4 and 5 add the first three. The last two are cluster-only and are
recorded in [What this does not cover](#what-this-does-not-cover).

---

### Task 1: Make the harness a committed script

**Files:**
- Create: `devtools/run_tcoarse_examples.py`
- Modify: `README.md` (a line under *Tests* pointing at it)

**Interfaces:**
- Consumes: every `*_command` builder and the `AF3_STAGING_DIR`,
  `PYDOCK_CONFIG_NAME`, `FINAL_OUTPUT_DIR` constants from `tcoarse_steps`;
  `pydock_sif`, `str_model`, `potential_dir` from `tcoarse_utils`.
- Produces: `main(layout, work_dir, steps_to_run) -> int`, exit 0 only when
  every step it attempted succeeded.

- [ ] **Step 1: Write the script**

A `Block` stand-in exposing `config`, `variables`, `inputs`, `outputs`,
`extraData` and `setOutput`, carrying `tcoarse_dir` and `tcoarse_python` from
command-line arguments defaulting to `~/GitHub/TCoaRse` and the `tcoarse` env.
`os.chdir(work_dir)` before building any command, because
`write_pydock_config` writes `config.yaml` relative to the process's working
directory — the ad-hoc run got this wrong and pyDock failed on a config written
into the wrong folder.

Each step is a `(label, command)` pair built by the real builder, run with
`subprocess.run(shell=True)`, reporting exit code, elapsed time and the last
lines of stdout and stderr.

- [ ] **Step 2: Check the signatures match the builders**

Run: `~/micromamba/envs/horus/bin/python -c "import ast, sys; ast.parse(open('devtools/run_tcoarse_examples.py').read())"`
then `--dry-run`, which prints every command and runs none.
Expected: every command printed, no `TypeError`. The ad-hoc harness got
`write_pydock_config` and `quality_metrics_command` wrong; a dry run catches that
in a second instead of after a 90-second pyDock step.

- [ ] **Step 3: Commit**

```bash
git add devtools/run_tcoarse_examples.py README.md
git commit -m "test: run the built commands against TCoaRse's example sets"
```

---

### Task 2: Fix the environment the docs promise

**Files:**
- Modify: `devtools/tcoarse-env.yml`
- Modify: `docs/TCoaRse.md` (the requirements table in §1)

- [ ] **Step 1: Reproduce the failure**

Run the harness with `--steps consensus` and no `pdb-tools` installed.
Expected: FAIL, exit 127, `pdb_selchain ... returned non-zero exit status 127`.

- [ ] **Step 2: Add `pdb-tools` to the environment file and the requirements table**

It belongs in both: the yml is what someone builds the environment from, and the
table is what they check when a step fails. Note in the table *which* steps need
it — *Quality Metrics* and *Replica Consensus* — since a run using neither is
unaffected.

- [ ] **Step 3: Install it and rerun the same step**

Run: `~/micromamba/envs/tcoarse/bin/pip install pdb-tools` then the harness with
`--steps consensus`.
Expected: PASS, and a `*_pairwise_dockq.csv` with one row per pair of models of
the same TCR.

- [ ] **Step 4: Commit**

```bash
git add devtools/tcoarse-env.yml docs/TCoaRse.md
git commit -m "fix: pdb-tools is needed by two of the analyses"
```

---

### Task 3: Verify the structure path on all three layouts

**Files:**
- Modify: `devtools/run_tcoarse_examples.py` (only if a layout needs handling)

The PDB layout already ran clean; this proves the other two reach the same
place, which is the whole claim behind R1.

- [ ] **Step 1: Run `test_af3`** — the local AlphaFold3 layout, 445 files

Run: `python devtools/run_tcoarse_examples.py --layout test_af3 --work <tmp> --steps structure`
Expected: Copy Models reports `local AF3: N, AF Server: 0, PDB: 0`, and every
step through Structure Predictor exits 0.

- [ ] **Step 2: Run `test_af3_server`** — the AlphaFold Server layout, 94 files

Expected: Copy Models reports `AF Server: N`, and the same steps exit 0.

- [ ] **Step 3: Compare the three runs' row counts**

Record models found, energy rows, merged rows and prediction rows per layout.
A layout that silently yields fewer rows than it has models is the failure this
step is looking for — it is what the upstream `cp_models.py` collision does, and
it is invisible in an exit code.

- [ ] **Step 4: Record the numbers in the report, and commit any harness fix**

---

### Task 4: Verify the analyses, and the inputs they refuse

**Files:**
- Modify: `devtools/run_tcoarse_examples.py` if a step needs an argument it does
  not yet pass

- [ ] **Step 1: Quality Metrics and Quality Tier on `test_af3`**

Expected: both exit 0, and the tier CSV is written to `<name>_quality.csv`,
**not** over the metrics CSV — the overwrite the old pipeline had.

- [ ] **Step 2: Quality Metrics on `test_pdbs`**

Expected: it fails, or produces no confidence columns. A PDB folder has no
AlphaFold confidence files, which is exactly what the block refuses up front.
This step proves the block's refusal is right rather than over-cautious.

- [ ] **Step 3: AF3 Similarities on `test_af3`**

Expected: exits 0, writes both `sim_seq.csv` and `sim_str.csv`; the structural
one compares against the 269 structures in `data/pdbs` and will be the slowest
step in this plan.

- [ ] **Step 4: Replica Consensus on a single-model TCR**

Build a folder holding one model of one TCR and run only that step.
Expected: it exits 0 and writes an empty or header-only CSV, rather than
crashing — a TCR with one model has no pair, and a hosted server will meet this.

- [ ] **Step 5: Record what each produced, and commit**

---

### Task 5: Confirm the upstream collision, on a copy

**Files:** none — this task only runs things.

- [ ] **Step 1: Build a folder with underscore-bearing identifiers**

Copy two of the example PDBs to `tcr_12_A_3.pdb` and `tcr_12_B_3.pdb` in a
throwaway folder. **Copies, never the originals.**

- [ ] **Step 2: Run Copy Models on it**

Expected: it reports 2 models found and writes **1** file, because
`re.search(r"(tcr_\d+).*_(\d+)$", stem)` maps both to `tcr_12_3` and `add_task`
keys by destination. This is upstream issue 2, confirmed rather than asserted.

- [ ] **Step 3: Run the same with uppercase `TCR_12_A_3.pdb`**

Expected: 2 models, 2 files — the pattern is case-sensitive, which is why the
bug depends on filename casing.

- [ ] **Step 4: Post the confirmation to the pull request comment thread**

Only with the user's go-ahead: it is an outward-facing comment about someone
else's repository.

---

### Task 6: Write up what ran

**Files:**
- Modify: `docs/superpowers/reports/2026-12-23-tcoarse-plugin-update.md`
- Rebuild: the HTML alongside it

- [ ] **Step 1: Replace "What the tests actually prove" with what was run**

The report currently says the commands were verified by reading. Replace that
with the table of steps, layouts and row counts, and state plainly which three
steps are still unverified and why.

- [ ] **Step 2: Rebuild the HTML**

Run: `python ~/PhD/Presentations/top7-2026-10-26/build_report_html.py <report>.md`
Expected: it reports the section links resolving and exits 0.

- [ ] **Step 3: Commit**

## What this does not cover

Stated here so the report does not overclaim:

- **The `seq` and `bi` paths.** Both need ESMC-6B. Verifying them means a run on
  MareNostrum, and it is the one part of R5 that this plan leaves untested.
- **The generic SLURM branch.** Reaching it needs a non-BSC cluster; running a
  command locally says nothing about how it would be submitted.
- **The setup page.** No part of this plan opens a browser. The page remains the
  largest untested surface in the branch.
- **Whether the predictions are correct.** This plan proves the scripts accept
  the commands and produce the expected shape of output. It does not check a
  single score against a known-good run, because there is no reference output in
  the repository to check against.
