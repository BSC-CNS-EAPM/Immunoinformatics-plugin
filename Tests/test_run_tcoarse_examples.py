"""
Tests for the example harness, devtools/run_tcoarse_examples.py.

The harness is what will run the ESMC path on MareNostrum, so the three things
that decide whether that run means anything are checked here rather than
discovered on the cluster: that the bimodal step exists at all, that the ESMC
weights override is actually written and placed on the job's PYTHONPATH, and
that the device is not hardcoded.

Every test runs the harness with --dry-run, so no TCoaRse script executes and
no input folder has to exist. What is inspected is the commands it prints.

Run it with the environment that provides HorusAPI (the `horus` conda env):

    python Tests/test_run_tcoarse_examples.py
    # or
    python -m pytest Tests/test_run_tcoarse_examples.py -vv

Set HORUS_PATH to point at a Horus checkout other than ~/GitHub/horus.
"""

import os
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(REPO_ROOT, "devtools", "run_tcoarse_examples.py")
HORUS_DIR = os.environ.get("HORUS_PATH", os.path.expanduser("~/GitHub/horus"))

# Stand-ins. --dry-run executes nothing, so neither has to exist.
TCOARSE_ROOT = "/opt/tcoarse"
WEIGHTS = "/gpfs/projects/bsc72/weights/ESMC-6B"

_work = None


def setup_function(_function=None):
    global _work
    _work = tempfile.mkdtemp(prefix="harness_test_")


def teardown_function(_function=None):
    shutil.rmtree(_work, ignore_errors=True)


def harness(*arguments):
    """
    Run the harness in a work folder of its own and return its output.

    A non-zero exit is the test's business to assert on, not this helper's: a
    dry run that rejects an argument exits 2, and that is what some of these
    tests are about.
    """
    environment = dict(os.environ, HORUS_PATH=HORUS_DIR)

    result = subprocess.run(
        [
            sys.executable,
            HARNESS,
            "--layout",
            "test_af3",
            "--dry-run",
            "--work",
            _work,
            "--tcoarse",
            TCOARSE_ROOT,
            *arguments,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
    )

    return result.stdout + result.stderr


def shim_path():
    return os.path.join(_work, "tcoarse_config", "config.py")


# ==========================#
# The bimodal step
# ==========================#
def test_the_bimodal_step_exists_and_reads_both_inputs():
    output = harness("--steps", "bi")

    assert "predictor_tcoarse_bi.py" in output, output
    # The bimodal predictor is the one that takes both the merged energies and
    # the embeddings; a command missing either is not the bimodal step.
    assert "-df " in output and "-emb " in output, output
    assert "tcoarse_bi.json" in output, output


def test_the_esmc_group_runs_every_step_the_bimodal_one_needs():
    output = harness("--steps", "esmc")

    for script in (
        "cp_models.py",
        "metadata_from_str.py",
        "contact_maps.py",
        # Not run_pydock.py: the plugin drives pyDock through its own chunk
        # scripts, because run_pydock.py hardcodes chunk_id to 0.
        "worker_chunk.py",
        "energetic_scorer.py",
        "merge_energies.py",
        "emb_generator.py",
        "predictor_tcoarse_str.py",
        "predictor_tcoarse_seq.py",
        "predictor_tcoarse_bi.py",
        "generate_final_output.py",
    ):
        assert script in output, f"{script} missing from the esmc group\n{output}"


def test_final_output_is_given_the_bimodal_predictions():
    output = harness("--steps", "esmc")

    assert "-tcoarse_bi " in output, output


def test_final_output_is_not_given_predictions_the_run_did_not_produce():
    output = harness("--steps", "copy,metadata,contacts,pydock,scorer,merge,str,final")

    assert "-tcoarse_str " in output, output
    assert "-tcoarse_bi " not in output, output
    assert "-esmc " not in output, output


# ==========================#
# The ESMC weights override
# ==========================#
def test_the_weights_override_is_written_and_put_on_the_pythonpath():
    output = harness("--steps", "embeddings", "--esmc-weights", WEIGHTS)

    # The shim only takes effect if the scripts import it before TCoaRse's own
    # config, which is what this prefix is for.
    assert "PYTHONPATH=tcoarse_config:$PYTHONPATH" in output, output

    with open(shim_path(), encoding="utf-8") as handle:
        shim = handle.read()

    assert f'ESMC_DIR = "{WEIGHTS}"' in shim, shim
    # It re-exports the real configuration rather than replacing it, or every
    # other path the scripts import would be gone.
    assert os.path.join(TCOARSE_ROOT, "src", "config.py") in shim, shim


def test_the_header_names_the_weights_the_run_will_use():
    output = harness("--steps", "embeddings", "--esmc-weights", WEIGHTS)

    # Printed with the other settings, before any command: reading a log of a
    # cluster run should not require parsing a command line to learn which
    # weights it was pointed at.
    header = "\n".join(output.splitlines()[:12])

    assert f"ESMC weights: {WEIGHTS}" in header, header


def test_without_weights_the_override_is_not_exercised_and_says_so():
    output = harness("--steps", "embeddings")

    assert "PYTHONPATH=tcoarse_config" not in output, output
    assert "shim not exercised" in output, output
    assert not os.path.exists(shim_path()), "the shim was written without being asked for"


def test_the_override_is_not_written_for_a_run_that_does_not_embed():
    output = harness("--steps", "copy", "--esmc-weights", WEIGHTS)

    assert not os.path.exists(shim_path()), output


# ==========================#
# Normalization
# ==========================#
def test_embeddings_are_not_normalized_by_default():
    """
    inference.nf generates them un-normalized and the blocks match it, so the
    harness must not quietly differ from the thing it is checking.
    """
    output = harness("--steps", "embeddings")

    assert "emb_generator.py" in output, output
    assert " -norm" not in output, output


def test_the_normalized_flag_reaches_the_command():
    output = harness("--steps", "embeddings", "--normalized")

    assert " -norm" in output, output


# ==========================#
# The device
# ==========================#
def test_the_device_reaches_the_embeddings_command():
    output = harness("--steps", "embeddings", "--device", "cpu")

    assert " -d cpu" in output, output


def test_the_device_defaults_to_cuda():
    output = harness("--steps", "embeddings")

    assert " -d cuda" in output, output


# ==========================#
# Running where Horus is not installed
# ==========================#
def test_it_runs_without_the_horus_server_stack():
    """
    The cluster has no Horus: only HorusAPI and Server are staged, and the
    interpreter that runs the harness has pydantic but not flask, socketio or
    pywebview. Importing the plugin's configuration constructs a PluginConfig,
    which imports Server.RemotesManager for one constant, so without a stand-in
    the harness cannot build a single command there.
    """
    environment = dict(os.environ, HORUS_PATH=HORUS_DIR)
    # Hide the one import that drags in the server stack, leaving HorusAPI
    # itself importable, exactly as on the cluster.
    environment["TCOARSE_HARNESS_NO_SERVER"] = "1"

    result = subprocess.run(
        [
            sys.executable, HARNESS, "--layout", "test_af3", "--dry-run",
            "--work", _work, "--tcoarse", TCOARSE_ROOT, "--steps", "bi",
        ],
        capture_output=True, text=True, timeout=120, env=environment,
    )

    output = result.stdout + result.stderr

    # Announced, not silent: a harness that quietly substitutes part of the
    # runtime it is meant to be exercising would be lying about what it ran.
    assert "Horus server stack unavailable" in output, output
    assert "predictor_tcoarse_bi.py" in result.stdout, output
    assert "ModuleNotFoundError" not in result.stderr, result.stderr


def test_the_stub_is_not_used_when_horus_is_installed():
    output = harness("--steps", "bi")

    assert "Horus server stack unavailable" not in output, output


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
