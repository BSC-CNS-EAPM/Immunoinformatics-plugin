# TCoaRse update Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Point the Horus TCoaRse blocks at `inference.nf`'s scripts in
[Alexasparis/TCoaRse](https://github.com/Alexasparis/TCoaRse) `ae599e4` and give
the single **TCoaRse** block the input, model, override and output behaviour the
spec asks for.

**Architecture:** Every block builds a shell command and submits it through the
shared BSC launcher; nothing imports the TCoaRse dependencies. Today six blocks
build their command inline while the rest use `Include/tcoarse_steps.py`, which
is how the two halves drifted. Task 1 moves every command into
`tcoarse_steps.py` so each later change is one edit, checked by one test, and
lands in both the standalone block and the all-in-one TCoaRse block.

**Tech Stack:** Python 3.12 + HorusAPI (blocks, config, pages), React +
Mantine + Vite (setup page), `Tests/test_tcoarse_blocks.py` (fake runtime,
recording launcher).

**Spec:** [docs/superpowers/specs/2026-12-23-tcoarse-update.md](../specs/2026-12-23-tcoarse-update.md)

## Global Constraints

- **Target revision:** `Alexasparis/TCoaRse` `main` `ae599e4`, the repository
  holding `inference.nf`. Every flag in this plan was read off that revision.
  TCoaRse-nf is no longer the target.
- **The TCoaRse repository is read-only.** No task edits anything in the
  checkout. Where a script reads a path from `src/config.py` and offers no flag,
  the plugin shadows the module (Task 4).
- **The plugin mirrors `inference.nf`, not `run_pydock.py`.** The pyDock step
  keeps generating its own `config.yaml` in the run folder and looping over every
  chunk (spec §4); the staging directory goes in the run folder too (Task 5).
- **Block ids never change.** `tcoarse_pipeline`, `tcoarse_predictor_tcoarse`,
  `tcoarse_predictor_esmc`, `tcoarse_predictor_bimodal` and every port id stay
  as they are: saved flows and `Immunoinformatics/Flows/TcoaRse_Pipeline.flow`
  resolve blocks by id. Display names and module filenames do change.
- **Config variable ids never change** either (`tcoarse_model`,
  `tcoarse_esmc_model`, `tcoarse_bimodal_model`, `tcoarse_potential_dir`):
  Horus stores the saved settings under those ids, and renaming one silently
  blanks the user's configured path. Names, descriptions and defaults change.
- **Chain map:** `D:E:C:A:B`, in the order TCR α, TCR β, peptide, MHC,
  β2-microglobulin, **passed through unchanged**. At `ae599e4` both
  `contact_maps.py` (`cm[3]`→MHC, `cm[4]`→β2m) and `energetic_scorer.py`
  (same) parse that order. No conversion anywhere.
- **Default potential:** `pretrained_models/potentials/pot_7` — the only one
  `ae599e4` ships.
- **Default models:** `str,seq,bi`. Default analyses: all three off.
- **Default quality metric:** `ipsae_d0chn`, passed only when `--quality` is on.
- **No placeholder tables:** every argument of `generate_final_output.py` but
  `-metadata`, `-o` and one prediction file is optional, so a skipped step means
  an omitted flag (spec §4).
- **Test command** (the env that provides HorusAPI):
  `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`

## Review Focus

Five things the spec implies, that no task's happy path exercises, and that
would bite a user. Each has a test in the task that owns the code.

1. **A plain PDB folder with `--quality` on.** `process_folder.py` needs the AF3
   confidence JSONs, which a PDB folder has none of; without a guard the run
   dies deep inside a worker. → Task 8, shell guard with a readable message.
2. **`--models seq` alone.** No merged energies and no structural predictions
   exist; the exporter must be called with those flags omitted, not with empty
   files, and must still write `tcoarse_predictions.csv`. → Tasks 6 and 7.
3. **An uploaded potential with no structure or bimodal classifier.** The
   threshold field must stay disabled (R7), and a potential alone must not
   silently change the sequence model's result. → Task 9, gating asserted on
   both the page and the block.
4. **A chain map with the wrong number of chains**, e.g. `D:E:C:A`. It would be
   passed through and silently mis-score every TCR–MHC contact. → Task 3,
   `checked_chain_map` raises.
5. **Embeddings supplied together with `--models str`.** The embeddings are
   irrelevant to the structure model; the run must not stage or demand them. →
   Task 9, asserted on the launched command and its uploads.

---

### Task 1: One command builder per step

Pure refactor, no behaviour change: the six blocks that build their command
inline move it into `tcoarse_steps.py`, which already holds the other nine.
Every later task then edits one builder. The new builders already carry the
`seq`/`bi` names Task 2 gives the blocks, so nothing is renamed twice.

**Files:**
- Modify: `Immunoinformatics/Include/tcoarse_steps.py`
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/QualityMetrics.py`,
  `QualityTier.py`, `Similarities.py`, `Embeddings.py`, `PredictorESMC.py`,
  `PredictorBimodal.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Consumes: `tcoarse_utils.python_exec`, `script_path`, `src_dir`,
  `af3_training_csv`, `af3_training_pdbs`, `quality_model`, `esmc_model`,
  `bimodal_model` (unchanged).
- Produces, all in `tcoarse_steps.py`, all returning the command string:
  ```python
  def quality_metrics_command(block, af3_dir: str, metrics_csv: str, threshold: int,
                              workers: int, seed_workers: int, fast: bool, verbose: bool) -> str
  def quality_tier_command(block, metrics_csv: str, quality_csv: str, model: str,
                           thresholds: typing.Optional[str] = None) -> str
  def similarities_command(block, metadata_csv: str, pdb_dir: str, sim_seq_csv: str,
                           sim_str_csv: str, workers: int) -> str
  def embeddings_command(block, metadata_csv: str, embeddings_h5: str, device: str,
                         normalized: bool, no_compile: bool,
                         batch_size: typing.Optional[int] = None) -> str
  def predictor_seq_command(block, metadata_csv: str, embeddings_h5: str,
                            predictions: str, model: str) -> str
  def predictor_bi_command(block, merged_csv: str, embeddings_h5: str,
                           predictions: str, model: str) -> str
  ```

- [ ] **Step 1: Run the suite and record the six command lines**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS. Keep the asserted command strings of
`test_quality_metrics_command`, `test_quality_tier_does_not_overwrite_the_metrics`,
`test_similarities`, `test_embeddings_on_gpu`, `test_embeddings_on_cpu`,
`test_predictor_esmc`, `test_predictor_bimodal` — they are the contract this
task must not change.

- [ ] **Step 2: Add the six builders to `tcoarse_steps.py`**

Move the f-string of each block verbatim, parameterising exactly what the block
passed. Keep `shlex.quote` on every configured path.

- [ ] **Step 3: Call them from the six blocks**

Each block's action keeps its variable reading and its staging and ends in one
call to its builder.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS, with no test edited.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics/Include Tests
git commit -m "refactor: build every TCoaRse command in tcoarse_steps"
```

---

### Task 2: Match the renamed scripts, models and potentials

`ae599e4` renamed the three predictors and their JSONs, moved the potentials
under `potentials/pot_7`, renamed the similarity reference CSV, and changed three
command lines. Five blocks are broken against it today.

**Files:**
- Modify: `Immunoinformatics/Include/tcoarse_steps.py`,
  `Immunoinformatics/Include/tcoarse_utils.py`,
  `Immunoinformatics/Include/Configs/tcoarseConfig.py`
- Rename: `Blocks/TCoaRse/PredictorTCoaRse.py` → `PredictorStr.py`,
  `PredictorESMC.py` → `PredictorSeq.py`, `PredictorBimodal.py` → `PredictorBi.py`
  (`git mv`; exported variables become `predictorStrBlock`, `predictorSeqBlock`,
  `predictorBiBlock`; block **ids** unchanged)
- Modify: `Immunoinformatics/Immunoinformatics.py`, `devtools/generate_tcoarse_flow.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces: `predictor_str_command(block, merged_csv, predictions, model)`
  replaces `predictor_tcoarse_command`;
  `potential_dir(block, name: typing.Optional[str] = None) -> str` in
  `tcoarse_utils.py` — `name` is a `pot_*` folder name or an absolute path,
  `None` means the configured default, itself
  `<root>/pretrained_models/potentials/pot_7`;
  `energetic_scorer_command(..., potential: str, ...)` gains the resolved
  potential and no longer takes `not_experimental` (removed in Task 3).

- [ ] **Step 1: Write the failing tests**

```python
def test_predictors_run_the_renamed_scripts():
    for module_name, script, model_file in [
        ("PredictorStr", "predictor_tcoarse_str.py", "tcoarse_str.json"),
        ("PredictorSeq", "predictor_tcoarse_seq.py", "tcoarse_seq.json"),
        ("PredictorBi", "predictor_tcoarse_bi.py", "tcoarse_bi.json"),
    ]:
        command = _run_predictor(module_name)          # existing per-predictor helpers
        assert f"/opt/tcoarse/scripts/{script}" in command
        assert f"/opt/tcoarse/pretrained_models/{model_file}" in command

def test_energetic_scorer_defaults_to_pot_7():
    command = _run_energetic_scorer()
    assert "-pot /opt/tcoarse/pretrained_models/potentials/pot_7" in command

def test_merge_energies_uses_the_current_flags():
    command = _run_merge_energies()
    assert " -pydock " in command and " -out " in command
    assert " -tar " not in command and " -o " not in command

def test_similarities_uses_the_current_flags():
    command = _run_similarities()
    for flag in ("-pdb_info", "-pdb_dir", "-out_seq", "-out_str", "-workers"):
        assert flag in command
    for gone in ("-post ", "-post_pdb", "-o_seq", "-o_str", "-n_jobs"):
        assert gone not in command

def test_quality_metrics_passes_the_ipsae_script():
    command = _run_quality_metrics()
    assert "--ipsae-script /opt/tcoarse/src/ipsae.py" in command
    assert "--ipsae-scripts-dir" not in command

def test_the_similarity_reference_defaults_to_the_current_csv():
    command = _run_similarities()
    assert "-pre /opt/tcoarse/data/metadata_af3_training_tcrpmhc.csv" in command
    assert "-pre_pdb /opt/tcoarse/data/pdbs" in command
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "renamed or pot_7 or current_flags or ipsae" -vv`
Expected: FAIL — old script names, `-tar`, `-o`, `-post`, `--ipsae-scripts-dir`.

- [ ] **Step 3: Rename and re-flag**

In `tcoarseConfig.py`, keep the ids and update the descriptions and defaults to
`tcoarse_str.json`, `tcoarse_seq.json`, `tcoarse_bi.json`,
`pretrained_models/potentials` and
`data/metadata_af3_training_tcrpmhc.csv`; in `tcoarse_utils.py` point
`tcoarse_model`, `esmc_model`, `bimodal_model`, `potential_dir` and
`af3_training_csv` at them. `af3_training_pdbs` keeps its `data/pdbs` default,
which `ae599e4` ships alongside the `data/pdbs_merged` the script actually
reads. `git mv` the three
predictor modules, rename their exported variables, and update
`Immunoinformatics.py` and the generator's `LAYOUT`/`CONNECTIONS` to match.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A Immunoinformatics devtools Tests
git commit -m "fix: call the scripts, models and flags of TCoaRse ae599e4"
```

---

### Task 3: Delete the chain-map conversion, and `-notexp` with it

At `ae599e4` both scripts parse `TCRA:TCRB:PEPTIDE:MHC:B2M` — the spec's order —
and neither takes `-notexp`. The conversion the plugin does today is therefore
not merely asymmetric, it is wrong in both directions: it must go, and the user's
map must reach both scripts untouched.

**Files:**
- Modify: `Immunoinformatics/Include/tcoarse_steps.py` (replace
  `scorer_chain_map`), `Blocks/TCoaRse/ContactMaps.py`, `EnergeticScorer.py`,
  `TCoaRsePipeline.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces: `checked_chain_map(chain_map: str) -> str` — returns the map
  unchanged, raising
  `Exception("The chain map must have five chains (tcra:tcrb:peptide:mhc:b2m), got '…'.")`
  on any length but five. It exists for that check alone, so that a malformed
  map is caught in Horus rather than mis-scoring a whole run.
  `scorer_chain_map` is deleted;
  `contact_maps_command` and `energetic_scorer_command` lose their
  `not_experimental` parameter, and `chain_map_variable`'s default becomes
  `D:E:C:A:B` in every block that has one. `not_experimental_variable` is
  deleted from `ContactMaps.py`, `EnergeticScorer.py` and `TCoaRsePipeline.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_chain_map_is_passed_through_unchanged():
    steps = importlib.import_module("tcoarse_steps")
    assert steps.checked_chain_map("D:E:C:A:B") == "D:E:C:A:B"

def test_a_short_chain_map_is_refused():
    steps = importlib.import_module("tcoarse_steps")
    with pytest.raises(Exception, match="five chains"):
        steps.checked_chain_map("D:E:C:A")

def test_both_steps_get_the_users_map():
    command = _run_pipeline(variables={"chain_map": "D:E:C:A:B"})
    assert "-cm D:E:C:A:B" in command and "-chains D:E:C:A:B" in command
    assert "D:E:C:B:A" not in command
    assert "-notexp" not in command
```

Replace `test_pipeline_converts_the_chain_map_for_the_scorer`, which asserts the
old asymmetric conversion.

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "chain_map or notexp" -vv`
Expected: FAIL — `checked_chain_map` does not exist.

- [ ] **Step 3: Delete the conversion and the switch**

Also replace `test_pipeline_converts_the_chain_map_for_the_scorer` and drop the
long docstring on `scorer_chain_map` explaining a difference that no longer
exists.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "fix: one chain-map convention, converted for both scripts"
```

---

### Task 4: ESMC weights, through a `config.py` shim

`emb_generator.py` reads `ESMC_DIR` from `src/config.py` and takes no flag for
it. At `ae599e4` it points at `/gpfs/projects/bsc72/weights/ESMC-6B`, so a BSC
run needs nothing — but the repo's own docs say to "configure the path in
`src/config.py`", which a shared read-only checkout cannot do, and any other
machine needs another path. The config field is therefore optional and the shim
is written only when it is set. The scripts
reach their config with `sys.path.append(.../src)`, which appends *after*
`PYTHONPATH`, so a `config.py` earlier on the path shadows it. The shim
re-executes the real file and then overrides, so nothing else in it is lost.

**Files:**
- Modify: `Immunoinformatics/Include/Configs/tcoarseConfig.py` (add
  `tcoarse_esmc_weights`), `Immunoinformatics/Include/tcoarse_utils.py`
- Modify: `Blocks/TCoaRse/Embeddings.py`, `TCoaRsePipeline.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces, in `tcoarse_utils.py`:
  ```python
  def esmc_weights(block) -> typing.Optional[str]
  def write_config_shim(block) -> typing.Optional[str]
  ```
  `write_config_shim` writes `tcoarse_shim/config.py` in the run folder and
  returns `"tcoarse_shim"`, or `None` when nothing needs overriding. The file
  executes `<src>/config.py` in its own globals and then rebinds `ESMC_DIR`.
  `launch(...)` gains the export `PYTHONPATH=<shim>:$PYTHONPATH` and the shim
  folder is added to `upload`.

- [ ] **Step 1: Write the failing test**

```python
def test_the_embeddings_job_overrides_the_esmc_weights():
    block, module = _embeddings_block(config={**base_config(),
                                             "tcoarse_esmc_weights": "/gpfs/weights/ESMC-6B"})
    module.initial_embeddings(block)
    shim = os.path.join("tcoarse_shim", "config.py")
    assert os.path.exists(shim)
    text = open(shim, encoding="utf-8").read()
    assert "/opt/tcoarse/src/config.py" in text
    assert 'ESMC_DIR = "/gpfs/weights/ESMC-6B"' in text
    assert any(e.startswith("PYTHONPATH=") for e in block.launched["exports"])
    assert "tcoarse_shim" in block.uploads

def test_no_shim_without_an_override():
    block, module = _embeddings_block(config=base_config())
    module.initial_embeddings(block)
    assert not os.path.exists("tcoarse_shim")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k esmc -vv`
Expected: FAIL with "no attribute 'write_config_shim'".

- [ ] **Step 3: Write the shim and export it**

The generated module must keep working when the real `config.py` is absent
(a non-standard layout): guard the exec on `os.path.isfile`.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: configure the ESMC weights folder through a config shim"
```

---

### Task 5: Accept the three input formats

R1. `cp_models.py` at `ae599e4` detects local AF3, AlphaFold Server and a plain
PDB folder by itself, so nothing has to be selected — but an AF Server input is
first converted into the local layout under `--staging-dir`, which defaults to
`<TCoaRse installation>/af3_staging`. A shared GPFS installation is read-only
and shared between users, so the staging directory has to move into the run
folder.

**Files:**
- Modify: `Immunoinformatics/Include/tcoarse_steps.py` (`copy_models_command`,
  `quality_metrics_command`)
- Modify: `Blocks/TCoaRse/AF3Outputs.py` (variable text only),
  `CopyModels.py`, `QualityMetrics.py`, `TCoaRsePipeline.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces: `copy_models_command(block, af3_dir, pdb_dir, workers, staging_dir: str)`
  and `quality_metrics_command(..., staging_dir: str)`, both passing
  `--staging-dir`. The caller passes `f"{prefix}_af3_staging"`, a name in the
  run folder, so the two steps of one run share the staged copy and nothing is
  written into the installation.

- [ ] **Step 1: Write the failing tests**

```python
def test_copy_models_stages_inside_the_run_folder():
    command = _run_copy_models()
    assert f"--staging-dir {BASENAME}_af3_staging" in command

def test_quality_metrics_stages_inside_the_run_folder():
    command = _run_quality_metrics()
    assert f"--staging-dir {BASENAME}_af3_staging" in command

def test_the_pipeline_stages_once_for_both_steps():
    command = _run_pipeline(variables={"quality": True})
    assert command.count(f"--staging-dir {BASENAME}_af3_staging") == 2
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k staging -vv`
Expected: FAIL — no `--staging-dir` is passed.

- [ ] **Step 3: Pass the staging directory, and say what the folder may hold**

`af3_folder_variable`'s description and the AF3 Outputs block's description name
the three accepted layouts, the PDB one spelled out as
`{tcr_id}_{model_number}.pdb`, the model number being the integer after the last
underscore.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: accept AF3, AF Server and PDB-folder inputs"
```

---

### Task 6: The Final Output step and its block

`generate_final_output.py` is new and is what produces `--outdir`, including
`tcoarse_predictions.csv`. Everything but `-metadata`, `-o` and at least one
prediction file is optional, and each output table is written only when its
input was given, so the builder's job is to omit the flags the run has nothing
for — exactly as `FINAL_OUTPUT` in `inference.nf` does.

**Files:**
- Modify: `Immunoinformatics/Include/tcoarse_steps.py`
- Create: `Immunoinformatics/Include/Blocks/TCoaRse/FinalOutput.py`
- Modify: `Immunoinformatics/Immunoinformatics.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces, in `tcoarse_steps.py`:
  ```python
  def final_output_command(block, *, metadata_csv: str, outdir: str,
                           merged_csv: typing.Optional[str] = None,
                           str_predictions: typing.Optional[str] = None,
                           seq_predictions: typing.Optional[str] = None,
                           bi_predictions: typing.Optional[str] = None,
                           quality_csv: typing.Optional[str] = None,
                           sim_seq_csv: typing.Optional[str] = None,
                           sim_str_csv: typing.Optional[str] = None,
                           consensus_csv: typing.Optional[str] = None,
                           adjust: bool = True,
                           metric: typing.Optional[str] = None) -> str
  ```
  `final_output_command` raises when `metric` is given without `quality_csv`
  (`generate_final_output.py` errors out on that) and when all three prediction
  arguments are `None` ("Provide at least one prediction file"). The block is
  `finalOutputBlock`, id `tcoarse_final_output`, category `TCoaRse`, inputs
  `metadata_csv`, `merged_csv`, `str_predictions`, `seq_predictions`,
  `bi_predictions` and the four optional CSVs — all but `metadata_csv` optional —
  output `final_dir` (folder) plus `predictions`
  (`<outdir>/tcoarse_predictions.csv`).

- [ ] **Step 1: Write the failing tests**

```python
def test_final_output_omits_the_optional_tables():
    command = _run_final_output()                      # nothing optional wired
    assert "-adj" in command
    for flag in ("-qm", "-pw", "-sim_seq", "-sim_str"):
        assert flag not in command

def test_final_output_passes_the_optional_tables_when_wired():
    command = _run_final_output(inputs={"quality_csv": "q.csv", "consensus_csv": "c.csv"})
    assert "-qm q.csv" in command and "-pw c.csv" in command

def test_a_metric_without_quality_is_refused():
    with pytest.raises(Exception, match="-qm"):
        _run_final_output(variables={"metric": "ipsae_d0chn"})

def test_an_absent_prediction_omits_its_flag():
    command = _run_final_output(inputs={"seq_predictions": "seq.csv"})   # str and bi unwired
    assert "-tcoarse_seq seq.csv" in command
    assert "-tcoarse_str" not in command and "-tcoarse_bi" not in command
    assert "-pydock" not in command

def test_no_predictions_at_all_is_refused():
    with pytest.raises(Exception, match="at least one prediction"):
        _run_final_output(inputs={})

def test_the_block_publishes_the_predictions_table():
    block, module = _final_output_block()
    module.initial_final_output(block)
    os.makedirs("final_results", exist_ok=True)
    touch(os.path.join("final_results", "tcoarse_predictions.csv"))
    module.final_final_output(block)
    assert block.outputs["predictions"].endswith("final_results/tcoarse_predictions.csv")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k final_output -vv`
Expected: FAIL — the module does not exist.

- [ ] **Step 3: Implement the builder and the block**

The block calls `show_results(block, predictions, "TCoaRse predictions")` in its
final action, as the predictor blocks do.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: add the TCoaRse Final Output step and block"
```

---

### Task 7: `--models` selects which predictors run

R5, the same gating `inference.nf`'s `workflow` block does. The selection also
decides which *preprocessing* runs: the energy branch (contact maps, pyDock,
scorer, merge) only for `str`/`bi`, the embeddings only for `seq`/`bi`. Whatever
is skipped is omitted from the final output command, not faked.

**Files:**
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Consumes: every builder from Tasks 1–6.
- Produces, in `TCoaRsePipeline.py`:
  ```python
  models_variable = PluginVariable(id="models", name="Models", type=VariableTypes.STRING,
                                   defaultValue="str,seq,bi")
  def selected_models(block) -> typing.List[str]   # order str, seq, bi
  ```
  `selected_models` reads the setup page first (`_setting`), accepts a
  comma-separated string or a list, lowercases and strips, and raises
  `Exception("Unknown model 'x'. Choose any of str, seq, bi.")`; an empty
  selection raises too.

- [ ] **Step 1: Write the failing tests**

```python
def test_only_the_sequence_model_skips_the_energy_branch():
    command = _run_pipeline(variables={"models": "seq"})
    assert "predictor_tcoarse_seq.py" in command
    for absent in ("contact_maps.py", "energetic_scorer.py", "merge_energies.py",
                   "01_make_manifest.py", "predictor_tcoarse_str.py", "predictor_tcoarse_bi.py"):
        assert absent not in command
    assert "-tcoarse_seq" in command
    assert "-tcoarse_str" not in command and "-tcoarse_bi" not in command
    assert "-pydock" not in command

def test_only_the_structure_model_skips_the_embeddings():
    command = _run_pipeline(variables={"models": "str"})
    assert "emb_generator.py" not in command
    assert "predictor_tcoarse_str.py" in command

def test_the_default_runs_the_three_models():
    command = _run_pipeline()
    for script in ("predictor_tcoarse_str.py", "predictor_tcoarse_seq.py", "predictor_tcoarse_bi.py"):
        assert script in command

def test_an_unknown_model_is_refused():
    with pytest.raises(Exception, match="Unknown model"):
        _run_pipeline(variables={"models": "str,bimodal"})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "models or energy_branch" -vv`
Expected: FAIL — the pipeline always runs the eight steps.

- [ ] **Step 3: Build the step list from the selection**

Keep the `_step()` banner and the `<prefix>_pipeline_status.tsv` line per step,
and take `total` from the steps actually in the list.

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: run only the TCoaRse models the user selected"
```

---

### Task 8: The three optional analyses

R4. Quality, similarity and consensus, each a checkbox, all off by default.
Quality additionally needs the AF3 confidence files, which the PDB-folder input
of R1 does not have.

**Files:**
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py`
- Modify: `Immunoinformatics/Include/tcoarse_steps.py` (the guard helper)
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces:
  ```python
  quality_variable = PluginVariable(id="quality", type=VariableTypes.BOOLEAN, defaultValue=False)
  similarity_variable = PluginVariable(id="similarity", type=VariableTypes.BOOLEAN, defaultValue=False)
  consensus_variable = PluginVariable(id="consensus", type=VariableTypes.BOOLEAN, defaultValue=False)
  def confidence_guard(af3_dir: str) -> str   # in tcoarse_steps.py
  ```
  `confidence_guard` returns a `sh` snippet that runs
  `find <af3_dir> -name '*confidences*.json' -print -quit` and, finding nothing,
  prints
  `"--quality needs the AlphaFold3 confidence files; '<dir>' holds none (a plain PDB folder cannot be assessed)."`
  and exits 1. It is prepended to the quality step only.
- The analyses' outputs feed Task 6's optional arguments: `-qm` the quality CSV,
  `-sim_seq`/`-sim_str` the similarity tables, `-pw` the consensus table.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_analyses_are_off_by_default():
    command = _run_pipeline()
    for absent in ("process_folder.py", "quality_tier.py", "similarities_af3.py", "pw_sim.py"):
        assert absent not in command

def test_each_analysis_adds_its_steps():
    command = _run_pipeline(variables={"quality": True, "similarity": True, "consensus": True})
    for script in ("process_folder.py", "quality_tier.py", "similarities_af3.py", "pw_sim.py"):
        assert script in command
    assert "-qm " in command and "-sim_seq " in command and "-pw " in command

def test_quality_checks_for_the_confidence_files():
    command = _run_pipeline(variables={"quality": True})
    assert "confidences" in command and "cannot be assessed" in command
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "analys or quality_checks" -vv`
Expected: FAIL.

- [ ] **Step 3: Wire the analyses and the guard**

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: make the three TCoaRse analyses optional"
```

---

### Task 9: Bring your own embeddings, classifiers and potential

R6 and R7. Each override is independent; anything not given falls back to the
configuration, and then to the installation's default. The threshold follows
R7 exactly.

**Files:**
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py`
- Modify: `Immunoinformatics/Include/tcoarse_utils.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces, in `TCoaRsePipeline.py`:
  ```python
  embeddings_h5_variable  = PluginVariable(id="embeddings_h5",  type=VariableTypes.FILE, allowedValues=["h5"])
  str_model_variable      = PluginVariable(id="str_model",      type=VariableTypes.FILE, allowedValues=["json"])
  seq_model_variable      = PluginVariable(id="seq_model",      type=VariableTypes.FILE, allowedValues=["json"])
  bi_model_variable       = PluginVariable(id="bi_model",       type=VariableTypes.FILE, allowedValues=["json"])
  potential_variable      = PluginVariable(id="potential",      type=VariableTypes.FOLDER)
  def threshold_is_editable(block) -> bool
  ```
  `potential` is a folder holding `tcr_p_potential.csv`,
  `tcr_mhc_potential.csv` and `p_mhc_potential.csv`, like
  `inference.nf`'s `--potential`; `ae599e4` ships only `pot_7`, so there is
  nothing to pick from a list.
  `threshold_is_editable` is true only when a potential is given **and** a
  structure or bimodal classifier is given; otherwise the step passes `-t 7`
  whatever the field holds. `model_variable` (`id="model"`) is kept as a
  deprecated alias of `str_model` so saved flows keep working: `str_model`
  wins when both are set.
- The supplied `.h5` and `.json` files go through `stage()`, so they are
  uploaded with the job; `potential` is resolved with
  `potential_dir(block, name)` and read in place, like the AF3 folder.

- [ ] **Step 1: Write the failing tests**

```python
def test_supplied_embeddings_replace_the_generation_step():
    command = _run_pipeline(variables={"embeddings_h5": "/data/mine.h5", "models": "seq"})
    assert "emb_generator.py" not in command
    assert "mine.h5" in command

def test_embeddings_are_not_staged_for_the_structure_model_alone():
    block = _pipeline_block(variables={"embeddings_h5": "/data/mine.h5", "models": "str"})
    _run(block)
    assert "mine.h5" not in block.command
    assert "mine.h5" not in " ".join(block.uploads)

def test_each_classifier_override_is_independent():
    command = _run_pipeline(variables={"seq_model": "/data/seq.json"})
    assert "seq.json" in command
    assert "/opt/tcoarse/pretrained_models/tcoarse_str.json" in command
    assert "/opt/tcoarse/pretrained_models/tcoarse_bi.json" in command

def test_the_default_potential_is_pot_7():
    assert "-pot /opt/tcoarse/pretrained_models/potentials/pot_7" in _run_pipeline()

def test_a_supplied_potential_reaches_the_scorer():
    command = _run_pipeline(variables={"potential": "/data/pot_x"})
    assert "-pot /data/pot_x" in command

def test_the_threshold_needs_a_potential_and_a_structural_classifier():
    mine = "/data/pot_x"
    assert "-t 9" not in _run_pipeline(variables={"energy_threshold": 9})
    assert "-t 9" not in _run_pipeline(variables={"energy_threshold": 9, "potential": mine})
    assert "-t 9" not in _run_pipeline(variables={"energy_threshold": 9, "seq_model": "/data/seq.json",
                                                  "potential": mine})
    assert "-t 9" in _run_pipeline(variables={"energy_threshold": 9, "potential": mine,
                                              "str_model": "/data/str.json"})
    assert "-t 9" in _run_pipeline(variables={"energy_threshold": 9, "potential": mine,
                                              "bi_model": "/data/bi.json"})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "supplied or classifier or potential or threshold" -vv`
Expected: FAIL.

- [ ] **Step 3: Implement the overrides and the gate**

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: accept user embeddings, classifiers and potential"
```

---

### Task 10: Results folders and the predictions table

R8. `--outdir` holds the deliverables and its `tcoarse_predictions.csv` opens in
the results page; `--results_dir` holds the intermediates and can be deleted on
request.

**Files:**
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Produces:
  ```python
  outdir_variable       = PluginVariable(id="outdir",        type=VariableTypes.STRING, defaultValue="final_results")
  results_dir_variable  = PluginVariable(id="results_dir",   type=VariableTypes.STRING, defaultValue="results")
  clean_variable        = PluginVariable(id="clean_results", type=VariableTypes.BOOLEAN, defaultValue=False)
  final_dir_output      = PluginVariable(id="final_dir",     type=VariableTypes.FOLDER)
  ```
  Both folders are relative to the run folder, which is what gets downloaded;
  the existing `predictions` output becomes `<outdir>/tcoarse_predictions.csv`
  and `final_dir` is declared and published. With `clean_results`, the script
  ends in `rm -rf <results_dir>` **after** the final output step and only then.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_final_output_goes_to_the_outdir():
    command = _run_pipeline(variables={"outdir": "final_results"})
    assert "-o final_results" in command

def test_the_predictions_output_is_the_exported_table():
    block, module = _pipeline(variables={"outdir": "final_results"})
    module.initial_tcoarse_pipeline(block)
    os.makedirs("final_results", exist_ok=True)
    touch(os.path.join("final_results", "tcoarse_predictions.csv"))
    module.final_tcoarse_pipeline(block)
    assert block.outputs["predictions"].endswith("final_results/tcoarse_predictions.csv")

def test_the_intermediates_are_removed_last_and_only_on_request():
    assert "rm -rf" not in _run_pipeline().split("generate_final_output.py")[0]
    command = _run_pipeline(variables={"clean_results": True, "results_dir": "results"})
    assert command.index("generate_final_output.py") < command.index("rm -rf results")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k "outdir or intermediates or exported_table" -vv`
Expected: FAIL.

- [ ] **Step 3: Implement the folders, the output and the cleanup**

- [ ] **Step 4: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Immunoinformatics Tests
git commit -m "feat: publish final_results and show the predictions table"
```

---

### Task 11: The setup page

The form the user actually drives: the checkboxes of R4, the model selection of
R5, the uploads of R6, the gating of R7, and the field R3 removes.

**Files:**
- Modify: `src/SetupTCoaRse/types.ts`, `src/SetupTCoaRse/pages/Setup.TCoaRse.tsx`
- Modify: `Immunoinformatics/Include/Pages/setup_tcoarse.py`
- Build: `Immunoinformatics/Pages/assets/*` (via `npm run build`)
- Test: `Tests/test_tcoarse_blocks.py` (the endpoint), manual for the form

**Interfaces:**
- Consumes: every block variable id of Tasks 7–10 — `models`, `quality`,
  `similarity`, `consensus`, `embeddings_h5`, `str_model`, `seq_model`,
  `bi_model`, `potential`, `energy_threshold`, `outdir`, `results_dir`,
  `clean_results`, `chain_map`. `TCoaRseSettings` gains one key per id and
  drops `not_experimental`; the block reads them through `_setting()` as it
  already does.
- Produces: an upload endpoint for the small files, alongside the existing
  `upload_af3` one:
  ```python
  def _store_asset(kind: str, filename: str, payload: bytes, flow_path: str) -> str
  def upload_asset()            # POST: kind in {"embeddings","str_model","seq_model","bi_model","potential"}
  upload_asset_endpoint = PluginEndpoint(url="/tcoarse/upload_asset", methods=["POST"], function=upload_asset)
  ```
  `_store_asset` reuses `_is_within`, `_safe_extract_zip` and
  `_safe_extract_tar`, raises on an unknown `kind` and on an extension that does
  not match it (`.h5`, `.json`, an archive for `potential`), caps `.h5` at
  `MAX_ARCHIVE_BYTES` and the rest at 32 MB, writes into
  `<flow>/tcoarse_assets/<kind>/` and returns the stored path.

- [ ] **Step 1: Write the failing endpoint tests**

```python
def test_the_asset_endpoint_refuses_the_wrong_extension():
    with pytest.raises(ValueError, match="json"):
        setup_tcoarse._store_asset("str_model", "model.pkl", b"", flow_path=os.getcwd())

def test_the_asset_endpoint_refuses_an_unknown_kind():
    with pytest.raises(ValueError, match="kind"):
        setup_tcoarse._store_asset("weights", "x.json", b"{}", flow_path=os.getcwd())

def test_a_stored_asset_lands_under_the_flow_folder():
    path = setup_tcoarse._store_asset("seq_model", "m.json", b"{}", flow_path=os.getcwd())
    assert path.startswith(os.path.join(os.getcwd(), "tcoarse_assets", "seq_model"))
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k asset -vv`
Expected: FAIL — `_store_asset` does not exist.

- [ ] **Step 3: Implement `_store_asset` and the endpoint**

- [ ] **Step 4: Update the form**

Remove the *Predicted structures* switch (R3) and set the chain map default to
`D:E:C:A:B` with the order spelled out in its hint. Add: a *Models* group of
three checkboxes (`str`, `seq`, `bi`, at least one required, saved as the
comma-separated string Task 7 parses); an *Analyses* group of three checkboxes;
an *Overrides* section with one upload each for the embeddings, the three
classifiers and a potential (an archive of the folder's three
`*_potential.csv`), each falling back to the installation's default when empty;
and the *Contact threshold*, `disabled` unless R7's condition holds, with the
reason shown under it.

- [ ] **Step 5: Build and check the page**

```bash
npm run build
```
Expected: a built `Immunoinformatics/Pages/assets/tcoarse-*.js`; then open the
block's *Setup TCoaRse* in Horus and confirm the threshold enables only with a
potential plus a structure or bimodal classifier.

- [ ] **Step 6: Commit**

```bash
git add src Immunoinformatics Tests
git commit -m "feat: drive models, analyses and overrides from the setup page"
```

---

### Task 12: Rename, re-wire the preset, trim the docs

R9, and the preset must match the ids and ports the earlier tasks changed.

**Files:**
- Modify: `Immunoinformatics/Include/Blocks/TCoaRse/TCoaRsePipeline.py` (name)
- Modify: `devtools/generate_tcoarse_flow.py`
- Regenerate: `Immunoinformatics/Flows/TcoaRse_Pipeline.flow`
- Modify: `docs/TCoaRse.md`, `README.md`
- Test: `Tests/test_tcoarse_blocks.py`

**Interfaces:**
- Consumes: the renamed modules of Task 2 and the `tcoarse_final_output` block
  of Task 6, which joins the preset downstream of the three predictors.
- Produces: nothing new. `tcoarsePipelineBlock.name` becomes `"TCoaRse"`; the
  three predictors become `"TCoaRse Str"`, `"TCoaRse Seq"`, `"TCoaRse Bi"`;
  every id stays.

- [ ] **Step 1: Write the failing test**

```python
def test_the_block_is_called_tcoarse_and_keeps_its_id():
    module = block_module("TCoaRsePipeline")
    assert module.tcoarsePipelineBlock.name == "TCoaRse"
    assert module.tcoarsePipelineBlock.id == "tcoarse_pipeline"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `~/micromamba/envs/horus/bin/python -m pytest Tests/test_tcoarse_blocks.py -k called_tcoarse -vv`
Expected: FAIL — the name is still "TCoaRse Pipeline".

- [ ] **Step 3: Rename and regenerate the preset**

```bash
~/micromamba/envs/horus/bin/python devtools/generate_tcoarse_flow.py
```

- [ ] **Step 4: Rewrite the documentation**

`docs/TCoaRse.md` keeps requirements, configuration, the flow picture and
troubleshooting, and replaces §5's block-by-block reference and §7's
pipeline-difference list with a pointer to
[Alexasparis/TCoaRse](https://github.com/Alexasparis/TCoaRse)'s
`docs/inference.md` for what each step does and what its outputs mean. The
README's TCoaRse section drops the "port of `tcoarse_prediction.nf`" framing and
names what the blocks now target: `inference.nf` at `ae599e4`.

- [ ] **Step 5: Run the suite**

Run: `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "docs: rename the block to TCoaRse and point at the repository"
```

---

## Execution: Gepeto writes the code

The implementer of each task is **BSC Gepeto** (`glm5.3-fp8` at
`https://gepeto.bsc.es/api/chat/completions`, key in `$GEPETO_API_KEY`, BSC
network needed). Claude drives it, applies what comes back, runs the tests and
reviews. Per task:

1. Claude sends the task's section of this plan, the Global Constraints, and
   the current contents of the files the task names.
2. Gepeto answers with `=== FILE: path ===` blocks (driver:
   `devtools/gepeto_agent.py`, streamed over SSE; rewrite it from this
   description if it is not there).
3. Claude writes the files, runs
   `~/micromamba/envs/horus/bin/python Tests/test_tcoarse_blocks.py`, and either
   commits or sends the failure back to Gepeto.
4. The task's own test steps are the gate: nothing is committed on a red suite.

Two consequences for sequencing. Gepeto is a reasoning model and takes minutes
per file, so tasks go one at a time rather than in parallel, and the tests —
which run in under a second with no TCoaRse dependency — are what makes that
affordable. And Task 11's React work is the one piece where the test suite does
not cover the output: that task ends in a build and a look at the page in Horus.

## Open decision, defaulted

**The 15 standalone blocks stay.** Tasks 2–6 repair them because every command
is shared with the TCoaRse block after Task 1, so keeping them costs little and
dropping them would break the flow preset and any saved flow. If they are not
wanted, Task 12 is where they would be removed instead.
