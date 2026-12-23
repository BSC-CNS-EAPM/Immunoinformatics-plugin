# TCoaRse update — spec

**Date:** 2026-12-23
**Source:** AC's requirements (message of 2026-12-23) plus
[Alexasparis/TCoaRse](https://github.com/Alexasparis/TCoaRse) (private) at
`main` `ae599e4`, pushed 2026-12-22.

## 1. Which repository the plugin targets

The plugin today ports `tcoarse_prediction.nf` from
[BSC-CNS-EAPM/TCoaRse-nf](https://github.com/BSC-CNS-EAPM/TCoaRse-nf). **That
file no longer exists anywhere.** TCoaRse-nf replaced it with `downstream.nf`
(`68be4ca`, 17 Nov), and the work then moved to a new repository,
`Alexasparis/TCoaRse`, which is what this plan targets:

| | TCoaRse-nf `68be4ca` | **Alexasparis/TCoaRse `ae599e4`** |
|---|---|---|
| Inference pipeline | `downstream.nf` | **`inference.nf`** |
| Input preparation | loose scripts | `inputs.nf` (out of scope) |
| Training | — | `training.nf` (out of scope) |
| Model selection | always all three | **`--models str,seq,bi`** |
| Classifier overrides | none | **`--str_model`, `--seq_model`, `--bi_model`** |
| Potential override | hardcoded `pot_7` | **`--potential`** |
| Quality metric | — | **`--quality_metric`, default `ipsae_d0chn`** |
| Potentials shipped | `pot_7`, `pot_8`, `pot_9` | **`pot_7` only** |
| Reference metadata | `data/af3_training.csv` | **`data/metadata_af3_training_tcrpmhc.csv`** |
| Reference structures | `data/pdbs_merged/` | `data/pdbs` + `data/pdbs_merged` (269 complexes) |
| `ESMC_DIR` | one laptop's HF cache | **`/gpfs/projects/bsc72/weights/ESMC-6B`** |
| Docs | one README | `docs/inference.md`, `docs/inputs.md`, `docs/training.md` |

Everything the plugin currently calls is wrong against this revision, not merely
incomplete:

| What the plugin passes | What `ae599e4` takes |
|---|---|
| `predictor_tcoarse.py` + `tcoarse.json` | `predictor_tcoarse_str.py` + `tcoarse_str.json` |
| `predictor_esmc.py` + `esmc.json` | `predictor_tcoarse_seq.py` + `tcoarse_seq.json` |
| `predictor_bimodal.py` + `bimodal.json` | `predictor_tcoarse_bi.py` + `tcoarse_bi.json` |
| `pretrained_models/potential/` | `pretrained_models/potentials/pot_7/` |
| `merge_energies.py -tar … -o …` | `-pydock … -out …` |
| `similarities_af3.py -post -post_pdb -o_seq -o_str -n_jobs` | `-pdb_info -pdb_dir -out_seq -out_str -workers` |
| `process_folder.py --ipsae-scripts-dir <dir>` | `--ipsae-script <file>` |
| `contact_maps.py -notexp`, `energetic_scorer.py -notexp` | neither takes it |

## 2. What the plugin must do

Requirements as given, numbered for the plan to refer to.

### R1 — One input, three formats
`--af3_dir` is a folder holding any of:
- the output of a local AlphaFold 3 installation,
- the output of AlphaFold Server,
- a folder of PDB files named `{tcr_id}_{model_number}.pdb`, where the model
  number is the integer after the **last** underscore — `TCR_12_A_3.pdb` is
  model 3 of TCR `TCR_12_A`. One or several models per TCR.

`cp_models.py` detects all three itself, so the plugin passes the folder through
and does not ask which it is. (`inference.nf` still keeps `--af3_dir` and
`--pdb_dir` as two mutually exclusive parameters; the plugin exposes one input,
as asked.)

### R2 — Chain map
Default `D:E:C:A:B`, in the order **TCR α, TCR β, peptide, MHC, β2-microglobulin**.
At `ae599e4` both `contact_maps.py` and `energetic_scorer.py` parse exactly that
order, so the value is passed through unchanged. (`energetic_scorer.py`'s `-chains`
help text still claims `B2M:MHC` and a `D:E:C:B:A` default; its code reads
`cm[3]` as MHC and `cm[4]` as β2m, like `contact_maps.py`. The help string is
wrong, not the parsing — worth telling Alex.)

### R3 — Drop "Predicted structures"
The selector goes away: the workflow detects the input format and the scripts no
longer take `-notexp`.

### R4 — Optional analyses, as checkboxes
- `--quality` — structural quality assessment
- `--similarity` — sequence and structural similarity to the AF3 TCR–pMHC set
- `--consensus` — replica consensus analysis

All three default to off.

### R5 — `--models`
The user picks which predictors run, in any combination of `str`, `seq`, `bi`.
Default: all three. `--models bi` runs the bimodal one only; `--models str,bi`
runs structure and bimodal.

### R6 — Bring your own embeddings, classifiers and potential
Any of these may be supplied, in any combination; whatever is not supplied falls
back to the default:

- `--embeddings_h5` — precomputed embeddings, in the format the repo documents
- `--seq_model`, `--str_model`, `--bi_model` — classifiers
- `--potential` — used by the structure model and the bimodal one

### R7 — Threshold gating
The contact threshold (7 Å) is editable **only** when a potential is supplied
together with a structure classifier or a bimodal classifier. A sequence
classifier alone does not enable the field.

### R8 — Results
- `--outdir` (`final_results/`) holds the deliverables; `tcoarse_predictions.csv`
  is shown as a table in the web page, the way PredIG's results are.
- `--results_dir` holds intermediates and may be deleted.

### R9 — Naming and documentation
- The block is called **TCoaRse**, not "TCoaRse Pipeline".
- The page and the docs stop reproducing the pipeline's steps; they point at the
  repository for the detail.

## 3. Reference invocation

```bash
./nextflow run inference.nf \
  --af3_dir examples/inference/test_af3 \
  --quality --similarity --consensus \
  --results_dir examples/inference/test/results \
  --outdir examples/inference/test/final_results
```

```bash
./nextflow run inference.nf --af3_dir examples --models bi --outdir final_results_bi -resume
```

## 4. What `inference.nf` settles

Two things the earlier draft of this spec had to work around are now decided
upstream, and the plugin follows:

- **No placeholder tables.** `generate_final_output.py` at `ae599e4` requires
  only `-metadata`, `-o` and at least one prediction file; `-pydock`, `-qm`,
  `-pw`, `-sim_seq`, `-sim_str` and the other two predictions are optional, and
  each output file is written only when its input was given. A run with
  `--models seq` omits the flags it has nothing for.
- **`-metric` only with `--quality`.** `inference.nf` passes
  `-metric ${params.quality_metric}` only when `--quality` is on, and the script
  errors unless that column exists in a non-empty `-qm` file.

Two things the plugin keeps doing its own way, deliberately:

- **pyDock.** `scripts/run_pydock.py` writes `config.yaml` into
  `<installation>/pydock/` and scores `chunk_000000` only. A shared GPFS
  installation is read-only, and more than `complexes_per_chunk` (5000)
  complexes produce more than one chunk. The plugin keeps generating its own
  config in the run folder and looping over every chunk.
- **Staging.** `--staging-dir` defaults to `<installation>/af3_staging` in both
  `cp_models.py` and `process_folder.py`. AlphaFold Server inputs would be
  converted there, inside a read-only installation shared between users, so the
  plugin passes a staging directory inside the run folder.

## 5. Out of scope

- `inputs.nf` (the pre-AF3 half: `stitch.py`, `pmhc_filtering.py`,
  `af3_jsons.py`, and the external predictors they drive) and `training.nf`.
- Any change to the TCoaRse repository. It is treated as read-only; where a
  script reads a path from `src/config.py` and offers no flag, the plugin
  shadows that module rather than editing it.
