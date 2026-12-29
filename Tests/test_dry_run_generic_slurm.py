"""
Tests for the generic-SLURM dry run, devtools/dry_run_generic_slurm.py.

The harness renders what the plugin would submit to a cluster outside the BSC,
by running the real combined block and the real launcher against a fake
remote. Running it here keeps the generic dispatch exercised on every test
run, on the whole path rather than on `writeGenericSlurmScript` alone, until
somebody can point it at a real non-BSC cluster.

Nothing is submitted and nothing is executed: the remote records.

Run it with the environment that provides HorusAPI (the `horus` conda env):

    python -m pytest Tests/test_dry_run_generic_slurm.py -vv

Set HORUS_PATH to point at a Horus checkout other than ~/GitHub/horus.
"""

import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(REPO_ROOT, "devtools", "dry_run_generic_slurm.py")
HORUS_DIR = os.environ.get("HORUS_PATH", os.path.expanduser("~/GitHub/horus"))


def harness(*arguments):
    """
    Run the harness and return (exit code, output).
    """
    result = subprocess.run(
        [sys.executable, HARNESS, *arguments],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=dict(os.environ, HORUS_PATH=HORUS_DIR),
        check=False,
    )

    return result.returncode, result.stdout + result.stderr


def test_an_unknown_host_renders_a_script_that_passes_every_check():
    """
    The harness is only worth anything if it fails when the script is wrong,
    so its exit code is what is asserted, not its wording.
    """
    code, output = harness()

    assert "Generating generic SLURM jobs" in output, output
    assert "checks passed" in output, output
    assert code == 0, output


def test_the_block_settings_reach_the_directives():
    """
    The point of the generic path: a cluster that wants a QoS, an account, a
    walltime and GPUs gets them, from the block's own variables.
    """
    code, output = harness(
        "--host", "login01.hpc.example.edu",
        "--partition", "gpu",
        "--qos", "normal",
        "--account", "proj123",
        "--walltime", "02:00:00",
        "--gpus", "1",
        "--quality", "--similarity", "--consensus",
        "--env", "TCOARSE_CACHE=/scratch/cache",
    )

    assert code == 0, output

    for directive in (
        "#SBATCH --partition=gpu",
        "#SBATCH --qos=normal",
        "#SBATCH --account=proj123",
        "#SBATCH --time=02:00:00",
        "#SBATCH --gres=gpu:1",
        "#SBATCH --array=1-1",
    ):
        assert directive in output, directive

    # The analyses asked for are in the job the script carries
    assert "15 steps" in output, output
    assert "export TCOARSE_CACHE=/scratch/cache" in output, output


def test_nothing_is_submitted_and_no_bsc_default_is_assumed():
    """
    A dry run must reach the submission and not perform it, and the script
    must carry nothing of MareNostrum's conventions -- the bsc72 account
    above all, which bsc_calculations fills in by itself.
    """
    code, output = harness("--partition", "compute")

    assert code == 0, output
    assert "Submitted (not really)" in output, output
    assert "bsc72" not in output, output


def test_a_bad_walltime_is_refused_before_anything_is_written():
    """
    The launcher parses HH:MM:SS. A value it cannot read must stop the run
    with a message about the walltime, not reach the cluster.
    """
    code, output = harness("--walltime", "two hours")

    assert code != 0, output
    assert "walltime" in output.lower(), output
