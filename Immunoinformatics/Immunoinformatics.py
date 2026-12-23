"""
Entry point for the Immunoinformatics plugin
"""

from HorusAPI import Plugin


def create_plugin():
    """
    Generates the Immunoinformatics plugin and returns the instance
    """
    # ========== Plugin Definition ========== #

    immunoPlugin = Plugin()

    from Pages.setup_predig import setup_predig_page

    immunoPlugin.addPage(setup_predig_page)

    from Pages.setup_tcoarse import setup_tcoarse_page

    immunoPlugin.addPage(setup_tcoarse_page)

    # ========== Blocks ========== #
    from Blocks.PredIG import predigBlock  # type: ignore

    immunoPlugin.addBlock(predigBlock)

    from Blocks.PredIGYamlInput import predigYamlInputBlock  # type: ignore

    immunoPlugin.addBlock(predigYamlInputBlock)

    # from Blocks.NOAH import noahBlock  # type: ignore

    # immunoPlugin.addBlock(noahBlock)

    # from Blocks.NetCleave import netCleaveBlock  # type: ignore

    # immunoPlugin.addBlock(netCleaveBlock)

    # from Blocks.PredIGmodels import predig_modelsBlock  # type: ignore

    # immunoPlugin.addBlock(predig_modelsBlock)

    # from Blocks.Tap import tapBlock  # type: ignore

    # immunoPlugin.addBlock(tapBlock)

    # ========== TCoaRse Blocks ========== #
    # Horus port of TCoaRse's inference.nf Nextflow pipeline
    from Blocks.TCoaRse.TCoaRsePipeline import tcoarsePipelineBlock  # type: ignore

    immunoPlugin.addBlock(tcoarsePipelineBlock)

    from Blocks.TCoaRse.AF3Outputs import af3OutputsBlock  # type: ignore

    immunoPlugin.addBlock(af3OutputsBlock)

    from Blocks.TCoaRse.CheckSetup import checkSetupBlock  # type: ignore

    immunoPlugin.addBlock(checkSetupBlock)

    from Blocks.TCoaRse.QualityMetrics import qualityMetricsBlock  # type: ignore

    immunoPlugin.addBlock(qualityMetricsBlock)

    from Blocks.TCoaRse.QualityTier import qualityTierBlock  # type: ignore

    immunoPlugin.addBlock(qualityTierBlock)

    from Blocks.TCoaRse.CopyModels import copyModelsBlock  # type: ignore

    immunoPlugin.addBlock(copyModelsBlock)

    from Blocks.TCoaRse.StructureMetadata import structureMetadataBlock  # type: ignore

    immunoPlugin.addBlock(structureMetadataBlock)

    from Blocks.TCoaRse.Similarities import similaritiesBlock  # type: ignore

    immunoPlugin.addBlock(similaritiesBlock)

    from Blocks.TCoaRse.Embeddings import embeddingsBlock  # type: ignore

    immunoPlugin.addBlock(embeddingsBlock)

    from Blocks.TCoaRse.PredictorSeq import predictorSeqBlock  # type: ignore

    immunoPlugin.addBlock(predictorSeqBlock)

    from Blocks.TCoaRse.PyDockEnergies import pydockEnergiesBlock  # type: ignore

    immunoPlugin.addBlock(pydockEnergiesBlock)

    from Blocks.TCoaRse.ContactMaps import contactMapsBlock  # type: ignore

    immunoPlugin.addBlock(contactMapsBlock)

    from Blocks.TCoaRse.PairwiseDockQ import pairwiseDockQBlock  # type: ignore

    immunoPlugin.addBlock(pairwiseDockQBlock)

    from Blocks.TCoaRse.EnergeticScorer import energeticScorerBlock  # type: ignore

    immunoPlugin.addBlock(energeticScorerBlock)

    from Blocks.TCoaRse.MergeEnergies import mergeEnergiesBlock  # type: ignore

    immunoPlugin.addBlock(mergeEnergiesBlock)

    from Blocks.TCoaRse.PredictorStr import predictorStrBlock  # type: ignore

    immunoPlugin.addBlock(predictorStrBlock)

    from Blocks.TCoaRse.PredictorBi import predictorBiBlock  # type: ignore

    immunoPlugin.addBlock(predictorBiBlock)

    from Blocks.TCoaRse.FinalOutput import finalOutputBlock  # type: ignore

    immunoPlugin.addBlock(finalOutputBlock)

    # ========== Configs ========== #
    from Configs.columns_to_delete import columns_to_delete_config

    immunoPlugin.addConfig(columns_to_delete_config)

    from Configs.noah_model import noah_model

    immunoPlugin.addConfig(noah_model)

    from Configs.rscript import rscript_config

    immunoPlugin.addConfig(rscript_config)

    from Configs.python_exec import python_exec_config

    immunoPlugin.addConfig(python_exec_config)

    from Configs.noahConfig import noahExecutableConfig

    immunoPlugin.addConfig(noahExecutableConfig)

    from Configs.netCleaveConfig import netClaveExecutableConfig

    immunoPlugin.addConfig(netClaveExecutableConfig)

    from Configs.pchConfig import pchExecutableConfig

    immunoPlugin.addConfig(pchExecutableConfig)

    from Configs.mhcflurryConfig import mhcflurryExecutableConfig

    immunoPlugin.addConfig(mhcflurryExecutableConfig)

    from Configs.tapmapConfig import tapmatExecutableConfig

    immunoPlugin.addConfig(tapmatExecutableConfig)

    from Configs.tapMatConfig import tapMatConfig

    immunoPlugin.addConfig(tapMatConfig)

    from Configs.predigModelsConfig import predigModelsConfig

    immunoPlugin.addConfig(predigModelsConfig)

    from Configs.tcoarseConfig import tcoarseConfig

    immunoPlugin.addConfig(tcoarseConfig)

    # ========== Pages ========== #

    from Pages.results import results_page

    immunoPlugin.addPage(results_page)

    # Return the plugin
    return immunoPlugin


plugin = create_plugin()

"""Dependencies:
    "scikit-learn",
    "pandas",
    "numpy",
    "matplotlib",
    "argparse",
    "pathlib",
    "keras",
    "tensorflow",
    "biopython",
    "pytz",
    "pip mhcflurry",
    "rpy2",
    "pyyaml"
"""
