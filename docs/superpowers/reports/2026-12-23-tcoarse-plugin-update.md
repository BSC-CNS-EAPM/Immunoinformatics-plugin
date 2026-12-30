# Bringing the TCoaRse plugin up to date

**23 December 2026** · Albert Cañellas · work on `BSC-CNS-EAPM/Immunoinformatics-plugin`,
branch `feat/tcoarse-inference`, open as
[pull request #15](https://github.com/BSC-CNS-EAPM/Immunoinformatics-plugin/pull/15).

The TCoaRse application moved to a new repository and changed shape. The Horus
plugin was written against the old one and had drifted far enough that several
of its settings pointed at scripts and flags that no longer existed. This is
what was changed, what was fixed along the way, and what has not been checked.

## Contents

- [What this was about](#what-this-was-about)
- [The findings in brief](#the-findings-in-brief)
- [What the new TCoaRse needed](#what-the-new-tcoarse-needed)
- [Can it run anywhere but MareNostrum?](#can-it-run-anywhere-but-marenostrum)
- [What was wrong in the old port](#what-was-wrong-in-the-old-port)
- [The state of the all-in-one block](#the-state-of-the-all-in-one-block)
- [What has been checked, and how](#what-has-been-checked-and-how)
- [Problems in TCoaRse itself](#problems-in-tcoarse-itself)
- [What is left](#what-is-left)
- [Where everything lives](#where-everything-lives)

## What this was about

The plugin is a Horus port of TCoaRse, which predicts whether a T-cell receptor
binds a given peptide-MHC complex. It does that by scoring predicted structures
of the complex three ways: from the energies of the contacts between the chains,
from a language-model embedding of the sequences, and from both together.

Two things happened upstream. The code moved from `BSC-CNS-EAPM/TCoaRse-nf` to
[`Alexasparis/TCoaRse`](https://github.com/Alexasparis/TCoaRse), and the
workflow there was rewritten: the old `tcoarse_prediction.nf` became
`inference.nf`, with different process names, different flags, and several
choices that used to be fixed now exposed as options. The work was planned
against commit `ae599e4` of the new repository.

The plugin does not contain any of TCoaRse's science. Each block builds a
command and runs TCoaRse's own scripts on a cluster, so "porting" means getting
the command lines, the file names and the settings right — and the plugin had
been building commands with flags the new scripts reject.

## The findings in brief

- **Nine requirements** came from the new workflow — one input accepting three
  different layouts, a choice of which models run, three optional analyses, and
  the ability to bring your own trained models. All nine are implemented.
- **The plugin could only ever submit jobs at BSC.** Not because of a path, but
  because the job launcher recognised clusters by hostname and refused anything
  it did not know. Fixed.
- **Three real bugs in the old port** would have produced wrong numbers rather
  than errors. The worst swapped two protein chains, which silently removes a
  whole class of contacts from the scoring.
- **Five problems in TCoaRse itself.** Four found by reading it closely, one by
  running it. Two change results quietly; one of those needs the author to
  settle it.
- **The pipeline was then run**, on all three example layouts, every step but
  the two needing weights this machine does not have. It completes, and running
  it found three defects that reading had not — two of them in this plugin.
- **60 automated tests**, up from 25. They check the commands, the uploads and
  the outputs; they do not open the user interface, and nothing has run on a
  cluster outside BSC.

## What the new TCoaRse needed

Nine requirements, written down as a spec before any code changed, then built
as twelve tasks with tests.

| | Requirement | Where it ended up |
|---|---|---|
| R1 | One input folder, three possible layouts: a local AlphaFold3 run, an AlphaFold Server download, or plain PDB files | the workflow detects which; no selector |
| R2 | Chain order `D:E:C:A:B` — TCR α, TCR β, peptide, MHC, β2-microglobulin | one default for every step |
| R3 | Drop the old "Predicted structures" selector | removed |
| R4 | Three analyses, each optional and off by default | three checkboxes |
| R5 | Choose which predictors run | `--models`, any of `str`, `seq`, `bi` |
| R6 | Supply your own classifiers, potentials or embeddings | five override fields, each with an upload |
| R7 | The contact threshold is editable only in one specific case | gated in the page and the block |
| R8 | Separate the deliverables from the deletable intermediates | `final_results/` and `results/` |
| R9 | Rename the block, stop restating the pipeline | done, and the docs now point at the repository |

Two of these deserve an explanation, because they look arbitrary.

**Why the threshold is locked (R7).** The energetic scorer counts contacts
between chains that fall within a distance threshold, and scores them against a
table of statistical potentials. Those potentials are *fitted* at one threshold
and named after it — `pot_7` is the 7 Å table. Changing the threshold without
changing the table scores contacts against numbers derived from a different
cut-off, which is not an error anyone would notice in the output. So the field
unlocks only when a potentials folder is supplied *together with* a structure or
bimodal classifier. A sequence classifier does not unlock it, because it reads
no contacts at all.

**Why the model number is the last underscore (R1).** In the PDB layout the file
`TCR_12_A_3.pdb` means TCR `TCR_12_A`, model 3. The identifier itself contains
underscores, so only the final one separates the model number.

## Can it run anywhere but MareNostrum?

It can now. It could not before, and the reason was not where anyone would look
for it.

The visible problem was the *Partition* setting: a closed dropdown of six
MareNostrum queue names, so on another cluster the queue could not even be
typed. The real problem was underneath. The job launcher decided how to build a
job by matching the remote's **hostname** — `glogin`, `alogin`, `mt1`, `nord`,
`amdlogin` — and handing the work to a library with one module per BSC machine.
Anything else reached this:

```python
else:
    raise Exception("Cluster not supported.")
```

So the plugin was installable anywhere and able to submit only at BSC.

Four changes:

- **The job settings are plain SLURM.** *Partition* is free text, with the
  MareNostrum queues as a placeholder. *QoS*, *Account* and *Walltime* are new:
  SLURM asks for them separately and MareNostrum does not, which is why they had
  never existed. The MareNostrum path passes an account or a walltime only when
  one was given, so a `bsc72` user sees no change at all.
- **An unrecognised host gets a real job array** rather than an exception —
  written in the plugin, not in the BSC library: the directives SLURM itself
  defines, nothing machine-specific, and anything unset left out, because a
  directive with an empty value is a job that will not queue.
- **The pyDock container image is no longer a required setting.** It pointed at
  a file TCoaRse already ships, so it now falls back to
  `<checkout>/pydock/pydock.sif`.
- **A new *Check Setup* block** looks for the checkout, the python interpreter
  and every model file *on the machine that will run the jobs*, and reports what
  it found, before anything is uploaded or queued. It fails only on the three
  things that stop everything; a missing classifier is reported against the step
  that needs it, since a run not using that step is unaffected.

One caveat, stated plainly: **this has never been run on a non-BSC cluster.**
The generic script is tested; the decision to use it is not, for the reason
given in [what has been checked](#what-has-been-checked-and-how).

## What was wrong in the old port

Three defects that produced wrong numbers rather than failures.

**The chain map was converted between two scripts that never disagreed.** The
plugin believed `contact_maps.py` and `energetic_scorer.py` expected the five
chains in different orders, and rewrote the map between them. Reading both: they
parse the map identically — position 4 is MHC, position 5 is β2-microglobulin.
The conversion was therefore wrong in both directions, and the symptom is
silence. A swapped MHC and β2-microglobulin zeroes every TCR–MHC and
peptide–MHC contact, so the scorer returns a number, just not the right one. The
conversion was deleted, not corrected.

**The shipped flow preset was a trap.** `TcoaRse_Pipeline.flow` was generated in
September and still carried a removed setting and the old, wrong chain map.
Opening it handed you a flow pre-configured to swap those two chains. Nothing
referenced it — the README, the docs and the generator all mean a different file
— so it was replaced by the generated 16-block preset.

**The ESMC weights were unreachable off MareNostrum.** TCoaRse hardcodes a
`bsc72` path for the 6-billion-parameter embedding model and otherwise falls back
to downloading it from Hugging Face, which a compute node with no internet
cannot do. The weights are now a setting.

Alongside these, every command was rebuilt against the new scripts: flags that
had been renamed or removed, two scripts whose parameter names are misleading
(`--ipsae-script` takes a file despite the receiving variable being called
`ipsae_scripts_dir`), and a required flag that replaced an optional one.

## The state of the all-in-one block

This is the block that runs the entire workflow as a single job, configured from
one setup page, rather than as a flow of separate blocks on the canvas. It
exists for a hosted Horus, where filling in a form and getting predictions back
is the only sensible interface.

**It is the most complete part of this work.** All nine requirements are
implemented in it, and 25 of the 59 tests exercise it directly.

What it does now:

- Takes the input folder in any of the three layouts, and stages the models
  inside the flow folder rather than beside the user's data.
- Builds its step list **conditionally**. A run with `--models seq` and no
  analyses skips contact maps, pyDock and the energetic scorer entirely —
  roughly half the pipeline, and the expensive half. The progress count follows
  the steps actually built.
- Refuses the quality analysis up front when the input has no AlphaFold
  confidence files, which a folder of PDB files never has. The check runs on the
  machine that will run the jobs, and only when the analysis was asked for.
- Writes deliverables to `final_results/` and intermediates to `results/`, can
  delete the intermediates on success only, and shows the predictions as a table
  when the run finishes.
- Enforces the threshold rule described [above](#what-the-new-tcoarse-needed),
  raising rather than running with a threshold the potentials do not match.

Its setup page drives 20 settings: the input, the chain map, the model
selection, the three analyses with the quality metric appearing only when its
analysis is on, the five overrides each with a file upload, and the two output
folders with their cleanup switch. The threshold field is *disabled* under
exactly the conditions the block would refuse, so the page cannot be used to
build a state the block rejects.

**What is not on the page.** Four settings are saved at their defaults with no
control: the ESMC device (GPU or CPU), the number of I/O workers, the pyDock
chunk size, and the pyDock modules. All four fall back to the block's own
variables, which are editable on the canvas — so nothing is lost in the plugin.
For a hosted server where the page is the *only* interface, the **device** one
matters: it decides whether the embedding step asks for a GPU, and it cannot
currently be chosen from the page.

**What has not been checked at all.** The page has never been opened in a
running Horus. The TypeScript compiles, the bundle builds, and the logic behind
the threshold gate is tested on the Python side — but the gate itself, the file
uploads and the round trip to the storage endpoint have only been reasoned
about, never clicked. That is the single largest untested surface in this work,
and it is worth an hour with the plugin installed before anyone relies on it.

## What has been checked, and how

Two different things, and it is worth keeping them apart.

### The 60 automated tests

They replace the block runtime with a fake and the job launcher with a
recorder, so each one runs a block's action and inspects the command it would
have submitted, the files it would have uploaded and the outputs it declared.
That needs neither a cluster nor TCoaRse's dependencies, and it is a real check
of the part that was broken — the commands.

```bash
~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py
```

### The pipeline, actually run

The tests cannot tell whether TCoaRse's scripts *accept* those commands. So
`devtools/run_tcoarse_examples.py` builds each command with the same builders
the blocks use and runs it, against the example sets TCoaRse ships.

Everything below was run on this laptop, Python 3.10, 4 CPUs, Singularity for
pyDock. **The whole pipeline completes**, on all three input layouts:

| layout | detected as | models | metadata | energies | merged | predictions |
|---|---|---|---|---|---|---|
| `test_pdbs` | PDB | 55 | 55 | 55 | 55 | 11 |
| `test_af3` | local AF3 | 55 | 55 | 55 | 55 | 11 |
| `test_af3_server` | AF Server | 10 | 10 | 10 | 10 | 2 |

No row is lost between one step and the next, each layout is detected without
being told, and all three write the same deliverables. Predictions come out one
per TCR with populated scores — `tcoarse_str` from 0.0013 to 0.306 across the
eleven in `test_af3`.

A single run with **every analysis switched on**, which is the all-in-one block
at its fullest, takes about seven minutes for 55 models:

| step | time | | step | time |
|---|---|---|---|---|
| Copy Models | 4.8 s | | Replica Consensus | 31.4 s |
| Structure Metadata | 2.2 s | | Contact Maps | 6.1 s |
| Quality Metrics | 166.3 s | | pyDock Energies | 84.6 s |
| Quality Tier | 1.1 s | | Energetic Scorer | 4.7 s |
| AF3 Similarities | 113.7 s | | Merge Energies | 0.5 s |
| | | | Structure Predictor | 0.8 s |
| | | | Final Output | 0.4 s |

Its predictions table carries `ipsae_d0chn` alongside the score, which is the
quality metric reaching the final table only because the quality analysis ran —
the wiring R8 asked for, and something no unit test could show.

**Running it found three things reading had not.** Each is its own commit:

- **`pdb-tools` was missing from `devtools/tcoarse-env.yml`.** Nothing imports
  it; two scripts pipe PDB files through its command-line programs. An
  environment built from this repository failed two of the three analyses with
  exit 127. (The blocks were already right: they put the interpreter's `bin/`
  on the job's `PATH`. The first diagnosis blamed them, wrongly — the harness
  was the thing not doing it.)
- **pyDock archives accumulated across runs.** `worker_chunk.py` keeps results
  in `$TMPDIR/pydock_array_${SLURM_JOB_ID:-local}_<chunk>`, and off SLURM that
  job id is the literal `local`, so every local run shares one never-cleaned
  folder and tars whatever is in it. Running two layouts in a row gave 110
  energy rows for 55 models. `merge_energies` joins on the TCoaRse energies, so
  the totals still came out right — which is exactly what made it worth
  fixing. The step now gets a folder of its own.
- **The quality analysis exits 0 on a folder of PDB files.** It reports "Found
  0 TCR folders", writes nothing, and succeeds; the step after it then dies
  with a `FileNotFoundError` naming a CSV. This settles a question the code
  could not: the block's up-front refusal is necessary, not over-cautious.

Four awkward inputs behave:

| input | what happens |
|---|---|
| one model of one TCR | consensus exits 0, header-only CSV, no crash |
| an empty folder | `cp_models.py` fails loudly, naming the folder |
| all three layouts mixed in one folder | 5 + 5 + 1 detected and staged correctly |
| `tcr_12_A_3.pdb` + `tcr_12_B_3.pdb` | **one survives**, silently — upstream issue 2 |

### What is still unchecked

1. **The sequence and bimodal models.** Both need the ESMC-6B weights, which
   are not on this machine. Eleven of the fourteen steps ran; the three that
   did not are all downstream of that one missing folder, and verifying them
   means a run on MareNostrum.
2. **The user interface.** No test and no run opens the setup page.
3. **The choice of job builder.** The generic SLURM script is tested, including
   that it omits what it was not given, but reaching it needs the BSC library
   the test environment deliberately omits — and no non-BSC cluster has been
   tried.
4. **Whether the predictions are *correct*.** Everything above shows the
   scripts accept the commands and return the expected shape and count. There
   is no reference output in the repository to check a score against.

## Problems in TCoaRse itself

Four, found while matching the blocks to `ae599e4` and
[posted on the pull request](https://github.com/BSC-CNS-EAPM/Immunoinformatics-plugin/pull/15#issuecomment-8004682763)
with line numbers.

| What | Where | Effect |
|---|---|---|
| The chain-map help contradicts the parsing: it documents `…:B2M:MHC` and a default of `D:E:C:B:A`, while the code reads position 4 as MHC and the real default is `D:E:C:A:B` | `scripts/energetic_scorer.py:182`, `197-198` | anyone following the help silently zeroes the MHC contacts |
| `re.search(r"(tcr_\d+).*_(\d+)$", stem)` discards the middle of the name, and tasks are keyed by destination | `scripts/cp_models.py:110`, `52` | `tcr_12_A_3` and `tcr_12_B_3` collide; the second is dropped without a warning. Depends on filename casing — uppercase `TCR_` escapes because the pattern is case-sensitive |
| `chunk_id` is hardcoded to 0, and the config is written inside the installation | `scripts/run_pydock.py:20-22` | everything past the first 5000 complexes is dropped; a shared install cannot be used |
| Embeddings are generated un-normalized | `inference.nf:15` | the plugin normalized them. One of the two is wrong, and it changes predictions quietly |

The last one cannot be settled from the repository: it depends on what the
shipped classifiers were trained on. **It is the one worth asking the author
about first**, because the other three either fail loudly or depend on input
naming, while this one just shifts the scores.

There is also a housekeeping item: `scripts/scripts/` and `src/src/` are
committed duplicates whose contents differ from the top-level files.

## What is left

- **Open the page in a running Horus** and exercise the threshold gate, the
  uploads and the storage endpoint. Now the largest untested surface by some
  way, since the pipeline underneath it has been run.
- **Run the sequence and bimodal models** wherever the ESMC-6B weights live.
  Three of the fourteen steps have never executed.
- **Run it once on a non-BSC cluster.** The first one will probably turn up
  something about module names or how that site expects `--account`.
- **Add the ESMC device to the page**, for a hosted server where the page is the
  only interface.
- **The capped server branch.** The one decision to make before starting it:
  whether the resource cap lives in the block or only in the page. If only in
  the page, a block dropped straight onto the canvas bypasses it entirely, so the
  cap has to be in the block.
- **Ask Alex about the normalization**, and pass on the other three.

## Where everything lives

| What | Path |
|---|---|
| The spec, with all nine requirements | `docs/superpowers/specs/2026-12-23-tcoarse-update.md` |
| The twelve-task plan | `docs/superpowers/plans/2026-12-23-tcoarse-update.md` |
| Every command the plugin builds | `Immunoinformatics/Include/tcoarse_steps.py` |
| The all-in-one block | `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py` |
| Its setup page | `src/SetupTCoaRse/pages/Setup.TCoaRse.tsx` |
| The page's server endpoints | `Immunoinformatics/Include/Pages/setup_tcoarse.py` |
| The job launcher, incl. the generic SLURM script | `Immunoinformatics/Include/slurm_utils.py` |
| The tests | `Tests/test_tcoarse_blocks.py` |
| Plugin documentation | `docs/TCoaRse.md` |

The branch is thirteen commits, one per task plus the portability work,
`+4916 / −533` across 36 files. Nothing is merged; the pull request needs a
review, and the repository has no continuous integration, so those 59 tests are
the only gate there is.
