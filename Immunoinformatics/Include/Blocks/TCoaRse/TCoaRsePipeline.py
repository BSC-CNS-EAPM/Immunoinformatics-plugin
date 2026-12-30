"""
The whole TCoaRse pipeline as a single block.

The individual TCoaRse blocks stay in place and keep working on their own; this
block is the "run everything" shortcut, configured from the setup page instead
of by wiring a flow by hand. It covers the branch of the pipeline that ends in
the TCoaRse predictor:

    Copy Models -> Structure Metadata
                -> Contact Maps
                -> pyDock Energies
                -> Pairwise DockQ
    Contact Maps + Copy Models -> Energetic Scorer
    Energetic Scorer + Structure Metadata + pyDock -> Merge Energies
    Merge Energies -> TCoaRse Predictor

Every step is a shell command, so the eight of them are concatenated into a
single job script and submitted once. That keeps a cluster run to one SLURM job
and behaves the same locally, and it is the reason the steps have to be listed
here rather than reusing the blocks' own actions, which each submit a job of
their own.

Nothing is cleaned up between steps: every intermediate output stays in the run
folder, and each step appends a line to <prefix>_pipeline_status.tsv as it
completes, so a failed run shows exactly how far it got.
"""

import os
import re
import shlex
import shutil
import tempfile
import typing
from contextlib import ExitStack
from pathlib import Path

# The threshold pot_7 was fitted at, which inference.nf hardcodes
DEFAULT_ENERGY_THRESHOLD = 7

from slurm_utils import BSC_JOB_VARIABLES  # type: ignore

from HorusAPI import (
    CustomVariable,
    PluginVariable,
    SlurmBlock,
    VariableTypes,
)

from tcoarse_steps import (  # type: ignore
    AF3_STAGING_DIR,
    quality_metrics_command,
    quality_tier_command,
    similarities_command,
    FINAL_OUTPUT_DIR,
    embeddings_command,
    final_output_command,
    predictor_bi_command,
    predictor_seq_command,
    write_esmc_config,
    contact_maps_command,
    copy_models_command,
    energetic_scorer_command,
    merge_energies_command,
    pairwise_dockq_command,
    parse_pydock_modules,
    predictor_str_command,
    pydock_command,
    checked_chain_map,
    structure_metadata_command,
    write_pydock_config,
)

from tcoarse_utils import (  # type: ignore
    check_pdb_collisions,
    check_prediction_coverage,
    ensure_produced,
    finish,
    job_cpus,
    launch,
    output_prefix,
    pydock_sif,
    python_exec,
    show_results,
    bi_model,
    esmc_weights,
    quality_model,
    seq_model,
    str_model,
    tcoarse_root,
    variable_or,
)

from Pages.setup_tcoarse import ASSET_DIR_NAME, UPLOAD_DIR_NAME, setup_tcoarse_page  # type: ignore


# ==========================#
# Setup page
# ==========================#
setup_tcoarse_variable = CustomVariable(
    id="setup_tcoarse",
    name="Setup TCoaRse",
    description="Configure the TCoaRse pipeline",
    customPage=setup_tcoarse_page,
    showInCanvas=True,
    type=VariableTypes.ANY,  # type: ignore
)

# ==========================#
# Inputs
# ==========================#
af3_dir_variable = PluginVariable(
    id="af3_dir",
    name="AF3 outputs",
    description=(
        "Folder with the predicted structures, in any of the three layouts "
        "TCoaRse detects (local AlphaFold3, AlphaFold Server, or plain PDB "
        "files named <tcr_id>_<model_number>.pdb). Overrides the folder set "
        "in the setup page."
    ),
    type=VariableTypes.FOLDER,
)

# ==========================#
# Outputs
# ==========================#
final_dir_output = PluginVariable(
    id="final_dir",
    name="Results folder",
    description="Folder with every deliverable of the run.",
    type=VariableTypes.FOLDER,
)

predictions_output = PluginVariable(
    id="predictions",
    name="TCoaRse predictions",
    description=(
        "One row per TCR, with a score per model that was run, from "
        "final_results/."
    ),
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

merged_csv_output = PluginVariable(
    id="merged_csv",
    name="Merged features",
    description="Feature table the predictor was run on.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

dockq_csv_output = PluginVariable(
    id="dockq_csv",
    name="Pairwise DockQ",
    description="Pairwise DockQ of the models.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

metadata_csv_output = PluginVariable(
    id="metadata_csv",
    name="Metadata CSV",
    description="Metadata extracted from the structures.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

energies_csv_output = PluginVariable(
    id="energies_csv",
    name="TCoaRse energies",
    description="Coarse-grained energies of every model.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

pydock_tar_output = PluginVariable(
    id="pydock_tar",
    name="pyDock energies",
    description="Archive with the pyDock .ene files.",
    type=VariableTypes.FILE,
    allowedValues=["tar"],
)

pdb_dir_output = PluginVariable(
    id="pdb_dir",
    name="PDB models",
    description="Folder with the merged PDB models.",
    type=VariableTypes.FOLDER,
)

# ==========================#
# Other variables
# ==========================#
outdir_variable = PluginVariable(
    id="outdir",
    name="Results folder",
    description=(
        "Where the deliverables go, inside the flow folder: the predictions "
        "table and one CSV per analysis that ran."
    ),
    type=VariableTypes.STRING,
    defaultValue="final_results",
)

results_dir_variable = PluginVariable(
    id="results_dir",
    name="Intermediates folder",
    description=(
        "Where the intermediates go, inside the flow folder: the PDBs, the "
        "contact maps, the energies and the staged AlphaFold Server models. "
        "Nothing downstream reads them once the run has finished."
    ),
    type=VariableTypes.STRING,
    defaultValue="results",
)

clean_results_variable = PluginVariable(
    id="clean_results",
    name="Delete the intermediates",
    description=(
        "Remove the intermediates folder once the deliverables are written. "
        "Keep it off while a run is still being debugged: it is what a failed "
        "step leaves behind."
    ),
    type=VariableTypes.BOOLEAN,
    defaultValue=False,
)

open_results_variable = PluginVariable(
    id="open_results",
    name="Show results",
    description="Open the predictions table when the run finishes.",
    type=VariableTypes.BOOLEAN,
    defaultValue=True,
)

seq_model_variable = PluginVariable(
    id="seq_model",
    name="Sequence classifier",
    description=(
        "Overrides the sequence classifier for this run. Leave it empty to use "
        "the one the installation is configured with."
    ),
    type=VariableTypes.FILE,
    allowedValues=["json"],
    placeholder="Optional",
)

bi_model_variable = PluginVariable(
    id="bi_model",
    name="Bimodal classifier",
    description=(
        "Overrides the bimodal classifier for this run. Leave it empty to use "
        "the one the installation is configured with."
    ),
    type=VariableTypes.FILE,
    allowedValues=["json"],
    placeholder="Optional",
)

potential_variable = PluginVariable(
    id="potential",
    name="Statistical potentials",
    description=(
        "Overrides the potentials folder for this run. The folder is named "
        "after its contact threshold (pot_7 is the 7 A one), so supplying one "
        "is what makes the contact threshold below worth changing."
    ),
    type=VariableTypes.FOLDER,
    placeholder="Optional",
)

embeddings_h5_variable = PluginVariable(
    id="embeddings_h5",
    name="Embeddings",
    description=(
        "Embeddings computed earlier. Supplying them skips the ESMC step, "
        "which is the only one that wants a GPU."
    ),
    type=VariableTypes.FILE,
    allowedValues=["h5"],
    placeholder="Optional",
)

quality_variable = PluginVariable(
    id="quality",
    name="Structural quality assessment",
    description=(
        "Score every model with pDockQ, pDockQ2, ipSAE and the PAE based "
        "metrics, and assign it a quality tier. Needs the AlphaFold confidence "
        "files, so it cannot run on a plain folder of PDB files."
    ),
    type=VariableTypes.BOOLEAN,
    defaultValue=False,
)

quality_metric_variable = PluginVariable(
    id="quality_metric",
    name="Quality metric",
    description=(
        "The column of the quality table to combine the scores with, taking "
        "each TCR's best model."
    ),
    type=VariableTypes.STRING,
    defaultValue="ipsae_d0chn",
)

similarity_variable = PluginVariable(
    id="similarity",
    name="Similarity to the training complexes",
    description=(
        "Compare every model with the AF3 TCR-pMHC complexes the predictors "
        "were trained on, in sequence (TCRdist, Smith-Waterman, Levenshtein) "
        "and in structure (DockQ)."
    ),
    type=VariableTypes.BOOLEAN,
    defaultValue=False,
)

consensus_variable = PluginVariable(
    id="consensus",
    name="Replica consensus",
    description=(
        "Compare the models of each TCR with one another, to see how much the "
        "replicas agree."
    ),
    type=VariableTypes.BOOLEAN,
    defaultValue=False,
)

device_variable = PluginVariable(
    id="device",
    name="Embeddings device",
    description=(
        "Where to run the ESMC embeddings. 'cuda' needs the GPUs variable and "
        "an 'acc_*' partition; 'cpu' works and is slower."
    ),
    type=VariableTypes.STRING_LIST,
    allowedValues=["cuda", "cpu"],
    defaultValue="cuda",
)

models_variable = PluginVariable(
    id="models",
    name="Models",
    description=(
        "Which predictors to run: any combination of 'str' (structure), 'seq' "
        "(sequence) and 'bi' (bimodal), comma separated. 'bi' needs both "
        "branches; 'seq' alone skips the structural steps entirely, and 'str' "
        "alone skips the embeddings, the only step that wants a GPU."
    ),
    type=VariableTypes.STRING,
    defaultValue="str,seq,bi",
)

chain_map_variable = PluginVariable(
    id="chain_map",
    name="Chain map",
    description=(
        "Chain mapping, as both contact_maps.py and energetic_scorer.py "
        "read it: TCRa:TCRb:peptide:MHC:B2M."
    ),
    type=VariableTypes.STRING,
    defaultValue="D:E:C:A:B",
)

energy_threshold_variable = PluginVariable(
    id="energy_threshold",
    name="Contact threshold",
    description="Distance threshold of the energetic scorer, in angstrom.",
    type=VariableTypes.INTEGER,
    defaultValue=7,
)

io_workers_variable = PluginVariable(
    id="io_workers",
    name="IO workers",
    description="Workers reading the contact maps of the energetic scorer.",
    type=VariableTypes.INTEGER,
    defaultValue=8,
)

chunk_size_variable = PluginVariable(
    id="chunk_size",
    name="Complexes per chunk",
    description="Complexes scored by each pyDock chunk.",
    type=VariableTypes.INTEGER,
    defaultValue=5000,
)

pydock_modules_variable = PluginVariable(
    id="pydock_modules",
    name="pyDock modules",
    description="pyDock modules to run, one per line.",
    type=VariableTypes.TEXT_AREA,
    defaultValue="bindEy",
)

model_variable = PluginVariable(
    id="model",
    name="TCoaRse model",
    description="Overrides the model set in the TCoaRse configuration.",
    type=VariableTypes.FILE,
    allowedValues=["json"],
)


def _setup(block: SlurmBlock) -> dict:
    """
    The dictionary written by the setup page, empty when it was never opened.
    """
    setup = block.variables.get(setup_tcoarse_variable.id)

    return setup if isinstance(setup, dict) else {}


def _setting(
    block: SlurmBlock,
    key: str,
    variable: PluginVariable,
    default: typing.Any,
) -> typing.Any:
    """
    A pipeline setting, taken from the setup page when it set one.

    The block variables stay usable on their own so the block still works when
    the page was never opened, and so the flow can be driven from a script.
    """
    setup = _setup(block)

    value = setup.get(key)
    if value not in (None, ""):
        return value

    return variable_or(block, variable, default)


def _require_accepted_terms(block: SlurmBlock) -> None:
    """
    Refuse to run until the terms of use have been confirmed on the setup page.

    TCoaRse scores AlphaFold3 output, whose terms restrict commercial use, so
    the setup page asks the user to confirm that neither they nor their
    organisation is a commercial entity and that their use of that output
    complies with the applicable terms. Checking here as well as there is what
    makes the confirmation binding: the block can otherwise be run straight
    from the canvas, which never opens the page.
    """
    setup = _setup(block)

    if not (setup.get("accepted_non_commercial") and setup.get("accepted_af3_terms")):
        raise Exception(
            "The terms of use have not been confirmed. Open 'Setup TCoaRse' on "
            "the block, confirm both statements, and run the pipeline again."
        )


def _af3_dir(block: SlurmBlock) -> str:
    """
    The AF3 outputs folder, from the input socket or from the setup page.
    """
    af3_dir = block.inputs.get(af3_dir_variable.id) or _setup(block).get("af3_dir")

    if not af3_dir:
        raise Exception(
            "No AF3 outputs folder. Set one in the setup page or wire the "
            "'AF3 outputs' input."
        )

    # The example set is found on the machine running Horus, and the AF3 folder
    # is used in place by whichever machine runs the job, so it only exists for
    # runs on Local. The setup page only offers it then, but the remote can be
    # changed after the folder was chosen.
    from_page = not block.inputs.get(af3_dir_variable.id)
    if from_page and not block.remote.isLocal and (
        _setup(block).get("af3_source") in ("upload", "browse")
        or Path(os.path.abspath(af3_dir)).is_relative_to(Path.cwd() / UPLOAD_DIR_NAME)
    ):
        raise ValueError("The AF3 folder is local to Horus. Enter its path on the remote or select Local.")

    if from_page and _setup(block).get("af3_source") == "example" and not block.remote.isLocal:
        raise Exception(
            "The example set is on the machine running Horus, so it can only be "
            f"used for runs on Local, not on '{block.remote.name}'. Select Local "
            "as the block's remote, or choose an AF3 folder that exists on "
            f"'{block.remote.name}'."
        )

    return str(af3_dir)


def _require_confidence_files(block: SlurmBlock, af3_dir: str) -> None:
    """
    Refuse the quality analysis when the input carries no confidence files.

    inference.nf states this as "--quality requires --af3_dir": the metrics are
    read from the AlphaFold confidence JSONs, which a plain folder of PDB files
    does not have. The plugin takes one folder in any of the three layouts, so
    it looks for the files themselves -- *_confidences.json from a local run,
    *_full_data_*.json from an AlphaFold Server download.

    The check runs on the machine that will run the jobs, and only when the
    analysis was asked for.
    """
    found = block.remote.command(
        f"find {shlex.quote(af3_dir)} -maxdepth 3 "
        f"\\( -name '*confidences*.json' -o -name '*full_data*.json' \\) "
        f"-print -quit"
    )

    if not str(found).strip():
        raise Exception(
            f"The structural quality assessment needs the AlphaFold confidence "
            f"files, and none were found in '{af3_dir}'. A folder of PDB files "
            f"has none: turn the assessment off, or point the pipeline at the "
            f"AlphaFold output folder."
        )


def _checked_threshold(
    block: SlurmBlock,
    potential: typing.Optional[str],
    own_str_model: typing.Optional[str],
    own_bi_model: typing.Optional[str],
    models: typing.Set[str],
) -> int:
    """
    The contact threshold, refused unless changing it means something.

    The potentials are named after the threshold they were fitted at -- pot_7
    is the 7 A one -- and inference.nf hardcodes `-t 7` to match the pot_7 it
    ships. So the threshold is not free: it describes the potential. Changing
    it requires an override for each selected classifier that reads the
    shared contact features. A sequence classifier reads no contacts.
    """
    threshold = int(_setting(
        block, "energy_threshold", energy_threshold_variable, 7
    ))

    if threshold == DEFAULT_ENERGY_THRESHOLD:
        return threshold

    if not potential:
        raise Exception(
            f"The contact threshold is {threshold} and no potentials folder "
            f"was supplied. The potentials are fitted at one threshold and "
            f"named after it, so supply the matching folder, or leave the "
            f"threshold at {DEFAULT_ENERGY_THRESHOLD}."
        )

    contact_models = models & {"str", "bi"}
    if not contact_models:
        raise ValueError("A custom threshold requires a structure or bimodal classifier.")
    overrides = {"str": own_str_model, "bi": own_bi_model}
    missing = sorted(name for name in contact_models if not overrides[name])
    if missing:
        raise ValueError(
            f"The contact threshold is {threshold}. Supply a matching classifier "
            f"for each selected contact model (missing: {', '.join(missing)}), "
            "or restore the default threshold."
        )

    return threshold


def _models(block: SlurmBlock) -> typing.Set[str]:
    """
    The predictors to run, as inference.nf validates them.
    """
    # Only an absent setting means an old flow using the default. The page
    # stores an explicit empty string when the last predictor is unchecked.
    raw = _setup(block).get("models", block.variables.get(models_variable.id, "str,seq,bi"))
    raw = str(raw or "")
    models = {name.strip() for name in raw.split(",") if name.strip()}

    unknown = sorted(models - {"str", "seq", "bi"})
    if unknown:
        raise Exception(
            f"Invalid models '{raw}': {', '.join(unknown)}. Use str, seq, bi "
            f"or a comma-separated combination of them."
        )

    if not models:
        raise ValueError(
            "Select at least one model to run: str, seq, bi or a "
            "comma-separated combination of them."
        )

    return models


def _write_pydock_config(block: SlurmBlock, pdb_dir: str) -> str:
    """
    Write the pyDock config.yaml in the run folder and return its name.
    """
    return write_pydock_config(
        pdb_dir,
        pydock_sif(block),
        parse_pydock_modules(
            _setting(block, "pydock_modules", pydock_modules_variable, "bindEy")
        ),
        int(_setting(block, "chunk_size", chunk_size_variable, 5000)),
    )


def _step(
    number: int,
    total: int,
    name: str,
    body: str,
    status_file: str,
    produces: typing.Optional[typing.Sequence[str]] = None,
) -> str:
    """
    Wrap a step of the pipeline with its banner and its status line.

    The script runs under `set -e`, so it stops at the first failing step and
    the banner right above the error names it. The status file is what is left
    behind afterwards: it lists the steps that did complete, which is the same
    information once the console has scrolled away.

    `set -e` only catches a step that reports its failure. Some of TCoaRse's
    scripts do not: job 50790688 (2026-12-29) lost every seed of Quality
    Metrics to a broken interpreter, and `process_folder.py`, which catches
    each seed's error and carries on, still exited 0 with no CSV written. The
    step wrote "3/15 Quality Metrics OK" and the pipeline went on to die two
    lines later inside Quality Tier, on a `FileNotFoundError` that named the
    missing file but not the reason. So where a step's product is a single
    known file, it is checked here: an absent or empty file fails the step
    that was supposed to write it, under the banner that names it.
    """
    guards = [
        # || with an explicit exit, because `set -e` does not apply inside a
        # condition. POSIX sh: the job's script has no bashisms.
        f"test -s {shlex.quote(path)} || {{ "
        f'echo "[{number}/{total}] {name}: produced no {path}" >&2; '
        f"exit 1; }}"
        for path in (produces or [])
    ]

    return "\n".join(
        [
            f'echo ""',
            f'echo "########## [{number}/{total}] {name} ##########"',
            # A local rerun shares its working folder with earlier attempts.
            # Only invalidate files owned by this step, before calling it.
            *(f"rm -f -- {shlex.quote(path)}" for path in (produces or [])),
            body,
        ]
        + guards
        + [
            f'echo "{number}/{total}\t{name}\tOK" >> {status_file}',
            f'echo "[{number}/{total}] {name}: done"',
        ]
    )


def _output_folders(block: SlurmBlock, af3_dir: str) -> typing.Tuple[str, str]:
    """Keep shell paths relative to the run and separate from user inputs."""
    outdir = str(_setting(block, "outdir", outdir_variable, FINAL_OUTPUT_DIR))
    results = str(_setting(block, "results_dir", results_dir_variable, "results"))
    reserved = {
        ASSET_DIR_NAME, UPLOAD_DIR_NAME, "tcoarse_config",
        "pydock_output", "pydock_staging", "tmp_download",
    }
    for folder in (outdir, results):
        # The command builders also use these names inside shell fragments.
        parts = folder.split("/")
        if parts[0] in reserved or not all(
            re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part) for part in parts
        ):
            raise ValueError(
                f"Invalid output folder {folder!r}. Use a relative run subfolder "
                "with letters, digits, underscores, dots or hyphens."
            )
        path = Path(folder)
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError(f"Output folder {folder!r} cannot contain symbolic links.")
        if block.remote.isLocal:
            source = Path(af3_dir).resolve()
            target = path.resolve()
            if source.is_relative_to(target) or target.is_relative_to(source):
                raise ValueError("Output folders must be separate from the AF3 input folder.")
    if os.path.commonpath([results, outdir]) in (results, outdir):
        raise ValueError("Deliverables and intermediates folders must not overlap.")
    return outdir, results


def _stage_assets(
    block: SlurmBlock,
    models: typing.Set[str],
    assets: typing.Dict[str, typing.Optional[str]],
    uploads: typing.List[str],
    stack: ExitStack,
) -> typing.Optional[str]:
    """Send only selected page uploads. Typed cluster paths already live there."""
    if block.remote.isLocal:
        return None
    needed = models | {"potential"} if models & {"str", "bi"} else models
    root = Path.cwd() / ASSET_DIR_NAME
    staging = None
    for key, value in assets.items():
        if not value or key not in needed:
            continue
        source = Path(os.path.abspath(value))
        if not source.is_relative_to(root):
            continue
        directory = key == "potential"
        if (
            not source.resolve().is_relative_to(root)
            or source == root
            or not (source.is_dir() if directory else source.is_file())
        ):
            raise ValueError(f"Missing or invalid uploaded {key} asset: {source}")
        if staging is None:
            # Horus transfers folders by basename. Isolate this copy so the
            # download cannot replace a newer upload in the flow folder.
            folder = stack.enter_context(
                tempfile.TemporaryDirectory(prefix="tcoarse_inputs_", dir=".")
            )
            staging = Path(folder).name
            uploads.append(staging)
        dest = Path(staging) / ("potential" if directory else f"{key}.json")
        if directory:
            if any(path.is_symlink() for path in source.rglob("*")):
                raise ValueError("An uploaded potential must not contain symbolic links.")
            shutil.copytree(source, dest)
        else:
            shutil.copy2(source, dest)
        assets[key] = str(dest)
    return staging


def initial_tcoarse_pipeline(block: SlurmBlock):
    """
    Build the script of the whole pipeline and submit it as a single job.
    """

    # First: everything below has side effects (the pyDock config is written
    # into the run folder, then the job is submitted)
    _require_accepted_terms(block)
    if (block.variables.get("gpus") or 0) < 0:
        raise ValueError("The GPU count must be zero or a positive integer.")

    with ExitStack() as stack:
        _build_and_launch(block, stack)


def _build_and_launch(block: SlurmBlock, stack: ExitStack):
    af3_dir = _af3_dir(block)
    outdir, results_dir = _output_folders(block, af3_dir)
    models = _models(block)
    check_pdb_collisions(block, af3_dir)
    prefix = output_prefix(block)

    cpus = job_cpus(block)

    # The deliverables, and the intermediates that may be thrown away (R8).
    # Both are relative to the run folder, which is what gets downloaded.

    def intermediate(name: str) -> str:
        """
        An intermediate of the run, under the folder that can be deleted.
        """
        return os.path.join(results_dir, name)

    pdb_dir = intermediate(f"{prefix}_pdb")
    metadata_csv = intermediate(f"{prefix}_metadata.csv")
    cm_dir = intermediate(f"{prefix}_cm")
    pydock_tar = intermediate(f"{prefix}_pydock_ene.tar")
    dockq_csv = intermediate(f"{prefix}_pairwise_dockq.csv")
    energies_csv = intermediate(f"{prefix}_tcoarse_energies.csv")
    merged_csv = intermediate(f"{prefix}_tcoarse_pydock_energies.csv")
    embeddings_h5 = intermediate(f"{prefix}_embeddings.h5")
    metrics_csv = intermediate(f"{prefix}_metrics.csv")
    quality_csv = intermediate(f"{prefix}_quality.csv")
    sim_seq_csv = intermediate("sim_seq.csv")
    sim_str_csv = intermediate("sim_str.csv")
    str_predictions = intermediate(f"{prefix}_tcoarse_predictions.csv")
    seq_predictions = intermediate(f"{prefix}_esmc_predictions.csv")
    bi_predictions = intermediate(f"{prefix}_bimodal_predictions.csv")
    staging_dir = intermediate(AF3_STAGING_DIR)

    predictions = os.path.join(outdir, "tcoarse_predictions.csv")

    # Not an intermediate: it is the record of what ran, and it is what there
    # is to read when a step failed and the intermediates were cleaned
    status_file = f"{prefix}_pipeline_status.tsv"

    # What the job needs sent with it. The AF3 folder is deliberately not in
    # here (see the tcoarse_utils docstring): every command references it by
    # its absolute path on the machine that runs the job, so a copy would cost
    # the whole transfer and change nothing about what is read.
    uploads: typing.List[str] = []

    chain_map = str(_setting(block, "chain_map", chain_map_variable, "D:E:C:A:B"))

    structural = bool({"str", "bi"} & models)
    sequential = bool({"seq", "bi"} & models)

    # Older saved setup dictionaries used "model". An explicit str_model,
    # even when cleared, takes precedence without reopening the setup page.
    str_key = "str_model" if "str_model" in _setup(block) else "model"
    assets = {
        "str": _setting(block, str_key, model_variable, None),
        "seq": _setting(block, "seq_model", seq_model_variable, None),
        "bi": _setting(block, "bi_model", bi_model_variable, None),
        "potential": _setting(block, "potential", potential_variable, None),
    }
    assets = {k: str(v).strip() if v else None for k, v in assets.items()}
    threshold = _checked_threshold(
        block, assets["potential"], assets["str"], assets["bi"], models
    )
    staged_inputs = _stage_assets(block, models, assets, uploads, stack)
    own_embeddings = _setting(block, "embeddings_h5", embeddings_h5_variable, None)
    if own_embeddings:
        embeddings_h5 = str(own_embeddings)

    steps = [
        ("Copy Models", copy_models_command(
            block, af3_dir, pdb_dir, job_cpus(block, 4), staging_dir
        )),
        ("Structure Metadata", structure_metadata_command(
            block, pdb_dir, metadata_csv
        )),
    ]

    quality = bool(_setting(block, "quality", quality_variable, False))
    similarity = bool(_setting(block, "similarity", similarity_variable, False))
    consensus = bool(_setting(block, "consensus", consensus_variable, False))

    # All three analyses are off by default, as in inference.nf
    if quality:
        _require_confidence_files(block, af3_dir)

        steps += [
            ("Quality Metrics", quality_metrics_command(
                block,
                af3_dir,
                metrics_csv,
                # inference.nf passes neither, leaving the script's own
                # defaults, which these match
                70,
                cpus,
                4,
                False,
                False,
                staging_dir,
            )),
            ("Quality Tier", quality_tier_command(
                block, metrics_csv, quality_csv, quality_model(block)
            )),
        ]

    if similarity:
        steps.append(("AF3 Similarities", similarities_command(
            block, metadata_csv, pdb_dir, sim_seq_csv, sim_str_csv, cpus
        )))

    if consensus:
        steps.append(("Replica Consensus", pairwise_dockq_command(
            block, pdb_dir, dockq_csv, job_cpus(block, 8)
        )))

    # The energetic features: the structure predictor reads them, and the
    # bimodal one reads them together with the embeddings
    if structural:
        config = _write_pydock_config(block, pdb_dir)
        uploads.append(config)

        steps += [
            ("Contact Maps", contact_maps_command(
                block, pdb_dir, cm_dir, chain_map, cpus
            )),
            ("pyDock Energies", pydock_command(
                block, config, pydock_tar, cpus
            )),
            ("Energetic Scorer", energetic_scorer_command(
                block,
                pdb_dir,
                cm_dir,
                energies_csv,
                checked_chain_map(chain_map),
                threshold,
                cpus,
                int(_setting(block, "io_workers", io_workers_variable, 8)),
                assets["potential"],
            )),
            ("Merge Energies", merge_energies_command(
                block, energies_csv, metadata_csv, pydock_tar, merged_csv
            )),
        ]

    # The one step that wants a GPU, so it is skipped unless a model reads it
    if sequential and not own_embeddings:
        weights = esmc_weights(block)
        esmc_config = (
            write_esmc_config(tcoarse_root(block), weights) if weights else None
        )

        if esmc_config:
            uploads.append(esmc_config)

        steps.append(("ESMC Embeddings", embeddings_command(
            block,
            metadata_csv,
            embeddings_h5,
            str(_setting(block, "device", device_variable, "cuda")),
            # inference.nf leaves params.normalized false, so the embeddings
            # the shipped classifiers are run on are not normalized
            False,
            True,
            None,
            esmc_config,
        )))

    if "str" in models:
        steps.append(("Structure Predictor", predictor_str_command(
            block,
            merged_csv,
            str_predictions,
            assets["str"] or str_model(block),
        )))

    if "seq" in models:
        steps.append(("Sequence Predictor", predictor_seq_command(
            block,
            metadata_csv,
            embeddings_h5,
            seq_predictions,
            assets["seq"] or seq_model(block),
        )))

    if "bi" in models:
        steps.append(("Bimodal Predictor", predictor_bi_command(
            block,
            merged_csv,
            embeddings_h5,
            bi_predictions,
            assets["bi"] or bi_model(block),
        )))

    steps.append(("Final Output", final_output_command(
        block,
        metadata_csv,
        outdir,
        str_predictions if "str" in models else None,
        seq_predictions if "seq" in models else None,
        bi_predictions if "bi" in models else None,
        merged_csv if structural else None,
        quality_csv if quality else None,
        dockq_csv if consensus else None,
        sim_seq_csv if similarity else None,
        sim_str_csv if similarity else None,
        str(_setting(block, "quality_metric", quality_metric_variable,
                     "ipsae_d0chn")) if quality else None,
    )))

    total = len(steps)

    # What each step must leave behind for the next one, checked in the script
    # itself (see `_step`). Only single, known files are listed: the steps
    # whose product is a folder (Copy Models, Contact Maps) are left to the
    # checks the final action already makes on the downloaded run. A step
    # missing from here keeps the plain wrapper.
    produced = {
        "Structure Metadata": [metadata_csv],
        "Quality Metrics": [metrics_csv],
        "Quality Tier": [quality_csv],
        "AF3 Similarities": [sim_seq_csv, sim_str_csv],
        "Replica Consensus": [dockq_csv],
        "pyDock Energies": [pydock_tar],
        "Energetic Scorer": [energies_csv],
        "Merge Energies": [merged_csv],
        "ESMC Embeddings": [embeddings_h5],
        "Structure Predictor": [str_predictions],
        "Sequence Predictor": [seq_predictions],
        "Bimodal Predictor": [bi_predictions],
        "Final Output": [predictions],
    }

    clean = bool(_setting(block, "clean_results", clean_results_variable, False))

    # Copy Models and Contact Maps add to existing folders. Move previous
    # products aside on local reruns to avoid mixing two different datasets.
    folders = [pdb_dir, staging_dir]
    if structural:
        # merge_energies.py extracts the pyDock tar beside the archive.
        folders.extend([cm_dir, os.path.splitext(pydock_tar)[0]])
    previous = []
    if block.remote.isLocal:
        # Keep previous exports together, even for analyses switched off on
        # this run. Other files in the deliverables folder are unrelated.
        exports = [
            os.path.join(outdir, name) for name in (
                "tcoarse_predictions.csv", "metadata.csv", "model_quality_metrics.csv",
                "replica_consensus_analysis.csv", "af3_similarity_analysis_seq.csv",
                "af3_similarity_analysis_str.csv", "pydock_energies.csv",
            )
        ]
        previous = [
            'backup=""',
            'for product in ' + shlex.join(folders + exports) + '; do',
            '  if [ -e "$product" ] || [ -L "$product" ]; then',
            '    if [ -z "$backup" ]; then backup=$(mktemp -d .tcoarse-previous.XXXXXXXX); fi',
            '    mv "$product" "$backup/"',
            '    echo "Moved earlier $product to $backup/"',
            '  fi',
            'done',
        ]

    # Delete only generated products. Other files in the chosen folder stay.
    files = [
        path for name, _ in steps if name != "Final Output"
        for path in produced.get(name, [])
    ]
    cleanup = [
        f'echo "Removing the intermediates in {results_dir}"',
        "rm -f -- " + shlex.join(files),
        "rm -rf " + shlex.join(folders),
        f"rmdir {results_dir} 2>/dev/null || true",
    ]
    command = "\n".join(
        [
            "set -e",
            f"rm -f {status_file}",
            f"mkdir -p {results_dir}",
        ]
        + previous
        + [
            _step(number, total, name, body, status_file, produced.get(name))
            for number, (name, body) in enumerate(steps, start=1)
        ]
        + [f'echo ""', f'echo "The TCoaRse pipeline finished the {total} steps"']
        # Only once the deliverables are written, and never before
        + (cleanup if clean else [])
        # The remote copy is temporary. Do not download the inputs again.
        + ([f"rm -rf -- {staged_inputs}"] if staged_inputs else [])
    )

    block.extraData.update(
        {
            "pdb_dir": pdb_dir,
            "metadata_csv": metadata_csv,
            "cm_dir": cm_dir,
            "pydock_tar": pydock_tar,
            "dockq_csv": dockq_csv,
            "energies_csv": energies_csv,
            "merged_csv": merged_csv,
            "embeddings_h5": embeddings_h5,
            "predictions": predictions,
            "final_dir": outdir,
            "status_file": status_file,
        }
    )

    print(f"Running the TCoaRse pipeline on '{af3_dir}'")
    print(f"{total} steps: " + ", ".join(name for name, _ in steps))

    launch(block, command, upload=uploads)


def final_tcoarse_pipeline(block: SlurmBlock):
    """
    Publish every output the pipeline produced.
    """

    finish(block)

    data = block.extraData

    # The predictions are the point of the run, so they are the only output
    # that is required to exist
    predictions = ensure_produced(data["predictions"], "The TCoaRse predictions")

    check_prediction_coverage(predictions)
    print(f"Predictions written to '{predictions}'")

    block.setOutput(predictions_output.id, predictions)

    if final_dir_output.id in block.outputs:
        block.setOutput(final_dir_output.id, data["final_dir"])

    # The rest are published when they are there. A step that was reached is
    # worth handing downstream even if a later one failed.
    optional = [
        (merged_csv_output, "merged_csv"),
        (dockq_csv_output, "dockq_csv"),
        (metadata_csv_output, "metadata_csv"),
        (energies_csv_output, "energies_csv"),
        (pydock_tar_output, "pydock_tar"),
        (pdb_dir_output, "pdb_dir"),
    ]

    # Only the sockets the block actually declares: setOutput raises on an
    # unknown id, and the block below keeps most of these commented out to stay
    # readable in the canvas. Uncommenting one is then all it takes to have it
    # published again.
    declared = block.outputs

    for variable, key in optional:
        if variable.id not in declared:
            continue

        path = data.get(key)
        if path and os.path.exists(path):
            block.setOutput(variable.id, path)
        else:
            print(f"Note: '{path}' was not produced, leaving '{variable.name}' unset.")

    if _setting(block, "open_results", open_results_variable, True):
        show_results(block, predictions, "TCoaRse predictions")


pipeline_gpus = PluginVariable(
    id="gpus",
    name="GPUs",
    description="GPUs per job. Set 1 for CUDA embeddings on generic SLURM. "
                "Zero leaves the request to the cluster defaults.",
    type=VariableTypes.INTEGER,
    defaultValue=0,
    category="Slurm configuration",
)


tcoarsePipelineBlock = SlurmBlock(
    id="tcoarse_pipeline",
    name="TCoaRse",
    description=(
        "Run the whole TCoaRse pipeline on a folder of predicted structures, "
        "from the models to the results folder. Which steps run follows the "
        "models asked for: the structural branch for str and bi, the "
        "embeddings for seq and bi. Configure it from the setup page."
    ),
    initialAction=initial_tcoarse_pipeline,
    finalAction=final_tcoarse_pipeline,
    inputs=[af3_dir_variable],
    # Only the setup button and the job variables. The pipeline settings are
    # configured on the setup page: the variables below still exist, and
    # _setting() still reads them, so a flow that sets one by hand keeps
    # working, but they do not clutter the block in the canvas.
    variables=BSC_JOB_VARIABLES + [pipeline_gpus, setup_tcoarse_variable],
    outputs=[
        predictions_output,
        final_dir_output,
        # merged_csv_output,
        # dockq_csv_output,
        # metadata_csv_output,
        # energies_csv_output,
        # pydock_tar_output,
        # pdb_dir_output,
    ],
    category="TCoaRse",
)
