"""
Smoke tests for the TCoaRse blocks.

The blocks never import the TCoaRse dependencies: they build a command line and
hand it to the shared BSC launcher (Include/slurm_utils.py, vendored from the
EAPM plugin). That makes them testable without torch, DockQ, tcrdist,
bsc_calculations or a cluster: this module fakes the block runtime, replaces the
launcher with a recorder, runs every action, and checks the job that each block
would have submitted.

Run it with the environment that provides HorusAPI (the `horus` conda env):

    python Tests/test_tcoarse_blocks.py
    # or
    python -m pytest Tests/test_tcoarse_blocks.py -vv

Set HORUS_PATH to point at a Horus checkout other than ~/GitHub/horus.
"""

import contextlib
import importlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUDE_DIR = os.path.join(REPO_ROOT, "Immunoinformatics", "Include")
HORUS_DIR = os.environ.get("HORUS_PATH", os.path.expanduser("~/GitHub/horus"))

sys.path.insert(0, HORUS_DIR)
sys.path.insert(0, INCLUDE_DIR)

TCOARSE_ROOT = "/opt/tcoarse"
BASENAME = "tcoarse_test"
# What the confidence-file check finds when the input really is an
# AlphaFold run, as `find -print -quit` prints it.
CONFIDENCE_HIT = "/opt/af3/tcr_17/seed-1_sample-0/tcr_17_confidences.json\n"   # the FakeFlow name: outputs are named after the flow


# ==========================#
# Fake runtime
# ==========================#
class FakeRemote:
    """
    Records the commands instead of running them.
    """

    isLocal = True
    name = "Local"
    host = "localhost"

    def __init__(self, responses=None):
        self.commands = []
        # Substring -> what the remote answers, for a check whose result the
        # block branches on.
        self.responses = dict(responses or {})

    @property
    def workDir(self):
        return os.getcwd()

    def command(self, command, timeout=None, **kwargs):
        self.commands.append(command)

        for pattern, reply in self.responses.items():
            if pattern in command:
                return reply

        if "| wc -l" in command:
            return "3\n"

        return ""

    def sendData(self, source, destination):
        return destination

    def getData(self, source, destination):
        return source


class FakeFlow:
    name = "tcoarse_test"
    path = ""
    savedID = "test"


class FakeBlock:
    """
    Minimal stand-in for a PluginBlock / SlurmBlock inside an action.
    """

    def __init__(
        self, inputs=None, variables=None, config=None, declared=None,
        responses=None,
    ):
        self.inputs = inputs or {}
        self.variables = dict(BSC_DEFAULTS)
        self.variables.update(variables or {})
        self.config = config or {}
        self.extraData = {}
        # The output ids the block declares. None accepts anything, which is
        # what most tests want; a list models a block that declares only some
        # of its outputs, the way HorusAPI does, where setOutput raises on the
        # rest and `outputs` still lists every declared id.
        self._declared = list(declared) if declared is not None else None
        self._outputValues = {}
        self.remote = FakeRemote(responses)
        self.flow = FakeFlow()
        self.pluginDir = REPO_ROOT

        # Filled in by the fake launcher
        self.launched = None

    @property
    def outputs(self):
        if self._declared is None:
            return self._outputValues

        return {output_id: self._outputValues.get(output_id) for output_id in self._declared}

    def setOutput(self, output_id, value):
        if self._declared is not None and output_id not in self._declared:
            raise Exception(f"Output ID '{output_id}' not found.")

        self._outputValues[output_id] = value

    @property
    def command(self):
        assert self.launched, "The block did not launch any job"
        return self.launched["jobs"][0]

    @property
    def uploads(self):
        assert self.launched, "The block did not launch any job"
        return self.launched["uploadFolders"]


# The shared Slurm variables the launcher reads
BSC_DEFAULTS = {
    "script_name": "calculation_script.sh",
    "partition": "gp_bscls",
    "cpus": 1,
    "cpus_per_task": 1,
    "environment_list": [],
    "remove_folder_on_finish": True,
}


def base_config():
    """
    The plugin configuration used by every test.
    """
    return {
        "tcoarse_dir": TCOARSE_ROOT,
        "tcoarse_python": "/opt/envs/tcoarse/bin/python",
        "tcoarse_pydock_sif": "/opt/pydock/pydock.sif",
        "tcoarse_conda_env": "/gpfs/projects/bsc72/conda_envs/tcoarse",
        "tcoarse_modules": "bsc/1.0, anaconda, singularity",
    }


def touch(path, directory=False):
    """
    Create the output a block expects its job to have produced.
    """
    if directory:
        os.makedirs(path, exist_ok=True)
    else:
        with open(path, "w", encoding="utf-8") as file:
            file.write("")

    return path


# ==========================#
# Imports and launcher stub
# ==========================#
# The block modules are imported once, before any test changes the working
# directory: importing HorusAPI pulls in pywebview, which resolves paths
# relative to the directory the interpreter was started from.
MODULES = {
    name: importlib.import_module(f"Blocks.TCoaRse.{name}")
    for name in [
        "AF3Outputs",
        "CheckSetup",
        "QualityMetrics",
        "QualityTier",
        "CopyModels",
        "StructureMetadata",
        "Similarities",
        "Embeddings",
        "PredictorSeq",
        "FinalOutput",
        "PyDockEnergies",
        "ContactMaps",
        "PairwiseDockQ",
        "EnergeticScorer",
        "MergeEnergies",
        "PredictorStr",
        "PredictorBi",
        "TCoaRsePipeline",
    ]
}

import slurm_utils  # noqa: E402  (imported after the sys.path setup above)
import tcoarse_steps  # noqa: E402


def _fake_launch(
    block,
    jobs,
    program=None,
    uploadFolders=None,
    modulePurge=False,
    condaEnv=None,
    modules=None,
    exports=None,
):
    """
    Stand-in for slurm_utils.launchCalculationAction.
    """
    block.launched = {
        "jobs": jobs,
        "program": program,
        "uploadFolders": list(uploadFolders or []),
        "condaEnv": condaEnv,
        "modules": modules,
        "exports": exports,
    }


def _fake_download(block):
    """
    Stand-in for slurm_utils.downloadResultsAction.
    """
    return os.getcwd()


slurm_utils.launchCalculationAction = _fake_launch
slurm_utils.downloadResultsAction = _fake_download

_ORIGINAL_CWD = os.getcwd()
_WORKDIRS = []


def block_module(name):
    return MODULES[name]


def setup_function(function=None):  # noqa: ARG001 - pytest hook
    """
    Run every test in its own empty directory (the blocks write there).
    """
    workdir = tempfile.mkdtemp(prefix="tcoarse_test_")
    _WORKDIRS.append(workdir)
    os.chdir(workdir)


def teardown_function(function=None):  # noqa: ARG001 - pytest hook
    """
    Restore the working directory and clean up.
    """
    os.chdir(_ORIGINAL_CWD)

    if _WORKDIRS:
        shutil.rmtree(_WORKDIRS.pop(), ignore_errors=True)


# ==========================#
# Tests
# ==========================#
def test_af3_outputs():
    module = block_module("AF3Outputs")
    block = FakeBlock(variables={"af3_outputs": "/data/examples/"}, config=base_config())

    module.run_af3_outputs(block)

    assert block.outputs["af3_dir"] == "/data/examples"
    assert "wc -l" in block.remote.commands[-1]


def test_quality_metrics_command():
    module = block_module("QualityMetrics")
    block = FakeBlock(
        inputs={"af3_dir": "/data/examples"},
        variables={"cpus_per_task": 8, "threshold": 70, "fast": False},
        config=base_config(),
    )

    module.initial_quality_metrics(block)
    command = block.command

    assert "process_folder.py" in command
    assert "/data/examples" in command
    assert "--workers 8" in command
    assert "--threshold 70" in command
    # The Nextflow pipeline passed a file to an argument expecting a folder
    # ae599e4 takes the ipsae script itself, not the folder holding it
    assert f"--ipsae-script {TCOARSE_ROOT}/src/ipsae.py" in command
    assert "--staging-dir af3_staging" in command
    assert "--ipsae-scripts-dir" not in command
    assert "--fast" not in command

    # The AF3 outputs folder is used in place, never uploaded
    assert block.uploads == []

    touch(f"{BASENAME}_metrics.csv")
    module.final_quality_metrics(block)

    assert block.outputs["metrics_csv"].endswith(f"{BASENAME}_metrics.csv")


def _run_metrics_step(payload, *, combined=False, exit_code=0):
    """Run the actual generated shell with a stand-in for the parallel writer."""
    scripts = Path("scripts")
    scripts.mkdir(exist_ok=True)
    (scripts / "process_folder.py").write_text(
        "from pathlib import Path\n"
        "import sys\n"
        "output = Path(sys.argv[sys.argv.index('--output') + 1])\n"
        "output.parent.mkdir(parents=True, exist_ok=True)\n"
        f"output.write_bytes({payload!r})\n"
        f"sys.exit({exit_code})\n"
    )
    config = dict(base_config(), tcoarse_dir=os.getcwd(), tcoarse_python=sys.executable)
    if combined:
        block = _pipeline_block(setup={"quality": True}, responses={"confidences": CONFIDENCE_HIT})
        block.config = config
        block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
        start = block.command.index('echo "########## [3/')
        end = block.command.index('echo "########## [4/')
        command = "set -e\n" + block.command[start:end]
    else:
        block = FakeBlock(inputs={"af3_dir": "/data/examples"}, config=config)
        block_module("QualityMetrics").initial_quality_metrics(block)
        command = block.command
    result = subprocess.run(["sh", "-c", command], capture_output=True, text=True)
    folder = Path("results") if combined else Path(".")
    return result, folder / f"{BASENAME}_metrics.csv"


def test_metrics_remove_only_repeated_headers():
    header = b"tcr_id,model_number,seed,avgipde_a,avgipde_b\n"
    row = b'"tcr,17",0,101,0.12,0.23\n'
    another = b"tcr_id,1,102,0.56,0.78\n"
    done, path = _run_metrics_step(header + row + header + row + another + header)
    assert done.returncode == 0, done.stderr
    assert path.read_bytes() == header + row + row + another
    assert "2 duplicate" in done.stdout


def test_metrics_keep_clean_csv_byte_for_byte():
    clean = b'tcr_id,model_number,seed,score\r\n"tcr_1",0,001,0.5000\r\n'
    done, path = _run_metrics_step(clean)
    assert done.returncode == 0, done.stderr
    assert path.read_bytes() == clean


def test_combined_metrics_correct_header_before_marking_step_ok():
    header = b"tcr_id,model_number,seed,score\n"
    rows = [f"tcr_1,{i},100,0.5\n".encode() for i in range(5)]
    # Job 50841865 had a second header on line 7 after the first five models.
    first = header + b"".join(rows)
    last = b"tcr_2,0,200,0.25\n"
    done, path = _run_metrics_step(first + header + last, combined=True)
    assert done.returncode == 0, done.stderr
    assert path.read_bytes() == first + last
    assert done.stdout.index("1 duplicate") < done.stdout.index("Quality Metrics: done")
    assert "Quality Metrics\tOK" in Path(f"{BASENAME}_pipeline_status.tsv").read_text()


def test_metrics_reject_missing_data_or_damaged_records_before_success():
    header = b"tcr_id,model_number,seed,score\n"
    for payload in (b"", header, header * 2, header + header + b"tcr_1,0,100\n"):
        done, path = _run_metrics_step(payload, combined=True)
        assert done.returncode != 0, payload
        assert path.read_bytes() == payload
        assert not Path(f"{BASENAME}_pipeline_status.tsv").exists()


def test_metrics_do_not_mask_failed_writer():
    partial = b"tcr_id,model_number,seed,score\ntcr_1,0,100,0.25\n"
    done, _ = _run_metrics_step(partial, exit_code=17)
    assert done.returncode == 17


def test_environment_is_passed_to_the_launcher():
    module = block_module("QualityMetrics")
    block = FakeBlock(inputs={"af3_dir": "/data/examples"}, config=base_config())

    module.initial_quality_metrics(block)

    assert block.launched["condaEnv"] == "/gpfs/projects/bsc72/conda_envs/tcoarse"
    assert block.launched["modules"] == ["bsc/1.0", "anaconda", "singularity"]
    # bsc_calculations pins its own environment when it is given a program name
    assert block.launched["program"] is None


def test_missing_output_is_reported():
    module = block_module("QualityMetrics")
    block = FakeBlock(inputs={"af3_dir": "/data/examples"}, config=base_config())

    module.initial_quality_metrics(block)

    try:
        module.final_quality_metrics(block)
    except Exception as error:
        assert "was not produced" in str(error)
    else:
        raise AssertionError("A missing output should raise")


def test_quality_tier_does_not_overwrite_the_metrics():
    module = block_module("QualityTier")
    metrics = touch(f"{BASENAME}_metrics.csv")
    block = FakeBlock(
        inputs={"metrics_csv": metrics},
        variables={"open_results": False},
        config=base_config(),
    )

    module.initial_quality_tier(block)
    command = block.command

    assert "quality_tier.py" in command
    assert f"{TCOARSE_ROOT}/pretrained_models/rf_quality.pkl" in command
    assert block.uploads == [f"{BASENAME}_metrics.csv"]

    touch(f"{BASENAME}_quality.csv")
    module.final_quality_tier(block)

    assert block.outputs["quality_csv"].endswith(f"{BASENAME}_quality.csv")
    assert not block.outputs["quality_csv"].endswith("_metrics.csv")


def test_copy_models():
    module = block_module("CopyModels")
    block = FakeBlock(
        inputs={"af3_dir": "/data/examples"},
        variables={"cpus_per_task": 4},
        config=base_config(),
    )

    module.initial_copy_models(block)

    assert "cp_models.py" in block.command
    # The default staging dir is <installation>/af3_staging: read-only on a
    # shared install, and shared between concurrent flows
    assert "--staging-dir af3_staging" in block.command
    assert "--workers 4" in block.command

    touch(f"{BASENAME}_pdb", directory=True)
    module.final_copy_models(block)

    assert block.outputs["pdb_dir"].endswith(f"{BASENAME}_pdb")


def test_outputs_are_named_after_the_flow():
    module = block_module("CopyModels")
    block = FakeBlock(inputs={"af3_dir": "/data/examples"}, config=base_config())
    block.flow.name = "My TCoaRse run"

    module.initial_copy_models(block)

    # Not after the AF3 folder, and sanitized into something usable as a path
    assert " My_TCoaRse_run_pdb --workers 4" in block.command

    touch("My_TCoaRse_run_pdb", directory=True)
    module.final_copy_models(block)

    assert block.outputs["pdb_dir"].endswith("My_TCoaRse_run_pdb")


def test_structure_metadata():
    module = block_module("StructureMetadata")
    pdb_dir = touch(f"{BASENAME}_pdb", directory=True)
    block = FakeBlock(inputs={"pdb_dir": pdb_dir}, config=base_config())

    module.initial_structure_metadata(block)

    assert "metadata_from_str.py" in block.command
    assert block.uploads == [f"{BASENAME}_pdb"]

    touch(f"{BASENAME}_metadata.csv")
    module.final_structure_metadata(block)

    assert block.outputs["metadata_csv"].endswith(f"{BASENAME}_metadata.csv")


def test_inputs_from_outside_the_run_folder_are_copied_in():
    module = block_module("StructureMetadata")

    outside = tempfile.mkdtemp(prefix="tcoarse_outside_")
    pdb_dir = os.path.join(outside, f"{BASENAME}_pdb")
    os.makedirs(pdb_dir)

    try:
        block = FakeBlock(inputs={"pdb_dir": pdb_dir}, config=base_config())
        module.initial_structure_metadata(block)
    finally:
        shutil.rmtree(outside, ignore_errors=True)

    # The job only sees the run folder, so the input has to be there
    assert os.path.isdir(f"{BASENAME}_pdb")
    assert block.uploads == [f"{BASENAME}_pdb"]


def test_similarities():
    module = block_module("Similarities")
    block = FakeBlock(
        inputs={
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "pdb_dir": touch(f"{BASENAME}_pdb", directory=True),
        },
        config=base_config(),
    )

    module.initial_similarities(block)
    command = block.command

    assert (
        f"-pre {TCOARSE_ROOT}/data/metadata_af3_training_tcrpmhc.csv" in command
    )
    assert f"-pre_pdb {TCOARSE_ROOT}/data/pdbs" in command
    # ae599e4 renamed the query-side flags and the worker count
    for flag in ("-pdb_info", "-pdb_dir", "-out_seq", "-out_str", "-workers"):
        assert flag in command
    for gone in ("-post ", "-post_pdb", "-o_seq", "-o_str", "-n_jobs"):
        assert gone not in command
    assert block.uploads == [f"{BASENAME}_metadata.csv", f"{BASENAME}_pdb"]

    touch("sim_seq.csv")
    touch("sim_str.csv")
    module.final_similarities(block)

    assert block.outputs["sim_seq_csv"].endswith("sim_seq.csv")
    assert block.outputs["sim_str_csv"].endswith("sim_str.csv")


def test_embeddings_on_gpu():
    module = block_module("Embeddings")
    block = FakeBlock(
        inputs={"metadata_csv": touch(f"{BASENAME}_metadata.csv")},
        variables={"device": "cuda", "gpus": 1, "partition": "acc_bscls"},
        config=base_config(),
    )

    module.initial_embeddings(block)
    command = block.command

    assert "emb_generator.py" in command
    assert "-d cuda" in command
    # inference.nf leaves params.normalized false and always passes
    # --no-compile; normalizing would change the features the shipped
    # classifiers are scored from
    assert "-norm" not in command
    assert "--no-compile" in command
    # Nothing is overridden unless the weights are configured
    assert "PYTHONPATH" not in command

    touch(f"{BASENAME}_embeddings.h5")
    module.final_embeddings(block)

    assert block.outputs["embeddings_h5"].endswith(f"{BASENAME}_embeddings.h5")



def test_embeddings_override_the_hardcoded_esmc_weights():
    """
    src/config.py of ae599e4 hardcodes

        ESMC_DIR = "/gpfs/projects/bsc72/weights/ESMC-6B"

    and emb_generator.py falls back to downloading biohub/ESMC-6B from the
    Hugging Face hub whenever that folder is not there. A compute node has no
    internet, so the step fails after its wait in the queue, and anyone whose
    weights live elsewhere cannot say so.

    Configuring the weights writes a config.py that re-exports the real one
    with ESMC_DIR replaced, and puts it ahead of <root>/src on PYTHONPATH --
    which works because the scripts append that folder to sys.path rather than
    inserting it.
    """
    module = block_module("Embeddings")
    config = base_config()
    config["tcoarse_esmc_weights"] = "/gpfs/projects/bsc40/weights/ESMC-6B"

    block = FakeBlock(
        inputs={"metadata_csv": touch(f"{BASENAME}_metadata.csv")},
        variables={"device": "cuda", "gpus": 1, "partition": "acc_bscls"},
        config=config,
    )

    module.initial_embeddings(block)
    command = block.command

    # The shim goes in a folder of its own: it has to be called config.py to
    # be imported as `config`, and the run folder is the user's flow folder.
    assert command.startswith("PYTHONPATH=tcoarse_config:$PYTHONPATH ")
    assert "emb_generator.py" in command
    assert "tcoarse_config" in block.uploads

    with open("tcoarse_config/config.py", encoding="utf-8") as file:
        shim = file.read()

    assert 'ESMC_DIR = "/gpfs/projects/bsc40/weights/ESMC-6B"' in shim
    # The real config is re-exported, so every other name still resolves
    assert f"{TCOARSE_ROOT}/src/config.py" in shim



def test_the_example_set_is_found_in_every_layout():
    """
    ae599e4 regrouped the examples under examples/inference, one folder per
    input format, so the old <root>/examples/<tcr>/seed-*/*_model.cif glob
    matches nothing and the setup page would report the example set missing.

    The detection has to recognise all three layouts anyway, since a user may
    configure any of them.
    """
    sys.path.insert(0, os.path.join(INCLUDE_DIR, "Pages"))
    import setup_tcoarse  # type: ignore

    root = tempfile.mkdtemp(prefix="tcoarse_examples_")

    # 1) a local AlphaFold3 run
    local = os.path.join(root, "test_af3")
    os.makedirs(os.path.join(local, "tcr_17", "seed-444247451_sample-0"))
    open(
        os.path.join(local, "tcr_17", "seed-444247451_sample-0", "tcr_17_seed-444247451_sample-0_model.cif"),
        "w",
    ).close()

    # 2) an AlphaFold Server download, unpacked into the folder
    server = os.path.join(root, "test_af3_server")
    os.makedirs(server)
    for model in (0, 1):
        open(os.path.join(server, f"026_11_02_09_2_model_{model}.cif"), "w").close()
    open(os.path.join(server, "026_11_02_09_2_job_request.json"), "w").close()

    # 3) plain PDB files, several models per TCR
    pdbs = os.path.join(root, "test_pdbs")
    os.makedirs(pdbs)
    for model in range(3):
        open(os.path.join(pdbs, f"tcr_17_{model}.pdb"), "w").close()
    open(os.path.join(pdbs, "tcr_18_0.pdb"), "w").close()

    assert setup_tcoarse._af3_models(local) == ["tcr_17"]
    assert setup_tcoarse._af3_models(server) == ["026_11_02_09_2"]
    # One entry per TCR, not per model
    assert setup_tcoarse._af3_models(pdbs) == ["tcr_17", "tcr_18"]

    # And the example set is looked for where ae599e4 puts it
    assert setup_tcoarse.EXAMPLE_SET_DIR_NAME == os.path.join(
        "examples", "inference", "test_af3"
    )

    shutil.rmtree(root, ignore_errors=True)



def test_final_output_with_one_predictor():
    """
    generate_final_output.py requires -metadata, -o and at least one of the
    three prediction files; everything else is optional and is simply left off.
    """
    module = block_module("FinalOutput")
    block = FakeBlock(
        inputs={
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "bi_predictions_csv": touch(f"{BASENAME}_bimodal_predictions.csv"),
        },
        variables={"open_results": False},
        config=base_config(),
    )

    module.initial_final_output(block)
    command = block.command

    assert "generate_final_output.py" in command
    assert f"-metadata {BASENAME}_metadata.csv" in command
    assert f"-tcoarse_bi {BASENAME}_bimodal_predictions.csv" in command
    assert "-o final_results" in command
    # inference.nf always adjusts
    assert "-adj" in command

    # Nothing that was not given is passed
    for flag in ("-tcoarse_str", "-tcoarse_seq", "-pydock", "-qm", "-pw",
                 "-sim_seq", "-sim_str", "-metric"):
        assert flag not in command

    os.makedirs("final_results", exist_ok=True)
    touch(os.path.join("final_results", "tcoarse_predictions.csv"))
    module.final_final_output(block)

    assert block.outputs["predictions_csv"].endswith("tcoarse_predictions.csv")
    assert block.outputs["final_dir"].endswith("final_results")


def test_final_output_with_every_table():
    module = block_module("FinalOutput")
    block = FakeBlock(
        inputs={
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "str_predictions_csv": touch(f"{BASENAME}_tcoarse_predictions.csv"),
            "seq_predictions_csv": touch(f"{BASENAME}_esmc_predictions.csv"),
            "bi_predictions_csv": touch(f"{BASENAME}_bimodal_predictions.csv"),
            "merged_csv": touch(f"{BASENAME}_tcoarse_pydock_energies.csv"),
            "metrics_csv": touch(f"{BASENAME}_metrics.csv"),
            "consensus_csv": touch(f"{BASENAME}_consensus.csv"),
            "sim_seq_csv": touch("sim_seq.csv"),
            "sim_str_csv": touch("sim_str.csv"),
        },
        variables={"quality_metric": "ipsae_d0chn", "open_results": False},
        config=base_config(),
    )

    module.initial_final_output(block)
    command = block.command

    for flag in ("-tcoarse_str", "-tcoarse_seq", "-tcoarse_bi", "-pydock",
                 "-qm", "-pw", "-sim_seq", "-sim_str"):
        assert flag in command

    assert "-metric ipsae_d0chn" in command
    assert len(block.uploads) == 9


def test_final_output_needs_a_prediction():
    """
    Without one the script exits on argparse, after the job has queued.
    """
    module = block_module("FinalOutput")
    block = FakeBlock(
        inputs={"metadata_csv": touch(f"{BASENAME}_metadata.csv")},
        config=base_config(),
    )

    try:
        module.initial_final_output(block)
    except Exception as error:
        assert "prediction" in str(error).lower()
    else:
        raise AssertionError("A missing prediction file was not reported")


def test_the_quality_metric_needs_the_metrics_table():
    """
    -metric X makes generate_final_output.py require that column in a
    non-empty -qm file, so asking for one without the table cannot work.
    """
    module = block_module("FinalOutput")
    block = FakeBlock(
        inputs={
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "bi_predictions_csv": touch(f"{BASENAME}_bimodal_predictions.csv"),
        },
        variables={"quality_metric": "ipsae_d0chn"},
        config=base_config(),
    )

    try:
        module.initial_final_output(block)
    except Exception as error:
        assert "metrics" in str(error).lower()
    else:
        raise AssertionError("A metric without the metrics table was not reported")



def test_an_uploaded_asset_is_recognised_or_refused():
    """
    The page can store a classifier or a potentials folder next to the flow,
    since it cannot reach the machine that runs the jobs. What it will not do
    is write a file nothing can read.
    """
    sys.path.insert(0, os.path.join(INCLUDE_DIR, "Pages"))
    import setup_tcoarse  # type: ignore

    assert setup_tcoarse._asset_kind("tcoarse_str.json") == "classifier"
    assert setup_tcoarse._asset_kind("/tmp/MY_MODEL.JSON") == "classifier"
    assert setup_tcoarse._asset_kind("pot_5.tar.gz") == "archive"
    assert setup_tcoarse._asset_kind("pot_5.zip") == "archive"

    for rejected in ("pot_5", "model.pkl", "notes.txt", "weights.h5"):
        try:
            setup_tcoarse._asset_kind(rejected)
        except Exception as error:
            assert rejected.split("/")[-1] in str(error)
        else:
            raise AssertionError(f"'{rejected}' was accepted")


def test_a_refused_archive_leaves_the_previous_upload_alone():
    """
    The upload endpoint replaces what the last archive left behind. It must
    not do so until the new one has been extracted whole: an archive refused
    for an unsafe path used to delete the predictions already uploaded, and
    the block was left pointing at a folder that no longer existed.
    """
    import io
    import tarfile

    sys.path.insert(0, os.path.join(INCLUDE_DIR, "Pages"))
    import setup_tcoarse  # type: ignore

    def archive(*names: str) -> io.BytesIO:
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as tar:
            for name in names:
                info = tarfile.TarInfo(name)
                info.size = 2
                tar.addfile(info, io.BytesIO(b"x\n"))
        raw.seek(0)
        return raw

    with tempfile.TemporaryDirectory() as work_dir:
        destination = os.path.join(work_dir, setup_tcoarse.UPLOAD_DIR_NAME)

        setup_tcoarse._replace_with_extracted(
            archive("af3/tcr_1/model.cif"), ".tar", destination
        )
        assert os.path.isfile(os.path.join(destination, "af3", "tcr_1", "model.cif"))

        try:
            setup_tcoarse._replace_with_extracted(
                archive("../escaped.txt"), ".tar", destination
            )
        except Exception as error:
            assert "unsafe path" in str(error)
        else:
            raise AssertionError("the escaping archive was accepted")

        # The refused archive wrote nothing, here or outside the destination,
        # and what was already there survived
        assert os.path.isfile(os.path.join(destination, "af3", "tcr_1", "model.cif"))
        assert not os.path.exists(os.path.join(work_dir, "escaped.txt"))
        assert sorted(os.listdir(work_dir)) == [setup_tcoarse.UPLOAD_DIR_NAME]

        # A good second archive does replace the first
        setup_tcoarse._replace_with_extracted(
            archive("af3/tcr_2/model.cif"), ".tar", destination
        )
        assert os.listdir(os.path.join(destination, "af3")) == ["tcr_2"]


def test_the_page_calls_its_endpoints_relatively():
    """
    A page is served under /plugins/pages/<page id>/, and Flask registers its
    endpoints under that prefix. A call written with a leading slash goes to
    the server root instead, where nothing answers it: `store_asset` was
    written that way and every "bring your own model" upload got a 405,
    reported in the page as "The file could not be stored".
    """
    import re

    page = Path(REPO_ROOT, "src", "SetupTCoaRse", "pages", "Setup.TCoaRse.tsx")
    source = page.read_text(encoding="utf-8")

    calls = re.findall(r"""["'](/?tcoarse_api/[a-z_]+/)["']""", source)

    assert calls, "the page calls no tcoarse_api endpoint at all"

    for url in calls:
        assert not url.startswith("/"), (
            f"'{url}' is absolute: it would post to the server root, not to "
            "the page's endpoint"
        )


def test_embeddings_on_cpu():
    module = block_module("Embeddings")
    block = FakeBlock(
        inputs={"metadata_csv": touch(f"{BASENAME}_metadata.csv")},
        variables={"device": "cpu"},
        config=base_config(),
    )

    module.initial_embeddings(block)

    assert "-d cpu" in block.command


def test_predictor_esmc():
    module = block_module("PredictorSeq")
    block = FakeBlock(
        inputs={
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "embeddings_h5": touch(f"{BASENAME}_embeddings.h5"),
        },
        variables={"open_results": False},
        config=base_config(),
    )

    module.initial_predictor_seq(block)
    command = block.command

    assert "predictor_tcoarse_seq.py" in command
    assert f"-m {TCOARSE_ROOT}/pretrained_models/tcoarse_seq.json" in command

    touch(f"{BASENAME}_esmc_predictions.csv")
    module.final_predictor_seq(block)

    assert block.outputs["esmc_predictions_csv"].endswith("_esmc_predictions.csv")


def test_pydock_keeps_container_logs_visible():
    import yaml

    path = tcoarse_steps.write_pydock_config("pdb", "image.sif", ["bindEy"], 10)
    config = yaml.safe_load(Path(path).read_text())
    # worker_chunk.py defaults to discarding both streams if this key is absent.
    assert config.get("suppress_pydock_logs", True) is False


def test_pydock_unsets_pythonhome_only_for_its_step():
    """An empty PYTHONHOME breaks the container's Python 2.7 site import."""
    driver = Path("pydock")
    driver.mkdir()
    (driver / "01_make_manifest.py").touch()
    (driver / "02_make_chunks.py").write_text(
        "mkdir -p pydock_output/chunks && touch pydock_output/chunks/chunk_000000.tsv"
    )
    (driver / "03_validate_chain_mapping.py").touch()
    (driver / "worker_chunk.py").write_text(
        'printf "%s" "${PYTHONHOME-unset}" > worker_home\n'
        'mkdir -p pydock_output/archives/shards/test\n'
        'tar -cf pydock_output/archives/shards/test/chunk_000000.tar -T /dev/null\n'
    )
    config = dict(base_config(), tcoarse_dir=os.getcwd(), tcoarse_python="/bin/sh")
    command = tcoarse_steps.pydock_command(FakeBlock(config=config), "config.yaml", "out.tar", 1)
    script = command + '\nprintf "%s" "${PYTHONHOME-unset}" > next_home\n'
    subprocess.run(["/bin/sh", "-c", script], check=True,
                   env=dict(os.environ, PYTHONHOME="", TMPDIR=os.getcwd()))
    assert Path("worker_home").read_text() == "unset"
    assert Path("next_home").read_text() == ""


def test_pydock_processes_every_chunk():
    module = block_module("PyDockEnergies")
    block = FakeBlock(
        inputs={"pdb_dir": touch(f"{BASENAME}_pdb", directory=True)},
        variables={"cpus_per_task": 16, "complexes_per_chunk": 100},
        config=base_config(),
    )

    module.initial_pydock(block)
    command = block.command

    assert "01_make_manifest.py" in command
    assert "02_make_chunks.py" in command
    assert "03_validate_chain_mapping.py" in command
    assert "worker_chunk.py" in command
    # Every chunk, not only chunk_000000 as in the Nextflow pipeline
    assert "chunks/chunk_*.tsv" in command
    assert "--local-sif /opt/pydock/pydock.sif" in command
    assert "--cpus 16" in command

    with open("pydock_config.yaml", encoding="utf-8") as file:
        config = file.read()

    assert "complexes_per_chunk: 100" in config
    assert f'- "{BASENAME}_pdb"' in config
    assert '- "bindEy"' in config

    # The config travels with the job
    assert block.uploads == [f"{BASENAME}_pdb", "pydock_config.yaml"]

    touch(f"{BASENAME}_pydock_ene.tar")
    module.final_pydock(block)

    assert block.outputs["pydock_tar"].endswith(f"{BASENAME}_pydock_ene.tar")


def test_contact_maps():
    module = block_module("ContactMaps")
    block = FakeBlock(
        inputs={"pdb_dir": touch(f"{BASENAME}_pdb", directory=True)},
        variables={"cpus_per_task": 16},
        config=base_config(),
    )

    module.initial_contact_maps(block)
    command = block.command

    assert "contact_maps.py" in command
    # tcra:tcrb:peptide:mhc:b2m, the order both scripts read
    assert "-cm D:E:C:A:B" in command
    assert "-workers 16" in command
    assert "-notexp" not in command

    touch(f"{BASENAME}_cm", directory=True)
    module.final_contact_maps(block)

    assert block.outputs["cm_dir"].endswith(f"{BASENAME}_cm")


def test_pairwise_dockq():
    module = block_module("PairwiseDockQ")
    block = FakeBlock(
        inputs={"pdb_dir": touch(f"{BASENAME}_pdb", directory=True)},
        config=base_config(),
    )

    module.initial_pairwise_dockq(block)

    assert "pw_sim.py" in block.command

    touch(f"{BASENAME}_pairwise_dockq.csv")
    module.final_pairwise_dockq(block)

    assert block.outputs["pairwise_dockq_csv"].endswith("_pairwise_dockq.csv")


def test_energetic_scorer():
    module = block_module("EnergeticScorer")
    block = FakeBlock(
        inputs={
            "cm_dir": touch(f"{BASENAME}_cm", directory=True),
            "pdb_dir": touch(f"{BASENAME}_pdb", directory=True),
        },
        variables={"cpus_per_task": 16},
        config=base_config(),
    )

    module.initial_energetic_scorer(block)
    command = block.command

    assert "energetic_scorer.py" in command
    assert f"-pot {TCOARSE_ROOT}/pretrained_models/potentials/pot_7" in command
    assert "-chains D:E:C:A:B" in command
    assert "-w 16" in command
    assert block.uploads == [f"{BASENAME}_cm", f"{BASENAME}_pdb"]

    touch(f"{BASENAME}_tcoarse_energies.csv")
    module.final_energetic_scorer(block)

    assert block.outputs["energies_csv"].endswith("_tcoarse_energies.csv")


def test_merge_energies_with_optional_metrics():
    module = block_module("MergeEnergies")
    block = FakeBlock(
        inputs={
            "energies_csv": touch(f"{BASENAME}_tcoarse_energies.csv"),
            "metadata_csv": touch(f"{BASENAME}_metadata.csv"),
            "pydock_tar": touch(f"{BASENAME}_pydock_ene.tar"),
            "metrics_csv": touch(f"{BASENAME}_metrics.csv"),
        },
        config=base_config(),
    )

    module.initial_merge_energies(block)
    command = block.command

    assert "merge_energies.py" in command
    assert "-metrics" in command
    # ae599e4 renamed the archive and the output flag
    assert "-pydock " in command
    assert "-out " in command
    assert "-tar " not in command
    assert "-o " not in command
    assert len(block.uploads) == 4

    touch(f"{BASENAME}_tcoarse_pydock_energies.csv")
    module.final_merge_energies(block)

    assert block.outputs["merged_csv"].endswith("_tcoarse_pydock_energies.csv")


def test_predictor_tcoarse():
    module = block_module("PredictorStr")
    block = FakeBlock(
        inputs={"merged_csv": touch(f"{BASENAME}_tcoarse_pydock_energies.csv")},
        variables={"open_results": False},
        config=base_config(),
    )

    module.initial_predictor_str(block)
    command = block.command

    assert "predictor_tcoarse_str.py" in command
    assert f"-m {TCOARSE_ROOT}/pretrained_models/tcoarse_str.json" in command

    touch(f"{BASENAME}_tcoarse_predictions.csv")
    module.final_predictor_str(block)

    assert block.outputs["tcoarse_predictions_csv"].endswith("_tcoarse_predictions.csv")


def test_predictor_bimodal():
    module = block_module("PredictorBi")
    block = FakeBlock(
        inputs={
            "merged_csv": touch(f"{BASENAME}_tcoarse_pydock_energies.csv"),
            "embeddings_h5": touch(f"{BASENAME}_embeddings.h5"),
        },
        variables={"open_results": False},
        config=base_config(),
    )

    module.initial_predictor_bi(block)
    command = block.command

    assert "predictor_tcoarse_bi.py" in command
    assert f"-m {TCOARSE_ROOT}/pretrained_models/tcoarse_bi.json" in command

    touch(f"{BASENAME}_bimodal_predictions.csv")
    module.final_predictor_bi(block)

    assert block.outputs["bimodal_predictions_csv"].endswith("_bimodal_predictions.csv")


def test_missing_configuration_is_reported():
    module = block_module("CopyModels")
    block = FakeBlock(inputs={"af3_dir": "/data/examples"}, config={})

    try:
        module.initial_copy_models(block)
    except Exception as error:
        assert "not configured" in str(error)
    else:
        raise AssertionError("A missing TCoaRse folder should raise")


def test_missing_input_is_reported():
    module = block_module("StructureMetadata")
    block = FakeBlock(config=base_config())

    try:
        module.initial_structure_metadata(block)
    except Exception as error:
        assert "required" in str(error)
    else:
        raise AssertionError("A missing input should raise")


def test_pipeline_publishes_only_the_declared_outputs():
    """
    The pipeline block declares the predictions and keeps the rest of its
    sockets commented out, so that the canvas stays readable. The final action
    still knows about all of them, and setOutput raises on an id the block does
    not declare: publishing what the run produced must not bring it down.
    """
    module = block_module("TCoaRsePipeline")

    block = FakeBlock(config=base_config(), declared=["predictions"])

    predictions = touch(f"{BASENAME}_tcoarse_predictions.csv")
    merged = touch(f"{BASENAME}_tcoarse_pydock_energies.csv")

    block.extraData = {
        "predictions": predictions,
        "merged_csv": merged,
        # Reached by no step of this run, so it is not on disk either
        "dockq_csv": f"{BASENAME}_pairwise_dockq.csv",
    }

    # The results page is a Horus extension, out of reach of the fake runtime
    original = module.show_results
    module.show_results = lambda *args, **kwargs: None

    try:
        module.final_tcoarse_pipeline(block)
    finally:
        module.show_results = original

    # ensure_produced() publishes the absolute path
    assert block.outputs["predictions"].endswith(f"{BASENAME}_tcoarse_predictions.csv")

    # Produced, but with no socket to publish it on
    assert "merged_csv" not in block.outputs



def _pipeline_block(variables=None, responses=None, setup=None):
    """
    The all-in-one block, with the terms accepted so it reaches its command.

    `setup` is what the setup page stored, which is how the pipeline is
    normally driven; `variables` are the block's own, which still work so a
    flow can be driven by hand.
    """
    block = FakeBlock(
        inputs={"af3_dir": touch("af3_outputs", directory=True)},
        variables=variables or {},
        config=base_config(),
        declared=["predictions", "final_dir"],
        responses=responses,
    )
    block.variables["setup_tcoarse"] = {
        "accepted_non_commercial": True,
        "accepted_af3_terms": True,
        **(setup or {}),
    }

    return block


def test_example_discovery_counts_bare_and_named_models_once():
    from Pages import setup_tcoarse

    root = Path(setup_tcoarse.EXAMPLE_SET_DIR_NAME)
    seed = root / "demo" / "seed-42_sample-0"
    seed.mkdir(parents=True)
    (seed / "model.cif").touch()
    assert setup_tcoarse._describe_example_set(".")["sample"] == ["demo"]
    assert setup_tcoarse._af3_models(str(seed.parent)) == ["demo"]
    (seed / "demo_seed-42_sample-0_model.cif").touch()
    assert setup_tcoarse._af3_models(str(root)) == ["demo"]


def test_example_discovery_ignores_wrong_sample_numbers():
    from Pages import setup_tcoarse

    seed = Path("demo/seed-42_sample-0")
    seed.mkdir(parents=True)
    (seed / "demo_seed-42_sample-1_model.cif").touch()
    (seed / "model_cleaned.cif").touch()
    assert setup_tcoarse._af3_models(".") == []


def _local_command(command, **kwargs):
    return subprocess.check_output(["sh", "-c", command], text=True)


def test_pdb_collisions_stop_both_blocks_before_submission():
    folder = Path("PDB inputs").resolve()
    folder.mkdir()
    for name in ("tcr_12_A_3.pdb", "tcr_12_B_3.pdb"):
        (folder / name).touch()

    for action in (block_module("CopyModels").initial_copy_models,
                   block_module("TCoaRsePipeline").initial_tcoarse_pipeline):
        block = _pipeline_block()
        block.inputs["af3_dir"] = str(folder)
        block.remote.command = _local_command
        try:
            action(block)
        except ValueError as exc:
            for name in ("tcr_12_A_3.pdb", "tcr_12_B_3.pdb", "tcr_12_3.pdb"):
                assert name in str(exc)
        else:
            raise AssertionError("A colliding PDB pair was accepted")
        assert block.launched is None


def test_distinct_pdb_destinations_are_allowed():
    block = _pipeline_block()
    block.remote.command = _local_command
    folder = Path(block.inputs["af3_dir"])
    for name in ("tcr_12_A_3.pdb", "tcr_12_B_4.pdb", "TCR_12_B_3.pdb",
                 ".tcr_12_3.pdb", "other_3.pdb"):
        (folder / name).touch()
    block_module("CopyModels").initial_copy_models(block)
    assert "cp_models.py" in block.command


def _export_tables(folder, predicted):
    folder.mkdir(exist_ok=True)
    (folder / "metadata.csv").write_text(
        'tcr_id,model_number,MHC_allele\n001,0,A\n001,1,A\n"missing,2",0,\n'
    )
    (folder / "tcoarse_predictions.csv").write_text("tcr_id,score\n" + predicted)


def test_pipeline_warns_about_missing_ids_after_cleanup():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={"clean_results": True, "open_results": False,
                                   "outdir": "export"})
    module.initial_tcoarse_pipeline(block)
    _export_tables(Path("export"), "001,0.5\n")
    with contextlib.redirect_stdout(io.StringIO()) as log:
        module.final_tcoarse_pipeline(block)
    assert "missing,2" in log.getvalue() and "1 of 2" in log.getvalue()
    assert block.outputs["predictions"].endswith("tcoarse_predictions.csv")


def test_final_output_checks_ids_even_when_row_counts_match():
    module = block_module("FinalOutput")
    block = FakeBlock(variables={"open_results": False}, config=base_config())
    block.extraData["final_dir"] = "final_results"
    folder = Path("final_results")
    _export_tables(folder, '1,0.2\n"missing,2",0.7\n')
    with contextlib.redirect_stdout(io.StringIO()) as log:
        module.final_final_output(block)
    assert "001" in log.getvalue() and "Warning" in log.getvalue()
    _export_tables(folder, '"missing,2",0.7\n001,0.5\n')
    with contextlib.redirect_stdout(io.StringIO()) as log:
        module.final_final_output(block)
    assert "Warning" not in log.getvalue()


def test_the_pipeline_runs_every_model_by_default():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block()

    module.initial_tcoarse_pipeline(block)
    command = block.command

    for script in (
        "contact_maps.py",
        "energetic_scorer.py",
        "merge_energies.py",
        "emb_generator.py",
        "predictor_tcoarse_str.py",
        "predictor_tcoarse_seq.py",
        "predictor_tcoarse_bi.py",
        "generate_final_output.py",
    ):
        assert script in command, script


def test_the_pipeline_runs_the_bimodal_model_alone():
    """
    --models bi still needs both branches: the bimodal predictor takes the
    energetic features and the embeddings together.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"models": "bi"})

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "contact_maps.py" in command
    assert "merge_energies.py" in command
    assert "emb_generator.py" in command
    assert "predictor_tcoarse_bi.py" in command

    assert "predictor_tcoarse_str.py" not in command
    assert "predictor_tcoarse_seq.py" not in command


def test_the_pipeline_runs_the_sequence_model_alone():
    """
    --models seq needs no structural branch at all: no contact maps, no pyDock,
    no energies and no feature table.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"models": "seq"})

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "emb_generator.py" in command
    assert "predictor_tcoarse_seq.py" in command

    # The rerun preamble preserves a previous pydock_energies.csv. No
    # pyDock configuration, worker or final output flag is needed here.
    assert "pydock_config.yaml" not in block.uploads
    for script in (
        "contact_maps.py",
        "energetic_scorer.py",
        "merge_energies.py",
        "worker_chunk.py",
        " -pydock ",
        "predictor_tcoarse_str.py",
        "predictor_tcoarse_bi.py",
    ):
        assert script not in command, script


def test_the_pipeline_runs_the_structure_model_alone():
    """
    --models str needs no embeddings, which is the only GPU step.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"models": "str,"})

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "contact_maps.py" in command
    assert "predictor_tcoarse_str.py" in command

    assert "emb_generator.py" not in command
    assert "predictor_tcoarse_seq.py" not in command
    assert "predictor_tcoarse_bi.py" not in command


def test_an_unknown_model_is_reported():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"models": "str,esmc"})

    try:
        module.initial_tcoarse_pipeline(block)
    except Exception as error:
        assert "esmc" in str(error)
        assert "str" in str(error)
    else:
        raise AssertionError("An unknown model was not reported")


def test_the_pipeline_counts_the_steps_it_runs():
    """
    The banners number the steps, so the count has to follow the selection
    rather than the eight steps the pipeline used to have.
    """
    module = block_module("TCoaRsePipeline")

    block = _pipeline_block({"models": "seq"})
    module.initial_tcoarse_pipeline(block)
    few = block.command

    block = _pipeline_block()
    module.initial_tcoarse_pipeline(block)
    many = block.command

    assert "[5/5] Final Output" in few
    assert "[11/11] Final Output" in many



def test_the_three_analyses_are_off_by_default():
    """
    --quality, --similarity and --consensus all default to false, so a plain
    run computes no metrics, no similarities and no pairwise DockQ.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block()

    module.initial_tcoarse_pipeline(block)
    command = block.command

    for script in ("process_folder.py", "quality_tier.py",
                   "similarities_af3.py", "pw_sim.py"):
        assert script not in command, script

    # ... and nothing is handed to the final step either
    assert "-qm " not in command
    assert "-sim_seq" not in command
    assert "-pw " not in command
    assert "-metric" not in command


def test_the_quality_analysis_runs_both_of_its_steps():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(
        {"quality": True},
        responses={"confidences": CONFIDENCE_HIT},
    )

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "process_folder.py" in command
    assert "quality_tier.py" in command
    # The tier table is what inference.nf hands to -qm, not the raw metrics
    assert "-qm " in command
    assert "_quality.csv" in command
    # ... and only then is a metric asked for
    assert "-metric ipsae_d0chn" in command


def test_the_similarity_and_consensus_analyses_are_independent():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"similarity": True, "consensus": True})

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "similarities_af3.py" in command
    assert "pw_sim.py" in command
    assert "-sim_seq" in command
    assert "-sim_str" in command
    assert "-pw " in command

    # Neither of them pulls in the quality steps
    assert "process_folder.py" not in command
    assert "-metric" not in command


def test_quality_without_confidence_files_is_refused():
    """
    inference.nf refuses --quality without --af3_dir, because the metrics come
    from the AlphaFold confidence files. A plain PDB folder has none, so the
    check is for the files rather than for a format the plugin does not ask for.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"quality": True})  # the remote finds nothing

    try:
        module.initial_tcoarse_pipeline(block)
    except Exception as error:
        assert "confidence" in str(error).lower()
    else:
        raise AssertionError("Quality without confidence files was not refused")


def test_the_confidence_check_only_runs_for_quality():
    """
    It is a remote command on the input folder, so it is not worth paying for
    when the analysis is off.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block()

    module.initial_tcoarse_pipeline(block)

    assert not [c for c in block.remote.commands if "confidences" in c]



def test_the_pipeline_takes_its_own_models_and_potential():
    """
    R6: every classifier, the potential and the embeddings may be supplied, in
    any combination, and anything left out falls back to the default.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={
        "str_model": "/data/mine/str.json",
        "bi_model": "/data/mine/bi.json",
        "potential": "/data/mine/pot_5",
        "energy_threshold": 5,
    })

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "-m /data/mine/str.json" in command
    assert "-m /data/mine/bi.json" in command
    assert "-pot /data/mine/pot_5" in command
    # The one that was not supplied still comes from the installation
    assert f"-m {TCOARSE_ROOT}/pretrained_models/tcoarse_seq.json" in command


def test_supplied_embeddings_replace_the_gpu_step():
    """
    R6: with an embeddings file there is nothing to generate, which is the
    whole point -- it is the only step that wants a GPU.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={
        "models": "seq",
        "embeddings_h5": "/data/mine/embeddings.h5",
    })

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "emb_generator.py" not in command
    assert "-emb /data/mine/embeddings.h5" in command


def test_the_threshold_needs_a_potential_and_a_contact_model():
    """
    R7: the threshold goes with the potential -- pot_7 is the 7 A one, and
    inference.nf hardcodes -t 7 to match it. Changing it only means something
    when a potential is supplied together with a classifier that reads
    contacts, so the structure or the bimodal one.
    """
    module = block_module("TCoaRsePipeline")

    # A potential and the structure classifier: allowed
    block = _pipeline_block(setup={
        "potential": "/data/mine/pot_5",
        "str_model": "/data/mine/str.json",
        "energy_threshold": 5,
        "models": "str",
    })
    module.initial_tcoarse_pipeline(block)
    assert "-t 5" in block.command

    # A potential and the bimodal classifier: allowed
    block = _pipeline_block(setup={
        "potential": "/data/mine/pot_5",
        "bi_model": "/data/mine/bi.json",
        "energy_threshold": 5,
        "models": "bi",
    })
    module.initial_tcoarse_pipeline(block)
    assert "-t 5" in block.command


def test_the_threshold_is_refused_without_a_potential():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={
        "str_model": "/data/mine/str.json",
        "energy_threshold": 5,
        "models": "str",
    })

    try:
        module.initial_tcoarse_pipeline(block)
    except Exception as error:
        assert "potential" in str(error).lower()
    else:
        raise AssertionError("A threshold without a potential was not refused")


def test_a_sequence_classifier_does_not_unlock_the_threshold():
    """
    R7 spells this one out: a sequence classifier reads no contacts at all, so
    supplying one and a potential still does not make the threshold meaningful.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={
        "potential": "/data/mine/pot_5",
        "seq_model": "/data/mine/seq.json",
        "energy_threshold": 5,
        "models": "seq",
    })

    try:
        module.initial_tcoarse_pipeline(block)
    except Exception as error:
        message = str(error).lower()
        assert "structure" in message or "bimodal" in message
    else:
        raise AssertionError("A sequence classifier unlocked the threshold")


def test_the_default_threshold_needs_no_potential():
    """
    Leaving it at 7 is what pot_7 is, so it is never refused.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block({"models": "str"})

    module.initial_tcoarse_pipeline(block)

    assert "-t 7" in block.command



def test_the_final_output_goes_to_the_outdir():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block()

    module.initial_tcoarse_pipeline(block)

    assert "-o final_results" in block.command


def test_the_intermediates_go_under_the_results_dir():
    """
    R8: the intermediates are the deletable half, so they have to sit
    somewhere that deleting is one command rather than a list of names.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block()

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "mkdir -p results" in command
    assert f"results/{BASENAME}_pdb" in command
    assert f"results/{BASENAME}_metadata.csv" in command
    # The staging folder is an intermediate as well, and not a small one
    assert "--staging-dir results/af3_staging" in command


def test_the_predictions_output_is_the_exported_table():
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={"open_results": False})

    module.initial_tcoarse_pipeline(block)

    os.makedirs("final_results", exist_ok=True)
    touch(os.path.join("final_results", "tcoarse_predictions.csv"))
    module.final_tcoarse_pipeline(block)

    assert block.outputs["predictions"].endswith(
        os.path.join("final_results", "tcoarse_predictions.csv")
    )
    assert block.outputs["final_dir"].endswith("final_results")


def test_the_intermediates_are_removed_last_and_only_on_request():
    module = block_module("TCoaRsePipeline")

    block = _pipeline_block()
    module.initial_tcoarse_pipeline(block)
    # pyDock clears its own scratch folders, which is not this
    assert "rm -rf results" not in block.command

    block = _pipeline_block(setup={"clean_results": True})
    module.initial_tcoarse_pipeline(block)
    command = block.command

    # After the deliverables are written, never before
    assert command.index("generate_final_output.py") < command.index(
        "rm -rf results"
    )


def test_pipeline_passes_one_chain_map_to_both_scripts():
    """
    Both scripts use TCRa:TCRb:peptide:MHC:B2M. The help in ca6dcf4 now
    agrees with the parser. Swapping the last two chains loses TCR-MHC contacts.
    """
    module = block_module("TCoaRsePipeline")

    af3_dir = touch("af3_outputs", directory=True)
    block = FakeBlock(
        inputs={"af3_dir": af3_dir},
        variables={"chain_map": "D:E:C:B:A"},
        config=base_config(),
        declared=["predictions"],
    )
    block.variables["setup_tcoarse"] = {
        "accepted_non_commercial": True,
        "accepted_af3_terms": True,
    }

    module.initial_tcoarse_pipeline(block)
    command = block.command

    assert "contact_maps.py" in command
    assert "-cm D:E:C:B:A" in command

    assert "energetic_scorer.py" in command
    assert "-chains D:E:C:B:A" in command


def test_pipeline_uploads_only_the_pydock_config():
    """
    The AF3 folder is used in place, by its absolute path on the machine that
    runs the job, so uploading it transfers gigabytes that nothing reads.
    """
    module = block_module("TCoaRsePipeline")

    af3_dir = touch("af3_outputs", directory=True)
    block = FakeBlock(
        inputs={"af3_dir": af3_dir},
        config=base_config(),
        declared=["predictions"],
    )
    block.variables["setup_tcoarse"] = {
        "accepted_non_commercial": True,
        "accepted_af3_terms": True,
    }

    module.initial_tcoarse_pipeline(block)

    assert block.uploads == ["pydock_config.yaml"]
    assert af3_dir not in block.uploads


# ==========================#

# ==========================#
# Running somewhere other than BSC
# ==========================#
def test_the_pydock_image_falls_back_to_the_one_in_the_checkout():
    """
    TCoaRse ships pydock/pydock.sif. Someone who cloned the repository already
    has the image, so making them paste its path is a setup step that exists
    only to be forgotten.
    """
    import tcoarse_utils  # type: ignore

    config = base_config()
    del config["tcoarse_pydock_sif"]

    block = FakeBlock(config=config)

    assert tcoarse_utils.pydock_sif(block) == os.path.join(
        TCOARSE_ROOT, "pydock", "pydock.sif"
    )

    # An explicit setting still wins
    block = FakeBlock(config=base_config())
    assert tcoarse_utils.pydock_sif(block) == "/opt/pydock/pydock.sif"


def test_the_partition_is_not_restricted_to_the_bsc_queues():
    """
    The queue names differ on every cluster. A closed list of MareNostrum's is
    what stops this plugin being installed anywhere else.
    """
    assert slurm_utils.partitionVariable.allowedValues in (None, [])

    ids = [variable.id for variable in slurm_utils.BSC_JOB_VARIABLES]
    assert "account" in ids
    assert "qos" in ids


def test_an_unknown_cluster_gets_a_plain_sbatch_array():
    """
    Every branch of the launcher names a BSC machine, and anything else was
    refused outright. A SLURM cluster it has never heard of gets a generic job
    array instead.
    """
    directory = tempfile.mkdtemp()
    cwd = os.getcwd()

    try:
        os.chdir(directory)

        slurm_utils.writeGenericSlurmScript(
            ["echo one", "echo two", "echo three"],
            script_name="calculation_script.sh",
            job_name="my_run",
            partition="compute",
            qos="normal",
            account="proj123",
            ntasks=2,
            cpus_per_task=4,
            gpus=1,
            time="12:00:00",
            modules=["singularity"],
            conda_env="/envs/tcoarse",
            exports=["TCOARSE_HOME=/opt/tcoarse"],
        )

        with open("calculation_script.sh", encoding="utf-8") as handle:
            script = handle.read()
    finally:
        os.chdir(cwd)
        shutil.rmtree(directory, ignore_errors=True)

    assert script.startswith("#!/bin/bash")
    assert "#SBATCH --job-name=my_run" in script
    assert "#SBATCH --partition=compute" in script
    assert "#SBATCH --qos=normal" in script
    assert "#SBATCH --account=proj123" in script
    assert "#SBATCH --time=12:00:00" in script
    assert "#SBATCH --ntasks=2" in script
    assert "#SBATCH --cpus-per-task=4" in script
    assert "#SBATCH --gres=gpu:1" in script

    # One array task per job, numbered from 1 as the body expects
    assert "#SBATCH --array=1-3" in script
    for index, job in enumerate(("echo one", "echo two", "echo three"), start=1):
        assert f'"$SLURM_ARRAY_TASK_ID" = "{index}"' in script
        assert job in script

    assert "module load singularity" in script
    assert "export TCOARSE_HOME=/opt/tcoarse" in script
    assert "/envs/tcoarse" in script


def test_the_generic_script_leaves_out_what_was_not_asked_for():
    """
    A directive with an empty value is a job that will not queue, so anything
    unset is left out rather than written blank.
    """
    directory = tempfile.mkdtemp()
    cwd = os.getcwd()

    try:
        os.chdir(directory)
        slurm_utils.writeGenericSlurmScript(
            ["echo one"],
            script_name="calculation_script.sh",
            job_name="my_run",
            partition="compute",
        )

        with open("calculation_script.sh", encoding="utf-8") as handle:
            script = handle.read()
    finally:
        os.chdir(cwd)
        shutil.rmtree(directory, ignore_errors=True)

    for absent in ("--qos", "--account", "--gres", "--cpus-per-task", "module load"):
        assert absent not in script, absent

    assert "#SBATCH --partition=compute" in script
    assert "#SBATCH --array=1-1" in script


def test_the_generic_script_refuses_a_walltime_slurm_cannot_read():
    """
    MareNostrum parses the walltime into bsc_calculations' (hours, minutes)
    and so refuses nonsense on the spot. A generic cluster takes the string as
    written, so a malformed one used to reach sbatch, after the upload, as
    "Invalid time specification". Found by the dry run in
    devtools/dry_run_generic_slurm.py.
    """
    directory = tempfile.mkdtemp()
    cwd = os.getcwd()

    try:
        os.chdir(directory)

        # Every format sbatch documents
        for accepted in ("30", "30:00", "12:00:00", "2-12", "2-12:30", "2-12:30:00"):
            slurm_utils.writeGenericSlurmScript(
                ["echo one"],
                script_name="calculation_script.sh",
                job_name="my_run",
                partition="compute",
                time=accepted,
            )

            with open("calculation_script.sh", encoding="utf-8") as handle:
                assert f"#SBATCH --time={accepted}" in handle.read(), accepted

        os.remove("calculation_script.sh")

        for refused in ("two hours", "12h", "", " 12:00:00 x"):
            if not refused:
                continue

            try:
                slurm_utils.writeGenericSlurmScript(
                    ["echo one"],
                    script_name="calculation_script.sh",
                    job_name="my_run",
                    partition="compute",
                    time=refused,
                )
            except Exception as error:
                assert "walltime" in str(error), refused
            else:
                raise AssertionError(f"'{refused}' was accepted")

        # Nothing was written for any of them
        assert not os.path.exists("calculation_script.sh")
    finally:
        os.chdir(cwd)
        shutil.rmtree(directory, ignore_errors=True)


def test_pydock_gets_a_temporary_folder_of_its_own():
    """
    worker_chunk.py puts its results in

        $TMPDIR/pydock_array_${SLURM_JOB_ID:-local}_<chunk>

    with exist_ok=True, never cleans it, and then tars everything it finds
    there. Off SLURM the job id is the literal "local", so every local run
    shares one folder and each archive carries every earlier run's complexes
    too. Found by running two layouts in a row: the second produced 110 energy
    rows for 55 models, 55 of them from the previous run.

    merge_energies joins on the TCoaRse energies, so the extra rows are dropped
    and the numbers come out right -- which is what makes this worth a test
    rather than a comment. Giving the step its own TMPDIR costs nothing and
    keeps it on whatever fast local disk the cluster set.
    """
    block = FakeBlock(config=base_config())
    command = tcoarse_steps.pydock_command(block, "pydock_config.yaml", "out.tar", 4)

    assert "TMPDIR" in command

    # Unique per run, not a fixed name, and under whatever TMPDIR already is
    assert "$$" in command
    assert "${TMPDIR:-/tmp}" in command

    # Made before the workers run and removed after the archive is packed
    tmp_line = next(i for i, l in enumerate(command.splitlines()) if "export TMPDIR" in l)
    worker_line = next(i for i, l in enumerate(command.splitlines()) if "worker_chunk.py" in l)
    tar_line = next(i for i, l in enumerate(command.splitlines()) if l.startswith("tar -cf"))
    cleanups = [i for i, l in enumerate(command.splitlines()) if 'rm -rf "$TCOARSE_PYDOCK_TMP"' in l]

    assert tmp_line < worker_line, "TMPDIR must be set before the workers start"
    assert any(i > tar_line for i in cleanups), "the folder must be removed after the archive"


def test_the_setup_check_reports_every_path_it_looked_at():
    """
    On a new machine the first failure is almost always a path: a missing
    checkout, the wrong python, no pyDock image. Learning that from one failed
    job -- after the upload, the queue and the traceback -- is the slowest way
    to find out.
    """
    module = block_module("CheckSetup")

    # The remote reports the python missing and everything else present
    block = FakeBlock(
        config=base_config(),
        declared=["report"],
        responses={"/opt/envs/tcoarse/bin/python": "MISSING"},
    )

    try:
        module.check_setup(block)
    except Exception as error:
        message = str(error)
    else:
        message = ""

    assert "/opt/envs/tcoarse/bin/python" in message, message


def test_the_setup_check_writes_a_report_when_everything_is_in_place():
    """
    A clean check leaves something behind, so the flow has an answer to show
    rather than only a green block.
    """
    module = block_module("CheckSetup")
    block = FakeBlock(config=base_config(), declared=["report"])

    module.check_setup(block)

    report = block.outputs["report"]
    assert os.path.exists(report)

    with open(report, encoding="utf-8") as handle:
        written = handle.read()

    assert TCOARSE_ROOT in written
    assert "/opt/envs/tcoarse/bin/python" in written


def test_a_step_that_writes_nothing_does_not_report_ok():
    """
    Job 50790688 (2026-12-29) wrote "3/15 Quality Metrics OK" after every
    seed had failed and no metrics CSV existed. The step exited 0 because
    process_folder.py swallows its per-seed errors, so `set -e` never fired
    and the next step died on the missing file instead.
    """
    module = block_module("TCoaRsePipeline")

    script = "\n".join(
        [
            "set -e",
            module._step(3, 15, "Quality Metrics", "true", "status.tsv",
                         produces=["results/metrics.csv"]),
        ]
    )

    done = subprocess.run(["/bin/sh", "-c", script], check=False,
                          capture_output=True, text=True)

    assert done.returncode != 0
    assert "results/metrics.csv" in done.stderr
    assert "Quality Metrics" in done.stderr
    assert not os.path.exists("status.tsv")


def test_a_step_that_writes_an_empty_output_does_not_report_ok():
    """
    A header-only CSV is the same failure wearing a hat: pandas reads it,
    the next step gets zero rows, and nothing says why.
    """
    module = block_module("TCoaRsePipeline")

    script = "\n".join(
        [
            "set -e",
            module._step(3, 15, "Quality Metrics",
                         "mkdir -p results && : > results/metrics.csv",
                         "status.tsv", produces=["results/metrics.csv"]),
        ]
    )

    done = subprocess.run(["/bin/sh", "-c", script], check=False,
                          capture_output=True, text=True)

    assert done.returncode != 0
    assert not os.path.exists("status.tsv")


def test_a_step_that_writes_its_output_reports_ok():
    module = block_module("TCoaRsePipeline")

    script = "\n".join(
        [
            "set -e",
            module._step(3, 15, "Quality Metrics",
                         "mkdir -p results && echo id,pdockq > results/metrics.csv",
                         "status.tsv", produces=["results/metrics.csv"]),
        ]
    )

    subprocess.run(["/bin/sh", "-c", script], check=True,
                   capture_output=True, text=True)

    with open("status.tsv", encoding="utf-8") as handle:
        assert handle.read() == "3/15\tQuality Metrics\tOK\n"


def test_a_step_with_no_declared_output_is_unchanged():
    """
    Steps whose product is a folder, a tarball or several files keep the
    plain wrapper: the guard is only claimed where a single file is known.
    """
    module = block_module("TCoaRsePipeline")

    script = "\n".join(["set -e", module._step(1, 15, "Copy Models", "true", "status.tsv")])

    subprocess.run(["/bin/sh", "-c", script], check=True, capture_output=True, text=True)

    with open("status.tsv", encoding="utf-8") as handle:
        assert handle.read() == "1/15\tCopy Models\tOK\n"


def test_the_pipeline_guards_the_outputs_of_the_optional_analyses():
    """
    The three optional analyses are the ones that broke, and every one of
    them hands a file to a later step.
    """
    module = block_module("TCoaRsePipeline")
    block = _pipeline_block(setup={"quality": True, "similarity": True,
                                   "consensus": True},
                            responses={"confidences": CONFIDENCE_HIT})

    module.initial_tcoarse_pipeline(block)
    command = block.command

    for name, produced in [
        ("Quality Metrics", "_metrics.csv"),
        ("Quality Tier", "_quality.csv"),
        ("AF3 Similarities", "sim_seq.csv"),
        ("Replica Consensus", "_pairwise_dockq.csv"),
    ]:
        step = command.split(f"] {name} ##########")[1].split("##########")[0]
        assert "test -s" in step, name
        assert produced in step.split("test -s")[1].splitlines()[0], name
        # The guard has to come before the line that claims success
        assert step.index("test -s") < step.index("\tOK"), name


def _rejected_pipeline(setup, message, **kwargs):
    block = _pipeline_block(setup=setup, **kwargs)
    try:
        block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
    except ValueError as error:
        assert message.lower() in str(error).lower(), str(error)
        assert block.launched is None
        return
    raise AssertionError(f"Pipeline accepted {setup}")


def test_pipeline_rejects_unsafe_or_overlapping_output_folders():
    Path("linked").symlink_to(Path.cwd().parent, target_is_directory=True)
    for intermediate, final in [
        ("run", "run"), ("run", "run/final"), ("run/work", "run"),
        (".", "final"), ("../work", "final"), ("work", "/tmp/out"),
        ("linked/work", "final"), ("work", "linked/final"),
        ("af3_outputs", "final"), ("work", "tcoarse_assets"),
        ("work other", "final"), ("work", "a/../final"),
    ]:
        _rejected_pipeline(
            dict(results_dir=intermediate, outdir=final, clean_results=True), "folder"
        )


def test_cleanup_preserves_unrelated_files_and_predictions():
    block = _pipeline_block(setup=dict(
        results_dir="run/work", outdir="run/final", clean_results=True,
    ))
    block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
    keep = Path("run/work/notes")
    keep.parent.mkdir(parents=True)
    keep.write_text("keep")
    prediction = Path(block.extraData["predictions"])
    prediction.parent.mkdir(parents=True)
    prediction.write_text("result")
    touch(block.extraData["metadata_csv"])
    touch(block.extraData["pdb_dir"], directory=True)
    extracted = Path(block.extraData["pydock_tar"]).with_suffix("")
    extracted.mkdir()
    (extracted / "model.ene").write_text("energy")
    cleanup = block.command.split('echo "Removing the intermediates', 1)[1].split("\n", 1)[1]
    subprocess.run(["sh", "-ec", cleanup], check=True)
    assert keep.read_text() == "keep" and prediction.read_text() == "result"
    assert not Path(block.extraData["metadata_csv"]).exists()
    assert not Path(block.extraData["pdb_dir"]).exists()
    assert not extracted.exists()


def test_rerun_separates_old_model_directories():
    block = _pipeline_block(setup={"models": "str"})
    block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
    previous = Path(block.extraData["pdb_dir"])
    previous.mkdir(parents=True)
    (previous / "old.pdb").write_text("old")
    stale = Path("final_results/model_quality_metrics.csv")
    stale.parent.mkdir()
    stale.write_text("obsolete")
    preamble = block.command.split('echo "##########', 1)[0]
    subprocess.run(["sh", "-ec", preamble], check=True)
    assert not previous.exists() and not stale.exists()
    assert next(Path.cwd().glob(".tcoarse-previous.*/model_quality_metrics.csv")).is_file()
    assert next(Path.cwd().glob(".tcoarse-previous.*/*/old.pdb")).read_text() == "old"


def test_stale_step_outputs_cannot_pass_a_rerun():
    module = block_module("TCoaRsePipeline")
    Path("old.csv").write_text("stale")
    step = module._step(1, 1, "Similarity", "echo fresh > new.csv",
                        "status.tsv", ["new.csv", "old.csv"])
    failure = subprocess.run(["sh", "-ec", step], capture_output=True, text=True)
    assert failure.returncode and "old.csv" in failure.stderr
    assert not Path("status.tsv").exists()


def test_pipeline_validates_every_selected_contact_model():
    for models, override in [
        ("str,bi", "str_model"), ("str,seq,bi", "bi_model"),
        ("str", "bi_model"), ("bi", "str_model"),
    ]:
        _rejected_pipeline({
            "models": models, "energy_threshold": 5, "potential": "/pot_5",
            override: "/custom.json",
        }, "classifier")


def test_explicit_empty_selection_cannot_start_all_models():
    for selection in ("", "  ", ",", None):
        _rejected_pipeline({"models": selection}, "at least one")
    _rejected_pipeline({}, "at least one", variables={"models": ""})


def test_legacy_structure_model_and_explicit_replacement():
    for extra, expected in [
        ({}, "/legacy.json"),
        ({"str_model": "/new.json"}, "/new.json"),
        ({"str_model": ""}, "/opt/tcoarse/pretrained_models/tcoarse_str.json"),
    ]:
        block = _pipeline_block(setup={"models": "str", "model": "/legacy.json", **extra})
        block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
        assert f"-m {expected} " in block.command


def test_gpu_count_is_a_real_combined_block_variable():
    block = block_module("TCoaRsePipeline").tcoarsePipelineBlock.copy()
    assert "gpus" in block.variables
    block._updateVariables({"gpus": 2})
    assert block.variables["gpus"] == 2
    _rejected_pipeline({}, "GPU count", variables={"gpus": -1})


def test_remote_stages_only_selected_uploaded_assets():
    from unittest.mock import patch

    root = Path("tcoarse_assets").absolute()
    potential = root / "archive" / "pot_5"
    potential.mkdir(parents=True)
    (potential / "weights").write_text("potential")
    (root / "unused.json").write_text("unused")
    (root / "my model.json").write_text("classifier")
    block = _pipeline_block(setup={
        "models": "str,seq", "str_model": str(root / "my model.json"),
        "seq_model": "/cluster/seq.json", "bi_model": str(root / "unused.json"),
        "potential": str(potential), "energy_threshold": 5,
    })
    block.remote.isLocal = False
    module = block_module("TCoaRsePipeline")

    def record(block, command, upload):
        import shlex
        files = [Path(p) for p in upload if Path(p).is_dir()]
        assert len(files) == 1
        assert {p.read_text() for p in files[0].rglob("*") if p.is_file()} == {
            "classifier", "potential"
        }
        for script, flag, content in [
            ("predictor_tcoarse_str.py", "-m", "classifier"),
            ("energetic_scorer.py", "-pot", "potential"),
        ]:
            args = shlex.split(next(line for line in command.splitlines() if script in line))
            path = Path(args[args.index(flag) + 1])
            assert not path.is_absolute() and path.is_relative_to(files[0])
            assert (path / "weights" if path.is_dir() else path).read_text() == content
        assert "-m /cluster/seq.json" in command
        assert str(root) not in command

    with patch.object(module, "launch", side_effect=record) as launch:
        module.initial_tcoarse_pipeline(block)
        launch.assert_called_once()
    assert (root / "unused.json").read_text() == "unused"


def test_remote_missing_upload_fails_before_submission():
    block = _pipeline_block(setup={
        "models": "seq", "seq_model": str(Path("tcoarse_assets/missing.json").absolute()),
    })
    block.remote.isLocal = False
    try:
        block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
    except ValueError as error:
        assert "missing.json" in str(error) and block.launched is None
    else:
        raise AssertionError("Missing classifier accepted")


def test_remote_refuses_local_af3_upload_after_remote_change():
    block = _pipeline_block(setup={"af3_dir": str(Path("af3_upload/set").absolute())})
    block.inputs.clear()
    block.remote.isLocal = False
    try:
        block_module("TCoaRsePipeline").initial_tcoarse_pipeline(block)
    except ValueError as error:
        assert "AF3" in str(error) and not block.launched
    else:
        raise AssertionError("A local AF3 upload was sent as a remote path")


# ==========================#
# Runner
# ==========================#
def main():
    tests = [
        value
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]

    failures = []

    for test in tests:
        setup_function(test)
        try:
            test()
            print(f"PASS {test.__name__}")
        except Exception as error:  # pylint: disable=broad-except
            import traceback

            failures.append((test.__name__, error))
            print(f"FAIL {test.__name__}: {error}")
            traceback.print_exc()
        finally:
            teardown_function(test)

    print(f"\n{len(tests) - len(failures)}/{len(tests)} tests passed")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
