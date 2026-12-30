#!/usr/bin/env python3
"""
Render what the plugin would submit to a SLURM cluster that is not at the BSC.

The launcher used to dispatch on hostname through `bsc_calculations`, one
module per BSC machine, and refuse everything else. It now writes a plain
`sbatch` job array itself for a host it does not recognise
(`slurm_utils.writeGenericSlurmScript`). Checking that on a real cluster needs
a real account somewhere outside the BSC; this harness checks everything that
does not: that an unknown host reaches the generic writer at all, and that the
script it writes is one SLURM would accept.

It runs the **real** combined TCoaRse block action and the **real**
`launchCalculationAction` against a fake Horus remote, so the whole path a
submission takes is exercised -- the block building its 15 steps, the launcher
reading the block's variables, the dispatch choosing a branch, the script being
written. Only the cluster is fake: the remote records `mkdir`, the uploads and
the `sbatch` instead of performing them, and nothing leaves the machine.

    # the default: a host the plugin has never heard of
    python devtools/dry_run_generic_slurm.py

    # a GPU partition, walltime and account, with the three analyses on
    python devtools/dry_run_generic_slurm.py \
        --host login01.hpc.example.edu --partition gpu --qos normal \
        --account proj123 --walltime 02:00:00 --gpus 1 \
        --quality --similarity --consensus

    # what a MareNostrum host does instead (needs bsc_calculations installed)
    python devtools/dry_run_generic_slurm.py --host glogin1.bsc.es

Run it with the environment that provides HorusAPI (the `horus` conda env), as
with Tests/test_tcoarse_blocks.py. Set HORUS_PATH for a Horus checkout other
than ~/GitHub/horus.

It prints the rendered script and the transcript of what would have been done
on the remote, then checks the script and exits non-zero if any check fails.
"""

import argparse
import contextlib
import glob
import importlib
import os
import shutil
import sys
import tempfile
import types

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUDE_DIR = os.path.join(REPO_ROOT, "Immunoinformatics", "Include")
HORUS_DIR = os.environ.get("HORUS_PATH", os.path.expanduser("~/GitHub/horus"))

sys.path.insert(0, HORUS_DIR)
sys.path.insert(0, INCLUDE_DIR)

# The hosts the launcher knows: anything else is what this harness is about.
BSC_HOSTS = ("glogin", "alogin", "nord", "amdlogin", "mt1.bsc.es")


def _load_bsc_calculations() -> str:
    """
    Make `import bsc_calculations` work, or stub it so the BSC path is loud.

    `setup_bsc_calculations_based_on_horus_remote` imports it before it
    chooses a branch, so even the generic path needs the name to resolve. It
    ships in the plugin's `deps/`, which Horus puts on the path at runtime and
    a bare checkout does not have. Where it is missing, a stub stands in whose
    every attribute raises: the generic path touches none of them, and a run
    that takes a BSC branch says so instead of failing obscurely.
    """
    for site_packages in sorted(
        glob.glob(
            os.path.join(
                REPO_ROOT, "Immunoinformatics", "deps", "lib", "python*", "site-packages"
            )
        )
    ):
        sys.path.insert(0, site_packages)

    try:
        import bsc_calculations  # noqa: F401

        return f"real ({bsc_calculations.__file__})"
    except ImportError:
        pass

    class _Absent(types.ModuleType):
        def __getattr__(self, name):
            raise Exception(
                f"This run reached bsc_calculations.{name}, so it took a BSC "
                "branch, not the generic one. Install the plugin's "
                "dependencies to render a BSC script here."
            )

    sys.modules["bsc_calculations"] = _Absent("bsc_calculations")

    return "stubbed (not installed)"


BSC_CALCULATIONS = _load_bsc_calculations()

import slurm_utils  # noqa: E402  (imported after the sys.path setup above)

PIPELINE = importlib.import_module("Blocks.TCoaRse.TCoaRsePipeline")


# ==========================#
# A Horus runtime that records instead of acting
# ==========================#
class DryRunRemote:
    """
    Stands in for the Horus remote: records, answers, sends nothing.
    """

    def __init__(self, name: str, host: str, work_dir: str, confidences: bool):
        self.name = name
        self.host = host
        self.isLocal = False
        self.workDir = work_dir
        self.transcript = []
        self.uploaded = []
        self.submitted = []
        self._confidences = confidences

    def command(self, command, timeout=None, **kwargs):
        self.transcript.append(f"command: {command}")

        # The quality analysis refuses an input with no AlphaFold confidence
        # files, and asks the remote for one. Answer as the real input would.
        if "confidences" in command:
            return (
                f"{self.workDir}/af3_outputs/tcr_17/seed-1_sample-0/"
                "tcr_17_confidences.json\n"
                if self._confidences
                else ""
            )

        if "| wc -l" in command:
            return "3\n"

        return ""

    def sendData(self, source, destination):
        name = os.path.basename(str(source).rstrip("/"))
        self.uploaded.append(name)
        self.transcript.append(f"upload:  {source} -> {destination}")

        # The real remote answers with the path of what it just wrote, which
        # is what the launcher then hands to sbatch
        return os.path.join(destination, name)

    def getData(self, source, destination):
        return source

    def submitJob(self, script_path, changeDir=True):
        self.submitted.append(script_path)
        self.transcript.append(f"sbatch:  {script_path}")
        return "1234567"

    @contextlib.contextmanager
    def cd(self, directory):
        self.transcript.append(f"cd:      {directory}")
        yield


class DryRunFlow:
    name = "tcoarse_dry_run"
    path = ""
    savedID = "dryrun"


class DryRunBlock:
    """
    Minimal stand-in for the SlurmBlock the action is handed.
    """

    def __init__(self, inputs, variables, config, remote, declared):
        self.inputs = inputs
        self.variables = variables
        self.config = config
        self.extraData = {}
        self.remote = remote
        self.flow = DryRunFlow()
        self.pluginDir = REPO_ROOT
        self._declared = list(declared)
        self._outputValues = {}

    @property
    def outputs(self):
        return {name: self._outputValues.get(name) for name in self._declared}

    def setOutput(self, output_id, value):
        if output_id not in self._declared:
            raise Exception(f"Output ID '{output_id}' not found.")

        self._outputValues[output_id] = value


# ==========================#
# The run
# ==========================#
def build_block(args, work_dir: str) -> DryRunBlock:
    """
    The block as the setup page would have left it, on `args.host`.
    """
    af3_dir = os.path.join(work_dir, "af3_outputs")
    os.makedirs(af3_dir, exist_ok=True)

    remote = DryRunRemote(args.remote_name, args.host, work_dir, args.quality)

    variables = {
        "script_name": "calculation_script.sh",
        "partition": args.partition,
        "qos": args.qos,
        "account": args.account,
        "walltime": args.walltime,
        "cpus": args.cpus,
        "cpus_per_task": args.cpus_per_task,
        "environment_list": [
            {"environment_key": key, "environment_value": value}
            for key, value in (
                item.split("=", 1) for item in args.env
            )
        ],
        "remove_folder_on_finish": False,
        "setup_tcoarse": {
            "accepted_non_commercial": True,
            "accepted_af3_terms": True,
            "af3_dir": af3_dir,
            "models": args.models,
            "quality": args.quality,
            "similarity": args.similarity,
            "consensus": args.consensus,
            "open_results": False,
        },
    }

    if args.gpus is not None:
        variables["gpus"] = args.gpus

    config = {
        "tcoarse_dir": args.tcoarse_dir,
        "tcoarse_python": args.tcoarse_python,
        "tcoarse_pydock_sif": os.path.join(args.tcoarse_dir, "pydock", "pydock.sif"),
        "tcoarse_conda_env": args.conda_env,
        "tcoarse_modules": args.modules,
    }

    declared = PIPELINE.tcoarsePipelineBlock.copy()
    declared._updateVariables(variables)
    return DryRunBlock(
        inputs={"af3_dir": af3_dir},
        variables=declared.variables,
        config=config,
        remote=remote,
        declared=["predictions", "final_dir"],
    )


def checks(script: str, args) -> list:
    """
    What SLURM, and the rest of this module, need of the written script.

    Returns (passed, description) pairs. The point is not to restate the
    writer -- its unit tests do that -- but to check the script that a real
    block, with real settings, really produced.
    """
    body_branches = script.count('"$SLURM_ARRAY_TASK_ID" = "')
    directives = [
        line for line in script.splitlines() if line.startswith("#SBATCH")
    ]
    preamble = script.splitlines()

    results = [
        (script.startswith("#!/bin/bash\n"), "starts with a shebang"),
        (bool(directives), "carries #SBATCH directives"),
        (
            all(line.startswith("#SBATCH") or line == "#!/bin/bash"
                for line in preamble[: len(directives) + 1]),
            "every directive sits in the header, before the first command",
        ),
        (
            not any(line.rstrip().endswith("=") for line in directives),
            "no directive is written with an empty value",
        ),
        (f"#SBATCH --array=1-{body_branches}" in script,
         f"the array range matches the {body_branches} job(s) in the body"),
        (body_branches >= 1, "the body dispatches on SLURM_ARRAY_TASK_ID"),
        ("--output=" in script and "--error=" in script,
         "the job writes an .out and an .err"),
        ("bsc72" not in script,
         "no BSC account is assumed"),
        ("module purge" not in script or args.modules,
         "no module tree is assumed"),
    ]

    for flag, value, name in (
        ("--partition=", args.partition, "partition"),
        ("--qos=", args.qos, "QoS"),
        ("--account=", args.account, "account"),
        ("--time=", args.walltime, "walltime"),
        ("--cpus-per-task=", args.cpus_per_task, "CPUs per task"),
    ):
        if value:
            results.append(
                (f"#SBATCH {flag}{value}" in script, f"the {name} is passed as asked")
            )
        else:
            results.append(
                (flag not in script, f"no {name} is written when none was given")
            )

    if args.gpus:
        results.append(
            (f"#SBATCH --gres=gpu:{args.gpus}" in script, "the GPUs are requested")
        )
    else:
        results.append(("--gres" not in script, "no GPUs are requested"))

    if args.conda_env:
        results.append(
            (f'. "{args.conda_env}/bin/activate"' in script,
             "the environment is activated by sourcing it, not `conda activate`"),
        )

    for item in args.env:
        results.append((f"export {item}" in script, f"'{item}' is exported"))

    # The environment the block was given must be exported before the body
    first_branch = script.find('"$SLURM_ARRAY_TASK_ID"')
    for item in args.env:
        position = script.find(f"export {item}")
        results.append(
            (0 <= position < first_branch, f"'{item}' is exported before the jobs"),
        )

    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render the generic SLURM script for a non-BSC cluster.",
    )
    parser.add_argument("--host", default="login01.hpc.example.edu",
                        help="the remote's hostname (default: a non-BSC one)")
    parser.add_argument("--remote-name", default="example-cluster",
                        help="the name of the Horus remote")
    parser.add_argument("--partition", default="compute")
    parser.add_argument("--qos", default=None)
    parser.add_argument("--account", default=None)
    parser.add_argument("--walltime", default=None, help="HH:MM:SS")
    parser.add_argument("--cpus", type=int, default=1)
    parser.add_argument("--cpus-per-task", type=int, default=20)
    parser.add_argument("--gpus", type=int, default=None)
    parser.add_argument("--models", default="str,seq,bi")
    parser.add_argument("--quality", action="store_true")
    parser.add_argument("--similarity", action="store_true")
    parser.add_argument("--consensus", action="store_true")
    parser.add_argument("--conda-env", default="/opt/envs/tcoarse")
    parser.add_argument("--modules", default=None,
                        help="comma-separated, as the plugin configuration takes them")
    parser.add_argument("--tcoarse-dir", default="/opt/tcoarse")
    parser.add_argument("--tcoarse-python", default="/opt/envs/tcoarse/bin/python")
    parser.add_argument("--env", action="append", default=[], metavar="KEY=VALUE",
                        help="an environment variable, as the block's list takes it")
    parser.add_argument("--keep", action="store_true",
                        help="leave the work folder in place")
    args = parser.parse_args()

    for item in args.env:
        if "=" not in item:
            parser.error(f"--env takes KEY=VALUE, not '{item}'")

    known = [host for host in BSC_HOSTS if host in args.host]

    print(f"Host:               {args.host}")
    print(f"Remote:             {args.remote_name}")
    print(f"Dispatch expected:  {'a BSC branch' if known else 'the generic writer'}")
    print(f"bsc_calculations:   {BSC_CALCULATIONS}")
    print()

    work_dir = tempfile.mkdtemp(prefix="tcoarse_dry_run_")
    original = os.getcwd()

    try:
        os.chdir(work_dir)
        block = build_block(args, work_dir)

        print("=" * 72)
        print("The block builds its command and the launcher dispatches")
        print("=" * 72)
        PIPELINE.initial_tcoarse_pipeline(block)

        script_name = block.variables["script_name"]

        if not os.path.isfile(script_name):
            print(f"\nNo '{script_name}' was written.")
            return 1

        with open(script_name, encoding="utf-8") as handle:
            script = handle.read()

        print()
        print("=" * 72)
        print(f"{script_name}, as it would be uploaded")
        print("=" * 72)
        print(script)

        print("=" * 72)
        print("What would have happened on the remote")
        print("=" * 72)
        for line in block.remote.transcript:
            print(f"  {line}")

        if known:
            print(
                f"\n'{args.host}' is a BSC host, so this took a BSC branch. "
                "The checks below describe the generic script and do not apply."
            )
            return 0

        print()
        print("=" * 72)
        print("Checks")
        print("=" * 72)

        results = checks(script, args)
        failed = 0

        for passed, description in results:
            print(f"  {'PASS' if passed else 'FAIL'}  {description}")
            failed += not passed

        print()
        print(f"{len(results) - failed}/{len(results)} checks passed.")

        if not block.remote.submitted:
            print("The job was never submitted, which a dry run must not do.")
            return 1

        print(f"Submitted (not really): {block.remote.submitted[0]}")

        return 1 if failed else 0

    finally:
        os.chdir(original)

        if args.keep:
            print(f"\nWork folder kept at {work_dir}")
        else:
            shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
