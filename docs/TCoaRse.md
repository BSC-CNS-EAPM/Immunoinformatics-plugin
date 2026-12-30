# TCoaRse blocks

TCoaRse predicts **TCR–pMHC binding** from predicted structures of the complex.
It scores each model from its coarse-grained and pyDock energies, from ESMC
sequence embeddings, or from both combined, and can report how reliable each
model is.

These blocks are a Horus port of
[TCoaRse](https://github.com/Alexasparis/TCoaRse)'s `inference.nf`: one block per
process, the same scripts and the same outputs. **What the pipeline does, and
why, is documented in that repository** — this page covers the plugin: what each
block takes, what it writes, and what had to be done differently to run it from
Horus.

---

## 1. Requirements

| What | Why | Note |
|---|---|---|
| A TCoaRse checkout | holds `scripts/`, `src/`, `pydock/`, `pretrained_models/`, `data/` | on the machine that runs the jobs |
| A python environment with the TCoaRse dependencies | torch, transformers, DockQ, tcrdist, anarci, h5py, Levenshtein, joblib… | **not** installed by the plugin |
| `pdb-tools` **on the PATH** | *Quality Metrics* and *Replica Consensus* only | see below — this one is easy to miss |
| The pyDock Singularity image | only for the *pyDock Energies* block | ships as `pydock/pydock.sif` in the checkout; the setting overrides it |
| A folder of predicted structures | the input of the pipeline | any of the three layouts below |
| A GPU | only for *ESMC Embeddings* with `device = cuda` | CPU works, slower |

The heavy scientific stack is deliberately kept out of `plugin.meta`: the blocks
shell out to the TCoaRse scripts instead of importing them, so you point the
plugin at an environment that already works.

**Why `pdb-tools` has its own row.** Every other dependency is *imported* by a
script, so a missing one shows up as an ImportError naming the package.
`pw_sim.py` and `process_folder.py` instead pipe PDB files through its
command-line programs (`pdb_selchain`, `pdb_chain`, `pdb_reres`,
`pdb_delhetatm`), calling them by bare name. An environment without it fails
with `returned non-zero exit status 127` — the shell's "command not found" —
naming a *program*, from inside a worker thread, which is considerably harder to
read back to a missing package.

The blocks already put the interpreter's `bin/` on the job's `PATH`, so these
programs resolve without the environment being activated, on a cluster and
locally alike. That handles *where* they are, not *whether* they are installed:
`devtools/tcoarse-env.yml` had omitted the package, and an environment built
from it could not run those two analyses. A run using neither is unaffected.

### Accepted input layouts

TCoaRse detects the layout itself, so there is nothing to select. Three are
accepted, and a folder may even mix them.

**A local AlphaFold3 run** — one folder per complex:

```
test_af3/                     <- this folder is what you select
├── tcr_17/
│   ├── seed-444247451_sample-0/
│   │   ├── tcr_17_seed-444247451_sample-0_model.cif
│   │   └── tcr_17_..._confidences.json
│   └── …
├── tcr_18/
└── …
```

From TCoaRse `ca6dcf4`, a seed folder can also contain `model.cif`. If both
names are present, the sample-specific file takes precedence. You can also
select a single job folder containing the seed folders directly.

**An AlphaFold Server download** — the `*_model_N.cif` files with their
`*_job_request.json`, either in one folder or one folder per job. These are
converted to the layout above before anything else runs, in `af3_staging/`
inside the flow folder.

**A plain folder of PDB files**, named `<tcr_id>_<model_number>.pdb`. The model
number is the integer after the **last** underscore, so `TCR_12_A_3.pdb` is
model 3 of TCR `TCR_12_A`. Several models per TCR, or a single one, both work.

For lowercase names containing `tcr_<digits>`, TCoaRse keeps that ID and
the final model number. For example, `tcr_12_A_3.pdb` and `tcr_12_B_3.pdb`
both become `tcr_12_3.pdb`. *Copy Models* and the combined pipeline check
for these collisions before submission and report both filenames. Rename
them to preserve unique IDs, for example `TCR_12_A_3.pdb` and `TCR_12_B_3.pdb`.

The three example sets of the TCoaRse checkout,
`examples/inference/test_af3`, `test_af3_server` and `test_pdbs`, are the same
models in each of the three layouts.

Every result file is prefixed with the **name of the flow**, sanitized into
something usable as a filename: a flow named `examples` writes
`examples_metrics.csv`, `examples_pdb/`, …

(The Nextflow pipeline used `params.basename`, the name of the AF3 outputs
folder. Name the flow after the dataset to get the same filenames.)

---

## 2. How the blocks execute

Every block except *AF3 Outputs* is a `SlurmBlock` submitted through the shared
BSC launcher (`Include/slurm_utils.py`). For each block Horus:

1. builds the command line from the configuration and the block variables,
2. creates a run folder (the flow folder locally, a copy of it on the remote),
3. uploads only the inputs that job needs,
4. runs it — locally as a background script, on a cluster as a SLURM job,
5. downloads the results back into the flow folder.

Two consequences worth knowing:

- **Every output is a file in the flow folder.** Outputs are wired between
  blocks as paths; an input coming from anywhere else is copied into the flow
  folder first, because the job only ever sees that folder.
- **The AF3 outputs folder is never uploaded.** It is typically large and
  already sits on the cluster, so it is used in place: the path you select must
  be valid *on the machine that runs the jobs*.

---

## 3. Setup

### 3.1 Plugin configuration

*Settings → Plugins → Immunoinformatics → **TCoaRse***. Only the first two
fields are normally needed; everything else defaults to a path inside the
installation folder and is there for non-standard layouts.

| Field | Required | Default / example |
|---|---|---|
| **TCoaRse installation folder** | yes | `/gpfs/projects/bsc72/…/TCoaRse` |
| **TCoaRse python executable** | recommended | `…/conda_envs/tcoarse/bin/python` |
| **Cluster conda environment** | cluster only | `/gpfs/projects/bsc72/conda_envs/tcoarse` → `source activate …` in the job |
| **Cluster modules** | cluster only | `bsc/1.0, anaconda, singularity` (add `cuda/12.6` for embeddings) |
| **pyDock Singularity image** | pyDock block | `/gpfs/…/pydock3_cythonize_20260622.sif` |
| Scripts folder | no | `<root>/scripts` |
| Src folder | no | `<root>/src` |
| pyDock folder | no | `<root>/pydock` |
| TCoaRse model | no | `<root>/pretrained_models/tcoarse_str.json` |
| Bimodal model | no | `<root>/pretrained_models/tcoarse_bi.json` |
| ESMC model | no | `<root>/pretrained_models/tcoarse_seq.json` |
| Quality classifier | no | `<root>/pretrained_models/rf_quality.pkl` |
| ESMC weights folder | no | the path TCoaRse hardcodes (`/gpfs/projects/bsc72/weights/ESMC-6B`) |
| Statistical potentials folder | no | `<root>/pretrained_models/potentials/pot_7` |
| AF3 training CSV | no | `<root>/data/metadata_af3_training_tcrpmhc.csv` |
| AF3 training PDBs folder | no | `<root>/data/pdbs` |

**Give the python executable as an absolute path inside the environment**
(`…/bin/python`). The conda environment and modules are only applied on
MareNostrum; an absolute interpreter works everywhere, including local runs.

### 3.2 Per-block job settings

Each block carries the shared Slurm variables:

| Variable | Meaning |
|---|---|
| **Partition** | Free text. On MareNostrum this is the QoS (`gp_bscls`, `gp_debug`, `acc_bscls`, `acc_debug`); elsewhere the SLURM partition |
| **QoS** | Optional, for a cluster that wants it apart from the partition. Empty on MareNostrum |
| **Account** | Optional `--account`. Empty uses your user's default; on MareNostrum, `bsc72` |
| **Walltime** | Optional `HH:MM:SS`. Empty lets the cluster apply its default, which on MareNostrum is the queue's cap |
| **CPUs** | tasks requested; running locally, how many jobs run in parallel |
| **CPUs per task** | CPUs of the task — **this is what sets `--workers`** in the scripts |
| **GPUs** | *TCoaRse* and *ESMC Embeddings* support `--gres=gpu:N`. Request 1 for CUDA embeddings on generic SLURM. The combined block defaults to 0, leaving the choice to the site (MN5 assigns one on `acc_*`). |
| **Environment variables** | extra `export K=V` lines in the job |
| **Script name** | name of the generated submission script |
| **Remove remote folder on finish** | delete the run folder on the remote after downloading |

The TCoaRse scripts parallelize with threads/processes *inside a single task*,
so raise **CPUs per task**, not CPUs. Leaving both at 1 falls back to each
script's own default.

Select the remote per block with the usual Horus block remote selector; `Local`
runs everything on the machine hosting Horus.

**On a cluster other than MareNostrum.** The launcher recognises the BSC
machines by hostname and builds their jobs through `bsc_calculations`, which
carries each machine's conventions. Any other host gets a plain `sbatch` job
array built from the settings above — one array task per job, dispatching on
`SLURM_ARRAY_TASK_ID`. Only the paths in the configuration are then
machine-specific, and *Check Setup* reports which of them the machine can see.
The walltime is checked against the formats `sbatch --time` documents before
anything is written, so a malformed one is refused here rather than at
submission.

This path has not yet been run against a real non-BSC cluster.
`devtools/dry_run_generic_slurm.py` renders the script it would submit for a
host of your choosing, against a fake remote, and checks it; see the README.

---

## 4. The flow

```mermaid
flowchart LR
    A[AF3 Outputs]

    A --> QM[Quality Metrics]
    QM --> QT[Quality Tier]

    A --> CM[Copy Models]
    CM --> SM[Structure Metadata]
    CM --> SIM[AF3 Similarities]
    CM --> PD[pyDock Energies]
    CM --> CMAP[Contact Maps]
    CM --> PDQ[Replica Consensus]
    CM --> ES[Energetic Scorer]

    SM --> SIM
    SM --> EMB[ESMC Embeddings]
    SM --> PE[Sequence Predictor]
    SM --> ME[Merge Energies]

    EMB --> PE
    EMB --> PB[Bimodal Predictor]

    CMAP --> ES
    ES --> ME
    PD --> ME

    ME --> PT[Structure Predictor]
    ME --> PB
```

Read as four branches off the AF3 predictions:

1. **Quality** — *Quality Metrics* → *Quality Tier*. Scores how good each
   AlphaFold3 model is (pDockQ, pDockQ2, ipSAE, PAE) and classifies it into a
   tier. Independent from the predictions; use it to decide which models to
   trust.
2. **Structures** — *Copy Models* turns the AF3 output tree into one merged PDB
   per model, and *Structure Metadata* reads the TCR/peptide/MHC sequences back
   out of those structures. Everything downstream hangs off these two.
3. **Sequence** — *ESMC Embeddings* → *Sequence Predictor*. A prediction from
   sequence alone, no structure or energy involved. Useful as a baseline and as
   the second half of the bimodal model.
4. **Energy** — *Contact Maps* → *Energetic Scorer* (coarse-grained potentials)
   and *pyDock Energies* (electrostatics, desolvation, VdW), merged with the
   metadata by *Merge Energies* into the feature table that feeds the *TCoaRse
   Predictor* and, together with the embeddings, the *Bimodal Predictor*.

Two side branches produce diagnostics rather than predictions: *AF3
Similarities* (how close the new complexes are to the training set — a near
duplicate makes an optimistic prediction) and *Replica Consensus* (how much the
seeds of one complex agree with each other).

The three predictors are independent, and the all-in-one block takes a *Models*
setting saying which to run — any combination of `str`, `seq` and `bi`,
comma separated, all three by default. What runs follows from it:

| Models | What runs |
| --- | --- |
| `seq` | metadata, embeddings, sequence predictor — no pyDock, no structures |
| `str` | the structural branch and the structure predictor — no GPU step |
| `bi` | both branches: the bimodal predictor reads the features and the embeddings together |
| `str,bi` | the structural branch once, then both predictors |

An unknown name is refused before anything is submitted. The preset wires all
three predictors as separate blocks instead.

Three analyses are **off by default** and each is a switch of its own:

| Setting | What it adds | Needs |
| --- | --- | --- |
| *Structural quality assessment* | pDockQ, pDockQ2, ipSAE and the PAE metrics, then a quality tier per model | the AlphaFold confidence files |
| *Similarity to the training complexes* | TCRdist, Smith-Waterman and Levenshtein in sequence, DockQ in structure | — |
| *Replica consensus* | pairwise DockQ between the models of each TCR | — |

### Bringing your own models

Each classifier, the potentials folder and the embeddings may be supplied per
run, in any combination; anything left out falls back to what the installation
is configured with. Supplying the embeddings skips the ESMC step, which is the
only one that wants a GPU.

The **contact threshold** is tied to the potentials: the folders are named
after the threshold they were fitted at (`pot_7` is the 7 Å one), and
`inference.nf` hardcodes `-t 7` to match the `pot_7` it ships. So it is only
editable when you supply potentials and a matching classifier for **every
selected contact predictor**. Selecting both structure and bimodal requires
both classifiers. Sequence alone cannot use a custom threshold.

The combined block stages selected classifier and potential uploads with the
remote job. Paths entered manually must be readable on the execution host.
AF3 archive uploads and Browse are local to the Horus server. For cluster
runs enter the remote AF3 path directly. Clearing all predictors prevents
submission. Older flows with no model selection still default to all three.

The quality assessment is the only one with a prerequisite: its metrics come
from the confidence JSONs, so it cannot run on a plain folder of PDB files.
The pipeline looks for those files on the machine that will run the jobs and
refuses the run if there are none, rather than letting the step fail. When it
is on, the quality table is also what the scores are combined with, through
*Quality metric* (`ipsae_d0chn` by default).

### Running the preset

The wired pipeline ships as the **TCoaRse** flow preset. Open it, select the
folder in *AF3 Outputs*, set the remote and the job settings, and run.

Regenerate the preset after changing any block or port id:

```bash
python devtools/generate_tcoarse_flow.py
```

### Suggested first run

Start with `Copy Models → Structure Metadata → Contact Maps → Energetic Scorer`
on a handful of complexes. It exercises the configuration, the remote and the
upload/download round trip in minutes and without a GPU or the pyDock container.

---

## 5. Block reference

Ids are prefixed with `immuno.` inside flows. "Runs" is the TCoaRse script the
job executes.

### AF3 Outputs · `tcoarse_af3_outputs`

Entry point of the pipeline. Validates the AlphaFold3 outputs folder on the
machine that will run the jobs and passes it downstream.

- **Variables** — *AF3 outputs folder*
- **Outputs** — *AF3 outputs* (folder)
- Not a job: it only runs `ls` over the selected folder on the remote.

### Check Setup · `tcoarse_check_setup`

Looks for the TCoaRse checkout, the python and every model file on the machine
that runs the jobs, and reports what it found. Nothing is queued and nothing is
uploaded, so it is cheap to run first on a machine the plugin has not been used
on before.

- **Inputs** — none
- **Outputs** — *Setup report* → `tcoarse_setup.txt`
- Fails only when the checkout, the python or the scripts are missing: those
  stop everything. A missing classifier, potential or pyDock image is reported
  against the step that needs it, since a run that does not use that step is
  unaffected.

### Quality Metrics · `tcoarse_quality_metrics`

Computes per-model quality metrics: pDockQ, pDockQ2, ipSAE, PAE-derived scores
and contact checks. The most expensive step after pyDock — it reads every seed
of every complex.

- **Runs** `process_folder.py`
- **Inputs** — *AF3 outputs*
- **Variables** — *pLDDT threshold* (70), *Seed workers* (4), *Fast mode*,
  *Verbose*
- **Outputs** — *Metrics CSV* → `<name>_metrics.csv`
- Parallel workers can write the CSV header more than once. Both the standalone
  block and the pipeline remove exact repeats of the full header and log how
  many were removed. Clean files stay byte-for-byte unchanged. An invalid
  header, inconsistent field count or missing data stops the step and leaves
  the original CSV in place.
- *Fast mode* skips the expensive recomputation and reuses metrics already
  present in the AF3 folders.
- Nothing is uploaded: it reads the AF3 folder in place.

### Quality Tier · `tcoarse_quality_tier`

Classifies each model into a quality tier with the pretrained random forest.

- **Runs** `quality_tier.py`
- **Inputs** — *Metrics CSV*
- **Variables** — *Thresholds* (optional, overrides the model's), *Show results*
- **Outputs** — *Quality CSV* → `<name>_quality.csv`

### Copy Models · `tcoarse_copy_models`

Collects the AF3 prediction of every seed/sample and writes it as a single
merged PDB, producing the structure folder the rest of the pipeline consumes.

- **Runs** `cp_models.py`
- **Inputs** — *AF3 outputs*
- **Variables** — job settings only (`--workers`, default 4)
- **Outputs** — *PDB folder* → `<name>_pdb/`

### Structure Metadata · `tcoarse_structure_metadata`

Reads the TCR (CDR3s, V/J genes), peptide and MHC sequences back out of the
structures into a table keyed by `tcr_id` + `model_number`.

- **Runs** `metadata_from_str.py`
- **Inputs** — *PDB folder*
- **Outputs** — *Metadata CSV* → `<name>_metadata.csv`

### AF3 Similarities · `tcoarse_similarities`

Compares the new complexes with the set used to train the models, in sequence
and in structure. A high similarity means the prediction for that complex is
close to something already seen.

- **Runs** `similarities_af3.py`
- **Inputs** — *Metadata CSV*, *PDB folder*
- **Variables** — *Jobs* (`-1` = every core)
- **Outputs** — *Sequence similarity* → `sim_seq.csv`, *Structure similarity* →
  `sim_str.csv`
- Uses the *AF3 training CSV* and *AF3 training PDBs folder* from the config.

### ESMC Embeddings · `tcoarse_embeddings`

Generates ESMC embeddings of the TCR–pMHC sequences. The only GPU step.

- **Runs** `emb_generator.py`
- **Inputs** — *Metadata CSV*
- **Variables** — *GPUs*, *Device* (`cuda`/`cpu`/`mps`), *Normalize* (on),
  *Disable torch.compile* (on), *Batch size* (optional)
- **Outputs** — *Embeddings* → `<name>_embeddings.h5`
- With `device = cuda`, set *GPUs* to 1 and an `acc_*` partition; the block warns
  if you ask for CUDA with no GPUs requested.
- Keep *Disable torch.compile* on unless you know compilation works in your
  environment — it otherwise tends to stall.

### Sequence Predictor · `tcoarse_predictor_esmc`

Predicts binding from the embeddings alone — no structural or energetic
features.

- **Runs** `predictor_tcoarse_seq.py`
- **Inputs** — *Metadata CSV*, *Embeddings*
- **Variables** — *Model* (overrides the configured `tcoarse_seq.json`), *Show results*
- **Outputs** — *ESMC predictions* → `<name>_esmc_predictions.csv`

### pyDock Energies · `tcoarse_pydock`

Scores every model with pyDock inside its Singularity container and packs the
resulting `.ene` files into one archive. Usually the longest step.

- **Runs** `pydock/01_make_manifest.py`, `02_make_chunks.py`,
  `03_validate_chain_mapping.py`, then `worker_chunk.py` once per chunk
- **Inputs** — *PDB folder*
- **Variables** — *Complexes per chunk* (5000), *pyDock modules* (`bindEy`)
- **Outputs** — *pyDock energies* → `<name>_pydock_ene.tar`
- The `config.yaml` is generated in the run folder from the configuration; the
  Singularity image comes from the *pyDock Singularity image* setting.
- Lower *Complexes per chunk* to split the work into more, shorter jobs.

### Contact Maps · `tcoarse_contact_maps`

Computes the residue contact map of every model, the input of the energetic
scorer.

- **Runs** `contact_maps.py`
- **Inputs** — *PDB folder*
- **Variables** — *Chain map* (`D:E:C:A:B`)
- **Outputs** — *Contact maps folder* → `<name>_cm/`

### Replica Consensus · `tcoarse_pairwise_dockq`

DockQ between the different models of the same complex — a convergence measure
of the prediction. A diagnostic branch, nothing consumes it downstream.

- **Runs** `pw_sim.py`
- **Inputs** — *PDB folder*
- **Outputs** — *Replica consensus* → `<name>_pairwise_dockq.csv`

### Energetic Scorer · `tcoarse_energetic_scorer`

Scores TCR–peptide and TCR–MHC contacts. From `ca6dcf4`, the scorer reads
`tcr_p_potential.csv` and `tcr_mhc_potential.csv`. The intermediate energy
table no longer includes the 28 peptide–MHC columns (`e_pmhc_*`, `c_pmhc_*`).

- **Runs** `energetic_scorer.py`
- **Inputs** — *Contact maps folder*, *PDB folder*
- **Variables** — *Chain map* (`D:E:C:A:B`), *Contact threshold* (7 Å),
  *IO workers* (8)
- **Outputs** — *TCoaRse energies* → `<name>_tcoarse_energies.csv`
- The chain map is `tcra:tcrb:peptide:mhc:b2m`, the same order *Contact Maps*
  takes. The scorer's `-chains` help matches this order from `ca6dcf4`.

### Merge Energies · `tcoarse_merge_energies`

Unpacks the pyDock archive and merges its energies with the coarse-grained ones
and the metadata into the feature table the predictors expect.

- **Runs** `merge_energies.py`
- **Inputs** — *TCoaRse energies*, *Metadata CSV*, *pyDock energies*,
  *Metrics CSV* (optional)
- **Outputs** — *Merged features* → `<name>_tcoarse_pydock_energies.csv`
- Wiring *Metrics CSV* adds the quality metrics as extra columns. The Nextflow
  pipeline never did this; the underlying script supports it.

### Structure Predictor · `tcoarse_predictor_tcoarse`

Predicts binding from the merged energetic features.

- **Runs** `predictor_tcoarse_str.py`
- **Inputs** — *Merged features*
- **Variables** — *Model* (overrides `tcoarse_str.json`), *Show results* (on)
- **Outputs** — *TCoaRse predictions* → `<name>_tcoarse_predictions.csv`

### Bimodal Predictor · `tcoarse_predictor_bimodal`

Predicts binding combining the energetic features with the ESMC embeddings.

- **Runs** `predictor_tcoarse_bi.py`
- **Inputs** — *Merged features*, *Embeddings*
- **Variables** — *Model* (overrides `tcoarse_bi.json`), *Show results* (on)
- **Outputs** — *Bimodal predictions* → `<name>_bimodal_predictions.csv`

### Final Output · `tcoarse_final_output`

Collects the predictions and whichever analyses were run into one folder of
deliverables. Everything but the metadata and one prediction file is optional:
connect what the run produced and the rest is left off.

- **Runs** `generate_final_output.py`
- **Inputs** — *Metadata CSV* (required) and, each optional, the *Structure*,
  *Sequence* and *Bimodal predictions*, *Merged features*, *Quality metrics*,
  *Replica consensus*, *Sequence* and *Structure similarities*. At least one
  of the three prediction tables is needed.
- **Variables** — *Quality metric* (empty; needs the metrics table),
  *Show results* (on)
- **Outputs** — *TCoaRse predictions* → `final_results/tcoarse_predictions.csv`,
  *Results folder* → `final_results/`

The scores are always adjusted for coverage, as `inference.nf` does. Giving a
*Quality metric* additionally combines each TCR's score with its best model by
that column, which is why it needs the metrics table; the block refuses the
metric without it rather than letting the job fail on argparse.

---

## 6. Results

The combined pipeline and *Final Output* compare the unique `tcr_id` values
in the exported `metadata.csv` and `tcoarse_predictions.csv`. A warning lists up
to ten missing IDs and the total count. Results remain available. Check for
missing `TCRA`, `TCRB`, `MHC_allele` or `Epitope` values, which can exclude a
TCR from the final table. This check covers IDs present in metadata, even
after intermediate files are deleted. It does not validate individual scores.

With *Show results* enabled, the predictor blocks load their CSV into the
plugin's results page (the same table view the PredIG blocks use), so you can
sort and filter the predictions without leaving Horus.

### The all-in-one block

A pipeline run separates the two halves, as `inference.nf` does with `--outdir`
and `--results_dir`:

```
<flow folder>/
├── final_results/                     <- the deliverables
│   ├── tcoarse_predictions.csv        <- one row per TCR, a score per model
│   ├── metadata.csv
│   ├── model_quality_metrics.csv      <- with the quality assessment
│   ├── replica_consensus_analysis.csv <- with the replica consensus
│   ├── af3_similarity_analysis_*.csv  <- with the similarity analysis
│   └── pydock_energies.csv
├── results/                           <- the intermediates, deletable
│   ├── <name>_pdb/, <name>_cm/, <name>_embeddings.h5, …
│   └── af3_staging/                   <- converted AlphaFold Server models
└── <name>_pipeline_status.tsv         <- which steps completed
```

Use separate, non-overlapping relative subfolders of the run directory.
Use letters, digits, underscores, dots and hyphens in folder names. Symbolic
links and parent directory references are refused.

*Delete the intermediates* removes this run’s generated intermediates after
success and removes the folder only if empty. The status file stays. On a
local rerun, earlier exports and generated model, staging and contact map
directories move under `.tcoarse-previous.*` before processing. Each step clears its
expected files before execution so stale files cannot count as success.

### The standalone blocks

Each writes into the flow folder, prefixed with the flow name:

| File | Produced by |
|---|---|
| `<name>_metrics.csv` | Quality Metrics |
| `<name>_quality.csv` | Quality Tier |
| `<name>_pdb/` | Copy Models |
| `<name>_metadata.csv` | Structure Metadata |
| `sim_seq.csv`, `sim_str.csv` | AF3 Similarities |
| `<name>_embeddings.h5` | ESMC Embeddings |
| `<name>_esmc_predictions.csv` | Sequence Predictor |
| `<name>_pydock_ene.tar` | pyDock Energies |
| `<name>_cm/` | Contact Maps |
| `<name>_pairwise_dockq.csv` | Replica Consensus |
| `<name>_tcoarse_energies.csv` | Energetic Scorer |
| `<name>_tcoarse_pydock_energies.csv` | Merge Energies |
| `<name>_tcoarse_predictions.csv` | Structure Predictor |
| `<name>_bimodal_predictions.csv` | Bimodal Predictor |

---

## 7. Differences with `inference.nf`

The science is TCoaRse's; this plugin only drives it. For what the pipeline
does and why, read the [TCoaRse repository](https://github.com/Alexasparis/TCoaRse)
and its `docs/inference.md` — this page does not restate them, and will not be
kept in step with them.

What differs is how the work is driven, and only in ways that affect what you
get back:

- **pyDock settings come from Horus.** Both implementations process every
  chunk and write a run-specific configuration as of `ca6dcf4`. Horus calls
  the chunk scripts directly to set the Singularity image, modules, CPUs
  and chunk size, and to isolate temporary files between runs.
- **Results are prefixed with the flow name**, not with the name of the input
  folder. Name the flow after the dataset to get the filenames `inference.nf`
  would produce.
- **`merge_energies` can take the quality metrics**, which `inference.nf` does
  not wire.
- **The ESMC weights are a setting.** `src/config.py` hardcodes a `bsc72` path
  and falls back to downloading the model from Hugging Face, which a compute
  node cannot do.

---

## 8. Troubleshooting

| Symptom | Cause |
|---|---|
| *"The TCoaRse installation folder is not configured"* | Set it in the plugin settings. |
| *"The pyDock Singularity image is not configured"* | Only the pyDock block needs it. |
| *"The input 'X' is required"* | The port is not connected. |
| *"… was not produced"* | The job ran but wrote nothing — read the job log above the error; usually a wrong python executable, a missing module, or a script error. |
| `ModuleNotFoundError` inside the job | The *TCoaRse python executable* is not the environment's interpreter, or the conda environment/modules are not set for the cluster. |
| CUDA errors or no GPU found | *Device* is `cuda` but *GPUs* is 0 or the partition is not `acc_*`. |
| Very slow steps | *CPUs per task* is still 1, so the scripts run single-threaded. |
| Long transfer times between blocks | Expected: each block uploads its inputs and downloads its results. The AF3 folder is exempt; the `_pdb` and `_cm` folders are not. |

---

## 9. Development

```bash
python Tests/test_tcoarse_blocks.py     # or: python -m pytest Tests -vv
```

The tests fake the block runtime and replace the job launcher with a recorder,
so they check the command line, the uploaded files and the outputs of all 15
blocks in under a second — no TCoaRse dependencies, no cluster.

Source layout:

```
Immunoinformatics/Include/
├── Blocks/TCoaRse/        one file per block
├── Configs/tcoarseConfig.py
├── tcoarse_utils.py       paths, naming, staging, launch/finish helpers
└── slurm_utils.py         shared BSC job launcher
```
