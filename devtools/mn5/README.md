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
