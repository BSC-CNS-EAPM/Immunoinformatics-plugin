# What is staged on MareNostrum 5, and how

For the verification plan
`docs/superpowers/plans/2026-12-24-tcoarse-mn5-debug-verification.md`.
Everything here is state of the cluster, recorded on **2026-12-24**, not code.

## Paths

| Key | Path |
|---|---|
| `TCOARSE_MN5` | `/gpfs/projects/bsc72/acanella/Repos/TCoaRse` |
| `ENV_PY` | `/gpfs/projects/bsc72/aascunce/f_conda_envs/esmc/bin/python` (the author's; **read-only, never written to**) |
| `ESMC_WEIGHTS` | `/gpfs/projects/bsc72/weights/ESMC-6B` |
| `HMMER_BIN` | `/gpfs/projects/bsc72/conda_envs/hmm/bin` (`hmmscan` for anarci) |

## TCoaRse: a copy, not a checkout

`github.com/Alexasparis/TCoaRse` is private and `glogin4` has no credentials
for it, nor `git-lfs` for the 347 MB `pydock/pydock.sif`. So the cluster copy
was made with `rsync` from the laptop checkout of `ae599e4`:

```bash
rsync -a --exclude='.git/' --exclude='examples/training/' --exclude='training/' \
      --exclude='benchmarks/' --exclude='__pycache__/' \
      ~/GitHub/TCoaRse/ mn:/gpfs/projects/bsc72/acanella/Repos/TCoaRse/
```

1,142 files, 2.59 GB, verified: the remote file count matches the laptop's over
the same exclusions, and `pydock/pydock.sif` has the laptop's
`sha256 aba0b2793f…`, so it is the real image and not an LFS pointer.

**Three consequences for anyone reading a result from it.**

1. **It carries no `.git`**, so the plan's "the checkout is untouched" check
   cannot be `git status --porcelain`. The manifest
   `/gpfs/projects/bsc72/acanella/Repos/TCoaRse.manifest.sha256` (1,142 lines,
   written the same day) stands in for it:
   ```bash
   cd /gpfs/projects/bsc72/acanella/Repos/TCoaRse && sha256sum -c ../TCoaRse.manifest.sha256 --quiet
   ```
   Silence means nothing a job ran has modified a TCoaRse file.
2. **`examples/training/`, `training/` and `benchmarks/` are absent** (4.3 GB
   of training artefacts, which no inference step reads). `data/` was copied
   whole, since `contact_maps.py` and `energetic_scorer.py` read
   `data/chain_info.txt` and the similarity step reads `data/pdbs`.
3. **59 `model_cleaned.cif` files were deleted in the laptop checkout** before
   this copy was taken, under `examples/inference/test_af3`, so they are absent
   on the cluster too. They are not an input to anything: `cp_models.py` globs
   `*_model.cif` (`cp_models.py:87`, and the regex at `:63` anchors on
   `sample-(\d+)_model\.cif$`), which `model_cleaned.cif` does not match. This
   is why the laptop run still detected all 55 models. Left as they are because
   TCoaRse is read-only here; worth asking why they went.

## The reference prediction

`reference/test_af3_str_predictions.csv` — 11 rows, the `test_af3` layout's
structure path run on the laptop on 2026-12-24:

```bash
~/micromamba/envs/horus/bin/python devtools/run_tcoarse_examples.py \
  --layout test_af3 --steps structure \
  --python ~/micromamba/envs/tcoarse/bin/python --work <throwaway>
```

Note which interpreter is which: the harness itself runs on the **horus** env,
because it imports `HorusAPI` (and the `tcoarse` env has no `pydantic`); the
TCoaRse interpreter is what `--python` names.

It is a **regression reference across machines**, so that a difference between
the laptop and MareNostrum shows up. It is **not** a correct answer: nothing in
either repository says what these scores should be.

## The harness interpreter on the cluster

`$RUN_ROOT = /gpfs/scratch/bsc72/acanella/tcoarse_verify` holds:

| Path | What |
|---|---|
| `plugin/` | this repository, minus `node_modules`, `Immunoinformatics/deps`, `.git` |
| `horus/HorusAPI`, `horus/Server` | staged from `~/GitHub/horus`; `HORUS_PATH=$RUN_ROOT/horus` |
| `harness_venv/` | Python 3.9.21 venv with **pydantic and pathvalidate only** |
| `esmc_link` | symlink → `/gpfs/projects/bsc72/weights/ESMC-6B` |
| `probe/` | the import check below |

Two interpreters, and mixing them up wastes a queue slot:

- `harness_venv/bin/python` runs **the harness**, which only builds commands.
- `ENV_PY` runs **TCoaRse**, and is what `--python` names.

MN5 has no Horus module, and importing the plugin's configuration constructs a
`PluginConfig`, which imports `Server.RemotesManager` for one constant
(`LOCAL_REMOTE_NAME`) and so drags in flask, flask-socketio and pywebview. The
harness now stands in for that one module when it is genuinely unavailable, and
says so in its header; `TCOARSE_HARNESS_NO_SERVER=1` forces the same path so
the laptop test suite covers it.

## The weights override, verified on MN5 (2026-12-24)

In `$RUN_ROOT/probe`, with `module purge; ml intel mkl python cuda` and
`PYTHONPATH`/`PYTHONHOME` unset, mirroring `emb_generator.py:15-16` (append
`<root>/src`, then `from config import …`):

| | `config.__file__` | `ESMC_DIR` |
|---|---|---|
| `PYTHONPATH=tcoarse_config` | `…/probe/tcoarse_config/config.py` | `…/tcoarse_verify/esmc_link` |
| without it | TCoaRse's own `src/config.py` | `/gpfs/projects/bsc72/weights/ESMC-6B` |

`CHAIN_INFO_PATH` still resolved to the real `data/chain_info.txt`, so the shim
re-exports the rest of the configuration rather than replacing it.

**This is why the symlink exists.** The two paths differ, so
`emb_generator.py`'s `Loading <source>` line says which config won — a run
pointed straight at the hardcoded folder could not tell the two apart.

No model weights were loaded by this check; whether the 24 GB checkpoint loads
without randomly initialising tensors is still open (Review Focus 6).

## Job A: the ESMC path, run (2026-12-24)

Job `50506393`, plugin `4481906`, `acc_debug`, one H100 + 20 CPUs,
**COMPLETED 0:0 in 3 min 54 s**. Two earlier attempts and what they cost:

| Job | Outcome |
|---|---|
| `50505331` | died in the ESMC forward pass: cuDNN could not plan the boolean-mask attention call |
| `50505784` | died in 57 s on this repository's own guard: `sitecustomize` printed to stdout and made a one-line `$(…)` answer two |
| `50506393` | all eleven steps ok |

**The attention diagnosis, confirmed by `probe_sdpa.py` on the node**, with
ESMC's own call (bool mask, bfloat16, H100, torch 2.11.0+cu130):

| backend | result |
|---|---|
| default, cuDNN disabled | OK |
| `CUDNN_ATTENTION` | FAIL — "No valid execution plans built" |
| `EFFICIENT_ATTENTION` | OK |
| `FLASH_ATTENTION` | FAIL — "No available kernel" |
| `MATH` | OK |

So the workaround is not covering up a deeper problem: two of torch's backends
compute this call, and only cuDNN cannot plan it.

### What the run establishes

| Criterion | Evidence |
|---|---|
| The override decides the weights | `emb_generator.py` logged `Loading …/tcoarse_verify/esmc_link`, not the hardcoded `/gpfs/projects/bsc72/weights/ESMC-6B` |
| The checkpoint loads whole | 6.35 B parameters; 0 missing, 0 unexpected, 0 mismatched keys, 0 errors |
| The three unexecuted steps run | ESMC Embeddings 23.2 s, Sequence Predictor 3.7 s, Bimodal Predictor 3.8 s — all exit 0 |
| No rows lost | metadata 55, energies 55, merged 55; str, seq and bi predictions 11 each, one per TCR |
| Scores are well formed | seq and bi finite, inside [0, 1], 11 distinct values each |
| The structure path is environment-independent | `tcoarse_str` **bit-identical** to the laptop reference: largest difference 0.000e+00 across all 11 TCRs |
| An offline node fails fast | negative control exit 1 in 6 s, `Loading biohub/ESMC-6B` → "offline mode", "We couldn't connect". Not 124, so it failed rather than hung |
| Nothing wrote into TCoaRse | `CHECKOUT CLEAN CHECK DONE` with no manifest difference |

Timings, for sizing a real run: ESMC load 39 s cold from GPFS; 220 sequences
(110 through ANARCI) embedded in 16 s on one H100; pyDock 55/55 in 13.2 s on 20
CPUs, against 84.6 s on 4 laptop CPUs.

### What it does not establish, and one thing to ask Alex

**No score was checked against a reference**, because neither repository has
one. "Well formed" is not "correct".

Worth a look, and evidence for the open normalisation question: with
un-normalized embeddings — `inference.nf`'s behaviour, which the blocks match —
`tcoarse_seq` comes out **saturated for every TCR**, 0.999308 to 0.999998,
while `tcoarse_bi` spreads sensibly over 0.196 to 0.710. Alex's own
`emb_generator.sh` passes `-norm`. A classifier trained on normalized
embeddings and scored on un-normalized ones is one explanation of a flat 0.9999,
and it would be invisible in any shape or count check. Settling it needs the
author, or a run of the same input both ways.

## The normalization question, measured (2026-12-24)

Job `50507754`, plugin `1f8d627`, **COMPLETED 0:0 in 5 min 17 s**: the `esmc`
group twice on one node, one model, same kernels, only `-norm` differing.

**The control held.** `tcoarse_str` never touches the embeddings and came out
identical in both runs, every TCR, difference `0.000000`. So nothing but
normalization varied, and the comparison stands.

**The embeddings really do differ**, read straight from the two HDF5 files
(key `tcr_17_Epitope`, 110 keys each):

| run | L2 | mean | abs max |
|---|---|---|---|
| un-normalized | 56.8793 | +0.01623 | 20.3750 |
| normalized | 0.8470 | +0.00024 | 0.3047 |

**What it does to the scores**, across the eleven TCRs:

| score | un-normalized | normalized | largest change | ranking |
|---|---|---|---|---|
| `tcoarse_str` | 0.001271–0.305622 | identical | 0.000000 | unchanged |
| `tcoarse_seq` | 0.999308–0.999998, **range 0.00069** | 0.080446–0.891196, range 0.81075 | 0.919462 | **changed** |
| `tcoarse_bi` | 0.196315–0.710288 | 0.003068–0.429869 | 0.574942 | **changed** |

### What this does and does not settle

Still no reference output exists, so **neither run can be called correct**.

But one of the two is observably uninformative, and that needs no ground truth
to see: un-normalized, `tcoarse_seq` returns 0.9993–0.99999 across eleven TCRs
whose structures, sequences and `tcoarse_str` scores differ by two orders of
magnitude. A classifier whose output varies by 0.0007 across inputs that differ
that much is reporting nothing about any of them, however confident 0.9999
looks. Normalized, the same classifier on the same inputs spreads over 0.81 and
puts the TCRs in a different order.

So the plugin's current default — un-normalized, matching `inference.nf:15` —
produces a degenerate `tcoarse_seq`, and moves `tcoarse_bi` substantially too.
Note what that implies about the port: the **old** plugin normalized, the
2026-12-23 work changed it to match `inference.nf`, and this is the first
evidence about which of the two upstream disagreements was right.

Two places now assert the opposite of what was measured, and must not be left
standing whichever way this is resolved:

- `Blocks/TCoaRse/Embeddings.py:67` — "the shipped classifiers are run on
  embeddings that are not normalized"
- `Blocks/TCoaRse/TCoaRsePipeline.py:773-774` — the same claim

**This is for the author to settle**, because only the training runs know what
the classifiers were fitted on. It is no longer a question with no evidence
attached: `inference.nf` and the shipped classifiers cannot both be right.

## The relocated env and its dead console scripts (2026-12-29)

Job 50790688, the first run with the three optional analyses enabled, failed
after 1m 23s at step 4 of 15. Every `pdb_tools` call inside Quality Metrics
exited **126**:

```
/bin/sh: .../f_conda_envs/esmc/bin/pdb_selchain:
  /gpfs/projects/bsc72/aascunce/conda_envs/esmc/bin/python3: bad interpreter
```

The env was moved from `conda_envs/esmc` to `f_conda_envs/esmc` at some point,
and conda writes the interpreter's absolute path into the shebang of every
console script it installs. The old path no longer exists, so each of

| Script | Needed by |
|---|---|
| `pdb_selchain`, `pdb_chain`, `pdb_reres`, `pdb_delhetatm` | Quality Metrics, Replica Consensus |
| `DockQ` | Replica Consensus |

is unrunnable, while `<env>/bin/python -m pdbtools.pdb_selchain` and
`-m DockQ.DockQ` work perfectly: the packages are installed and intact, and
only the entry-point scripts are broken. The env is the author's and
**read-only to us**, so it is not fixed there.

`pdbtools_shim/` holds a wrapper per script that reaches the same module
through `-m`. Put it **first** on `PATH` and point it at the env's
interpreter:

```
PATH=<plugin>/devtools/mn5/pdbtools_shim:<env>/bin:$PATH
TCOARSE_SHIM_PYTHON=<env>/bin/python
```

`<env>/bin` goes on `PATH` too because `process_folder.py:410` and `:642` call
a bare `python` for `pdockq.py` and `ipsae.py`, and those need the env's
packages. The wrappers come first, so the broken console scripts beside that
interpreter are never reached.

**A `test -x` preflight does not catch this.** The files exist and carry the
execute bit; only their shebang is dead. The dry run before job 50790688
checked exactly that and passed. Check an interpreter by running it:

```bash
pdb_selchain --help >/dev/null 2>&1 || echo "pdb_tools is not runnable"
```

This belongs with whoever maintains the env; the shim is a workaround for one
machine, like `sdpa_fix/` above it. Reinstalling `pdb_tools` and `DockQ` in
place, or recreating the env at its current path, would retire it.
