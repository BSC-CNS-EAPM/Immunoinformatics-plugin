"""
Check that this machine can run TCoaRse, before a job is queued for it.

Nothing here is science: it looks for the checkout, the python and the files
every step reads, on the machine that will run the jobs. On a cluster other
than the one the plugin was configured for, the first failure is almost always
one of those paths, and finding that out from a failed job means paying for the
upload, the queue and a traceback first.
"""

import os
import shlex
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))

from HorusAPI import PluginBlock, PluginVariable, VariableTypes  # type: ignore

import tcoarse_utils  # type: ignore

# ==========================#
# Outputs
# ==========================#
report_output = PluginVariable(
    id="report",
    name="Setup report",
    description="What was found, and where.",
    type=VariableTypes.FILE,
    allowedValues=["txt"],
)


# ==========================#
# Action
# ==========================#
MISSING = "MISSING"


def _paths(block: PluginBlock):
    """
    Every path the pipeline needs, with what needs it.

    An accessor that refuses to answer -- an unconfigured setting with no
    default -- is reported as its own failure rather than stopping the check,
    so one missing setting does not hide the rest.
    """
    # (label, accessor, what stops working without it). A None means nothing
    # runs at all, and only those are failures: a missing sequence classifier
    # is no reason to refuse a run that asked for the structure one.
    wanted = [
        ("TCoaRse checkout", tcoarse_utils.tcoarse_root, None),
        ("python", tcoarse_utils.python_exec, None),
        ("scripts", tcoarse_utils.src_dir, None),
        ("pyDock image", tcoarse_utils.pydock_sif, "pyDock energies"),
        ("Statistical potentials", tcoarse_utils.potential_dir, "the energetic scorer"),
        ("Structure classifier", tcoarse_utils.str_model, "--models str"),
        ("Sequence classifier", tcoarse_utils.seq_model, "--models seq"),
        ("Bimodal classifier", tcoarse_utils.bi_model, "--models bi"),
        ("Quality classifier", tcoarse_utils.quality_model, "the quality tiers"),
        ("Training metadata", tcoarse_utils.af3_training_csv, "the similarity analysis"),
        ("Training structures", tcoarse_utils.af3_training_pdbs, "the similarity analysis"),
    ]

    resolved = []

    for label, accessor, needed_by in wanted:
        try:
            resolved.append((label, accessor(block), needed_by, None))
        except Exception as error:  # pylint: disable=broad-exception-caught
            resolved.append((label, None, needed_by, str(error)))

    return resolved


def check_setup(block: PluginBlock):
    """
    Look for each path on the machine that runs the jobs, and report.
    """
    lines = [f"TCoaRse setup on {block.remote.name}", ""]
    fatal = []
    partial = []

    for label, path, needed_by, error in _paths(block):
        if path is None:
            lines.append(f"[not set]  {label}: {error}")
            (partial if needed_by else fatal).append(f"{label}: {error}")
            continue

        # The remote stays quiet when the path is there, so a machine that
        # answers nothing reads as "present" rather than as a wall of failures
        # from a check that never really ran.
        answer = block.remote.command(
            f"[ -e {shlex.quote(path)} ] || echo {MISSING}"
        )

        if MISSING in str(answer):
            detail = f"{label} is not at '{path}'"

            if needed_by:
                lines.append(f"[missing]  {label}: {path}  (needed by {needed_by})")
                partial.append(f"{detail} -- {needed_by} cannot run")
            else:
                lines.append(f"[MISSING]  {label}: {path}")
                fatal.append(detail)
        else:
            lines.append(f"[ok]       {label}: {path}")

    lines.append("")

    if fatal:
        lines.append("Nothing can run: " + "; ".join(fatal))
    elif partial:
        lines.append("Usable, but some steps cannot run:")
        lines += [f"  - {problem}" for problem in partial]
    else:
        lines.append("Everything the pipeline reads is in place.")

    report = os.path.join(os.getcwd(), "tcoarse_setup.txt")

    with open(report, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print("\n".join(lines))

    block.setOutput(report_output.id, report)

    if fatal:
        raise Exception(
            "This machine cannot run TCoaRse:\n  - "
            + "\n  - ".join(fatal)
            + "\n\nSet the paths in Settings > Plugins > Immunoinformatics > "
            "TCoaRse. The report lists everything that was checked."
        )


# ==========================#
# Block
# ==========================#
checkSetupBlock = PluginBlock(
    id="tcoarse_check_setup",
    name="Check Setup",
    description=(
        "Check that the machine running the jobs has the TCoaRse checkout, the "
        "python and the model files, before anything is queued."
    ),
    action=check_setup,
    variables=[],
    inputs=[],
    outputs=[report_output],
)
