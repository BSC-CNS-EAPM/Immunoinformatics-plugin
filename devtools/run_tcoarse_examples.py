#!/usr/bin/env python3
"""
Run the commands the plugin builds against TCoaRse's own example sets.

Tests/test_tcoarse_blocks.py fakes the block runtime and records the launcher,
so it checks what the plugin *would* submit. It cannot check the one thing that
matters just as much: whether TCoaRse's scripts accept those command lines. This
does, by building each command with the real builders in tcoarse_steps and
running it.

It is a harness, not a test: run by hand, reports what happened, and exits
non-zero if any step it attempted failed. Nothing asserts, because what it finds
depends on which pieces the machine has.

    python devtools/run_tcoarse_examples.py --layout test_pdbs --dry-run
    python devtools/run_tcoarse_examples.py --layout test_af3 --steps structure
    python devtools/run_tcoarse_examples.py --layout test_af3 --steps all

    python devtools/run_tcoarse_examples.py --layout test_af3 --steps esmc \
        --esmc-weights /gpfs/projects/bsc72/weights/ESMC-6B

The ESMC steps need the ESMC-6B weights (~6 B parameters), which is why --steps
leaves them out of every group but `embeddings` and `esmc`: on a machine without
them, the sequence and bimodal predictors cannot run at all.

Pass --esmc-weights to write the same config shim the blocks write, which is
the only thing that stops emb_generator.py from falling back to downloading the
model from the Hugging Face hub. Without it the step reads TCoaRse's own
hardcoded path and the shim is not exercised -- which on MareNostrum still
works, so a run that does not say which of the two it read proves nothing about
the override.
"""

import argparse
import os
import shlex
import subprocess
import sys
import time
import typing

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUDE_DIR = os.path.join(REPO_ROOT, "Immunoinformatics", "Include")

sys.path.insert(0, os.environ.get("HORUS_PATH", os.path.expanduser("~/GitHub/horus")))
sys.path.insert(0, INCLUDE_DIR)


def _stub_remotes_manager_if_needed() -> bool:
    """
    Let the harness run where Horus itself is not installed.

    Importing the plugin's configuration constructs a PluginConfig, whose
    __init__ imports Server.RemotesManager to read one class constant
    (LOCAL_REMOTE_NAME, "Local"). Server pulls in Horus's whole web stack --
    flask, flask-socketio, pywebview and more -- none of which a cluster login
    node has or needs to build a command line.

    So: try the real thing first, and only when it is genuinely unavailable
    put a module in its place that carries that one constant and nothing else.
    Returns whether the stand-in was used, because the run reports it.

    TCOARSE_HARNESS_NO_SERVER=1 forces this path, which is how the test suite
    reproduces the cluster on a laptop that has the full install.
    """
    import types

    if os.environ.get("TCOARSE_HARNESS_NO_SERVER") != "1":
        try:
            from Server.RemotesManager import RemotesManager  # noqa: F401

            return False
        except Exception:  # pylint: disable=broad-except
            pass

    package = types.ModuleType("Server")
    package.__path__ = []  # type: ignore[attr-defined]
    module = types.ModuleType("Server.RemotesManager")

    class RemotesManager:  # pylint: disable=too-few-public-methods
        """Only what PluginConfig reads: the name of the local remote."""

        LOCAL_REMOTE_NAME = "Local"

    module.RemotesManager = RemotesManager  # type: ignore[attr-defined]
    package.RemotesManager = module  # type: ignore[attr-defined]

    sys.modules.setdefault("Server", package)
    sys.modules["Server.RemotesManager"] = module

    return True


STUBBED_SERVER = _stub_remotes_manager_if_needed()

import tcoarse_steps as steps  # noqa: E402
import tcoarse_utils  # noqa: E402


class Block:
    """
    Stand-in for the SlurmBlock the builders read their configuration from.

    Only what the builders touch: the plugin configuration, the job variables,
    and setOutput. No remote, because nothing here submits a job.
    """

    def __init__(self, tcoarse_dir: str, python: str, cpus: int):
        self.config = {"tcoarse_dir": tcoarse_dir, "tcoarse_python": python}
        self.variables = {"cpus": cpus, "cpus_per_task": cpus}
        self.inputs: typing.Dict[str, typing.Any] = {}
        self.outputs: typing.Dict[str, typing.Any] = {}
        self.extraData: typing.Dict[str, typing.Any] = {}

    def setOutput(self, key, value):
        self.outputs[key] = value


def job_env(python: str) -> typing.Dict[str, str]:
    """
    The environment the launcher gives a job, as far as it matters here.

    tcoarse_utils.launch() exports PATH=<interpreter's bin>:$PATH for every
    step, because the scripts pipe PDB files through console programs that live
    next to the interpreter (pdb_selchain, pdb_chain, pdb_reres,
    pdb_delhetatm from pdb-tools) and call them by bare name. Running the
    interpreter by its absolute path does not put its bin/ on PATH, so without
    this a step dies with exit 127 -- and the harness would be reporting its own
    omission as a defect in the plugin.
    """
    environment = dict(os.environ)

    if os.path.isabs(python):
        bin_dir = os.path.dirname(python)
        environment["PATH"] = bin_dir + os.pathsep + environment.get("PATH", "")

    return environment


def run(label: str, command: str, dry_run: bool,
        env: typing.Optional[typing.Dict[str, str]] = None) -> typing.Optional[bool]:
    """
    Run one step. None means it was not attempted.
    """
    print(f"\n{'=' * 72}\n{label}\n{'=' * 72}")

    # The command is printed whole: a harness that hides what it ran is no
    # better than the unit tests it is meant to complement.
    print(f"$ {command}\n")

    if dry_run:
        print("  (dry run: not executed)")
        return None

    started = time.time()

    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True, timeout=7200,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("  TIMED OUT after 2 h")
        return False

    took = time.time() - started

    for line in (result.stdout or "").strip().splitlines()[-8:]:
        print(f"  | {line}")

    if result.returncode != 0:
        print(f"  FAILED (exit {result.returncode}, {took:.1f}s)")
        for line in (result.stderr or "").strip().splitlines()[-12:]:
            print(f"  ! {line}")
        return False

    print(f"  OK ({took:.1f}s)")
    return True


def rows(path: str) -> str:
    """
    How many data rows a CSV has, for comparing one layout against another.
    """
    if not os.path.exists(path):
        return "absent"

    with open(path, encoding="utf-8", errors="replace") as handle:
        return str(max(sum(1 for _ in handle) - 1, 0))


# Which steps each group runs. `structure` is the path that needs no embeddings.
GROUPS = {
    "structure": ["copy", "metadata", "contacts", "pydock", "scorer", "merge", "str", "final"],
    "analyses": ["copy", "metadata", "quality", "tier", "similarities"],
    "consensus": ["copy", "consensus"],
    "embeddings": ["copy", "metadata", "embeddings", "seq"],
    # Everything the bimodal predictor needs and nothing else: it reads the
    # merged energies and the embeddings, so it pulls in the whole structure
    # path as well as the ESMC one. This is the group for the MareNostrum run.
    "esmc": [
        "copy", "metadata", "contacts", "pydock", "scorer", "merge",
        "embeddings", "str", "seq", "bi", "final",
    ],
    "all": [
        "copy", "metadata", "quality", "tier", "similarities", "consensus",
        "contacts", "pydock", "scorer", "merge", "str", "final",
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", default="test_pdbs",
                        help="examples/inference/<layout>, or an absolute path to a folder")
    parser.add_argument("--work", help="Where to run. Default: a folder in the system temp dir")
    parser.add_argument("--steps", default="structure",
                        help="A group (" + ", ".join(sorted(GROUPS)) + ") or a "
                             "comma-separated list of step names, in the order "
                             "to run them")
    parser.add_argument("--tcoarse", default=os.path.expanduser("~/GitHub/TCoaRse"))
    parser.add_argument("--python", default=os.path.expanduser("~/micromamba/envs/tcoarse/bin/python"))
    parser.add_argument("--cpus", type=int, default=4)
    parser.add_argument("--chain-map", default="D:E:C:A:B")
    parser.add_argument("--esmc-weights",
                        help="Folder of the ESMC weights. Given, the harness writes the "
                             "same config shim the blocks write and puts it on the job's "
                             "PYTHONPATH, so TCoaRse's hardcoded ESMC_DIR is overridden. "
                             "Left out, the embeddings step reads TCoaRse's own path and "
                             "the shim is not exercised at all.")
    parser.add_argument("--device", default="cuda", choices=["cuda", "cpu", "mps"],
                        help="Device for the embeddings step. Default: cuda")
    parser.add_argument("--normalized", action="store_true",
                        help="Normalize the embeddings (-norm). Off by default, as in "
                             "inference.nf and in the blocks. The author's own "
                             "emb_generator.sh passes it, and which of the two the "
                             "shipped classifiers were trained on is unsettled, so this "
                             "flag exists to run the same input both ways.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print every command and run none. Checks the builders accept these arguments.")
    args = parser.parse_args()

    af3_dir = (
        args.layout
        if os.path.isabs(args.layout)
        else os.path.join(args.tcoarse, "examples", "inference", args.layout)
    )

    if not args.dry_run and not os.path.isdir(af3_dir):
        print(f"No such input folder: {af3_dir}")
        return 2

    work = args.work or os.path.join(
        os.environ.get("TMPDIR", "/tmp"), f"tcoarse_examples_{os.path.basename(af3_dir)}"
    )
    os.makedirs(work, exist_ok=True)

    # The block's action runs with the flow folder as its working directory, and
    # write_pydock_config writes config.yaml relative to it. Running from
    # anywhere else puts the config where pyDock will not find it.
    os.chdir(work)

    block = Block(args.tcoarse, args.python, args.cpus)

    results_dir = os.path.join(work, "results")
    outdir = os.path.join(work, steps.FINAL_OUTPUT_DIR)
    os.makedirs(results_dir, exist_ok=True)

    def at(name: str) -> str:
        return os.path.join(results_dir, name)

    prefix = "example"
    paths = {
        "pdb_dir": at(f"{prefix}_pdb"),
        "metadata": at(f"{prefix}_metadata.csv"),
        "cm_dir": at(f"{prefix}_cm"),
        "energies": at(f"{prefix}_tcoarse_energies.csv"),
        "merged": at(f"{prefix}_tcoarse_pydock_energies.csv"),
        "dockq": at(f"{prefix}_pairwise_dockq.csv"),
        "metrics": at(f"{prefix}_metrics.csv"),
        "quality": at(f"{prefix}_quality.csv"),
        "sim_seq": at("sim_seq.csv"),
        "sim_str": at("sim_str.csv"),
        "pydock_tar": at(f"{prefix}_pydock.tar"),
        "embeddings": at(f"{prefix}_embeddings.h5"),
        "str_pred": at(f"{prefix}_str_predictions.csv"),
        "seq_pred": at(f"{prefix}_seq_predictions.csv"),
        "bi_pred": at(f"{prefix}_bi_predictions.csv"),
        "staging": at(steps.AF3_STAGING_DIR),
    }

    cpus = args.cpus
    chain_map = args.chain_map

    # A group, or the steps themselves: running one analysis on its own is how
    # you find out what it does with an input it should refuse, without paying
    # for the rest of the pipeline first.
    if args.steps in GROUPS:
        chosen = GROUPS[args.steps]
    else:
        chosen = [name.strip() for name in args.steps.split(",") if name.strip()]

    # Built lazily: pyDock's config has to exist before its command is built,
    # and building every command up front would write it on a dry run too.
    def pydock_config() -> str:
        return steps.write_pydock_config(
            paths["pdb_dir"], tcoarse_utils.pydock_sif(block), ["bindEy"], 5000
        )

    # Built lazily for the same reason, and only when weights were given: on a
    # machine whose TCoaRse config already points at the real weights the shim
    # changes nothing, so writing it unasked would hide which of the two the
    # run actually read.
    def esmc_config() -> typing.Optional[str]:
        if not args.esmc_weights:
            return None

        return steps.write_esmc_config(args.tcoarse, args.esmc_weights)

    builders = {
        "copy": lambda: ("1. Copy Models", steps.copy_models_command(
            block, af3_dir, paths["pdb_dir"], cpus, paths["staging"])),
        "metadata": lambda: ("2. Structure Metadata", steps.structure_metadata_command(
            block, paths["pdb_dir"], paths["metadata"])),
        # 70 / 4 / False / False are the script's own defaults, which
        # inference.nf leaves alone and the block matches
        "quality": lambda: ("3. Quality Metrics", steps.quality_metrics_command(
            block, af3_dir, paths["metrics"], 70, cpus, 4, False, False, paths["staging"])),
        "tier": lambda: ("4. Quality Tier", steps.quality_tier_command(
            block, paths["metrics"], paths["quality"], tcoarse_utils.quality_model(block))),
        "similarities": lambda: ("5. AF3 Similarities", steps.similarities_command(
            block, paths["metadata"], paths["pdb_dir"], paths["sim_seq"], paths["sim_str"], cpus)),
        "consensus": lambda: ("6. Replica Consensus", steps.pairwise_dockq_command(
            block, paths["pdb_dir"], paths["dockq"], cpus)),
        "contacts": lambda: ("7. Contact Maps", steps.contact_maps_command(
            block, paths["pdb_dir"], paths["cm_dir"], chain_map, cpus)),
        "pydock": lambda: ("8. pyDock Energies", steps.pydock_command(
            block, pydock_config(), paths["pydock_tar"], cpus)),
        "scorer": lambda: ("9. Energetic Scorer", steps.energetic_scorer_command(
            block, paths["pdb_dir"], paths["cm_dir"], paths["energies"],
            steps.checked_chain_map(chain_map), 7, cpus, 8, None)),
        "merge": lambda: ("10. Merge Energies", steps.merge_energies_command(
            block, paths["energies"], paths["metadata"], paths["pydock_tar"], paths["merged"])),
        "embeddings": lambda: ("11. ESMC Embeddings", steps.embeddings_command(
            block, paths["metadata"], paths["embeddings"], args.device,
            args.normalized, True, None, esmc_config())),
        "str": lambda: ("12. Structure Predictor", steps.predictor_str_command(
            block, paths["merged"], paths["str_pred"], tcoarse_utils.str_model(block))),
        "seq": lambda: ("13. Sequence Predictor", steps.predictor_seq_command(
            block, paths["metadata"], paths["embeddings"], paths["seq_pred"],
            tcoarse_utils.seq_model(block))),
        "bi": lambda: ("14. Bimodal Predictor", steps.predictor_bi_command(
            block, paths["merged"], paths["embeddings"], paths["bi_pred"],
            tcoarse_utils.bi_model(block))),
        # What Final Output is given follows what this run actually produced,
        # exactly as the block does it: the builder refuses a quality metric
        # without the metrics table, and a run with no predictions at all.
        "final": lambda: ("15. Final Output", steps.final_output_command(
            block,
            paths["metadata"],
            outdir,
            paths["str_pred"] if "str" in chosen else None,
            paths["seq_pred"] if "seq" in chosen else None,
            paths["bi_pred"] if "bi" in chosen else None,
            paths["merged"] if "merge" in chosen else None,
            paths["quality"] if "tier" in chosen else None,
            paths["dockq"] if "consensus" in chosen else None,
            paths["sim_seq"] if "similarities" in chosen else None,
            paths["sim_str"] if "similarities" in chosen else None,
            "ipsae_d0chn" if "tier" in chosen else None,
        )),
    }

    print(f"Input   : {af3_dir}")
    print(f"Work    : {work}")
    print(f"Python  : {args.python}")
    print(f"TCoaRse : {args.tcoarse}")
    print(f"Steps   : {args.steps} -> {', '.join(chosen)}")
    print(
        f"ESMC weights: {args.esmc_weights}" if args.esmc_weights
        else "ESMC weights: TCoaRse's own src/config.py (shim not exercised)"
    )
    print(f"Device  : {args.device}")
    print(f"Embeddings: {'normalized (-norm)' if args.normalized else 'un-normalized, as inference.nf'}")

    if STUBBED_SERVER:
        print(
            "Note    : Horus server stack unavailable; Server.RemotesManager "
            "stood in for its one constant. The commands below are built by "
            "the plugin's own builders, unchanged."
        )

    unknown = [name for name in chosen if name not in builders]
    if unknown:
        print(f"\nNo such step(s): {', '.join(unknown)}")
        print(f"Known steps: {', '.join(builders)}")
        return 2

    environment = job_env(args.python)
    outcomes = {}

    for name in chosen:
        label, command = builders[name]()
        outcomes[name] = run(label, command, args.dry_run, environment)

        # Each step feeds the next, so carrying on past a failure only produces
        # a second failure with a less useful message.
        if outcomes[name] is False:
            print("\nStopping: the steps after this one read what it was to write.")
            break

    print(f"\n{'=' * 72}\nSummary\n{'=' * 72}")
    for name in chosen:
        state = {True: "ok", False: "FAILED", None: "not run"}[outcomes.get(name)]
        print(f"  {name:14} {state}")

    if not args.dry_run:
        print("\nRow counts (a layout yielding fewer rows than it has models is the thing to look for):")
        for key in ("metadata", "energies", "merged", "str_pred", "seq_pred",
                    "bi_pred", "dockq", "metrics", "quality"):
            print(f"  {key:10} {rows(paths[key]):>8}  {os.path.basename(paths[key])}")

        if os.path.isdir(paths["pdb_dir"]):
            models = len([f for f in os.listdir(paths["pdb_dir"]) if f.endswith(".pdb")])
            print(f"  {'models':10} {models:>8}  copied into {os.path.basename(paths['pdb_dir'])}")

        if os.path.isdir(outdir):
            print(f"\nDeliverables in {outdir}:")
            for name in sorted(os.listdir(outdir)):
                full = os.path.join(outdir, name)
                print(f"  {name}  ({os.path.getsize(full)} bytes)")

    if outcomes.get("final") is True:
        tcoarse_utils.check_prediction_coverage(os.path.join(outdir, "tcoarse_predictions.csv"))

    return 0 if all(outcome is not False for outcome in outcomes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
