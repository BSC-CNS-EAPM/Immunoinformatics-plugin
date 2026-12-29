"""
Collect every table of a run into the deliverables.

Port of the `FINAL_OUTPUT` process of inference.nf. Writes
`tcoarse_predictions.csv` and the per-analysis tables into a folder of their
own, leaving the intermediates behind in the flow folder.
"""

import os

from HorusAPI import PluginVariable, SlurmBlock, VariableTypes

from slurm_utils import BSC_JOB_VARIABLES  # type: ignore
from tcoarse_steps import FINAL_OUTPUT_DIR, final_output_command  # type: ignore

from tcoarse_utils import (  # type: ignore
    TCOARSE_CATEGORY,
    TCOARSE_COLOR,
    check_prediction_coverage,
    ensure_produced,
    finish,
    launch,
    required_input,
    show_results,
    stage,
    variable_or,
)

# ==========================#
# Inputs
# ==========================#
metadata_csv_variable = PluginVariable(
    id="metadata_csv",
    name="Metadata CSV",
    description="Metadata produced by the 'Structure Metadata' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
    required=True,
)

str_predictions_variable = PluginVariable(
    id="str_predictions_csv",
    name="Structure predictions",
    description="Predictions of the 'Structure Predictor' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

seq_predictions_variable = PluginVariable(
    id="seq_predictions_csv",
    name="Sequence predictions",
    description="Predictions of the 'Sequence Predictor' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

bi_predictions_variable = PluginVariable(
    id="bi_predictions_csv",
    name="Bimodal predictions",
    description="Predictions of the 'Bimodal Predictor' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

merged_csv_variable = PluginVariable(
    id="merged_csv",
    name="Merged features",
    description=(
        "Feature table of the 'Merge Energies' block. Its pyDock columns are "
        "published as pydock_energies.csv."
    ),
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

metrics_csv_variable = PluginVariable(
    id="metrics_csv",
    name="Quality metrics",
    description=(
        "Metrics of the 'Quality Metrics' block. Required to adjust the scores "
        "by a quality metric."
    ),
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

consensus_csv_variable = PluginVariable(
    id="consensus_csv",
    name="Replica consensus",
    description="Pairwise consensus table of the 'Replica Consensus' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

sim_seq_variable = PluginVariable(
    id="sim_seq_csv",
    name="Sequence similarities",
    description="Sequence similarity table of the 'AF3 Similarities' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

sim_str_variable = PluginVariable(
    id="sim_str_csv",
    name="Structure similarities",
    description="Structure similarity table of the 'AF3 Similarities' block.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

# ==========================#
# Variables
# ==========================#
quality_metric_variable = PluginVariable(
    id="quality_metric",
    name="Quality metric",
    description=(
        "Column of the metrics table to combine the scores with, per TCR its "
        "best model. Needs the quality metrics to be connected. Leave it empty "
        "to adjust the scores without a quality term."
    ),
    type=VariableTypes.STRING,
    placeholder="Optional, e.g. ipsae_d0chn",
)

open_results_variable = PluginVariable(
    id="open_results",
    name="Show results",
    description="Open the predictions table when the run finishes.",
    type=VariableTypes.BOOLEAN,
    defaultValue=True,
)

# ==========================#
# Outputs
# ==========================#
predictions_csv_output = PluginVariable(
    id="predictions_csv",
    name="TCoaRse predictions",
    description="One row per TCR, with a score per model that was run.",
    type=VariableTypes.FILE,
    allowedValues=["csv"],
)

final_dir_output = PluginVariable(
    id="final_dir",
    name="Results folder",
    description="Folder with every deliverable of the run.",
    type=VariableTypes.FOLDER,
)


def initial_final_output(block: SlurmBlock):
    """
    Collect the tables of the run into the results folder.
    """

    metadata_csv = stage(required_input(block, metadata_csv_variable))
    uploads = [metadata_csv]

    def optional(variable):
        """
        Stage a table that was connected, and remember to upload it.
        """
        value = block.inputs.get(variable.id)

        if not value:
            return None

        staged = stage(str(value))
        uploads.append(staged)

        return staged

    str_predictions = optional(str_predictions_variable)
    seq_predictions = optional(seq_predictions_variable)
    bi_predictions = optional(bi_predictions_variable)
    merged_csv = optional(merged_csv_variable)
    metrics_csv = optional(metrics_csv_variable)
    consensus_csv = optional(consensus_csv_variable)
    sim_seq_csv = optional(sim_seq_variable)
    sim_str_csv = optional(sim_str_variable)

    command = final_output_command(
        block,
        metadata_csv,
        FINAL_OUTPUT_DIR,
        str_predictions,
        seq_predictions,
        bi_predictions,
        merged_csv,
        metrics_csv,
        consensus_csv,
        sim_seq_csv,
        sim_str_csv,
        variable_or(block, quality_metric_variable, None),
    )

    block.extraData["final_dir"] = FINAL_OUTPUT_DIR

    print("Collecting the results of the run")

    launch(block, command, upload=uploads)


def final_final_output(block: SlurmBlock):
    """
    Publish the predictions table and the folder holding every deliverable.
    """

    finish(block)

    final_dir = ensure_produced(block.extraData["final_dir"], "The results folder")
    predictions = ensure_produced(
        os.path.join(final_dir, "tcoarse_predictions.csv"), "The predictions"
    )

    check_prediction_coverage(predictions)
    print(f"Results written to '{final_dir}'")

    if variable_or(block, open_results_variable, True):
        show_results(block, predictions, "TCoaRse predictions")

    block.setOutput(predictions_csv_output.id, predictions)
    block.setOutput(final_dir_output.id, final_dir)


finalOutputBlock = SlurmBlock(
    id="tcoarse_final_output",
    name="Final Output",
    description=(
        "Collect the predictions and every analysis that was run into one "
        "results folder, with the scores adjusted for coverage."
    ),
    initialAction=initial_final_output,
    finalAction=final_final_output,
    inputs=[
        metadata_csv_variable,
        str_predictions_variable,
        seq_predictions_variable,
        bi_predictions_variable,
        merged_csv_variable,
        metrics_csv_variable,
        consensus_csv_variable,
        sim_seq_variable,
        sim_str_variable,
    ],
    variables=BSC_JOB_VARIABLES + [quality_metric_variable, open_results_variable],
    outputs=[predictions_csv_output, final_dir_output],
    category=TCOARSE_CATEGORY,
    color=TCOARSE_COLOR,
)
