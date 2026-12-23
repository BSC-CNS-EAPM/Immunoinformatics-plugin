# Immunoinformatics-plugin

The Horus plugin for BSC - Immunoinformatics

## TCoaRse

The `TCoaRse` block category predicts TCR-pMHC binding from a folder of
predicted structures: a local AlphaFold3 output, an AlphaFold Server one, or
plain PDB files. It is a Horus port of
[TCoaRse](https://github.com/Alexasparis/TCoaRse)'s `inference.nf`: one block per
process, the same scripts and the same outputs, plus the **TCoaRse** flow preset
with the whole pipeline wired.

The **TCoaRse** block runs all of it as one job and is the usual way in; the
individual blocks are there to rerun or reuse a single step. What the pipeline
does is documented in the TCoaRse repository; the blocks, the configuration and
the flow are documented in **[docs/TCoaRse.md](docs/TCoaRse.md)**.

Quick start:

1. Build the environment the TCoaRse scripts run in. The plugin does not
   install their dependencies (torch, transformers, DockQ, tcrdist, anarci...),
   and TCoaRse ships no environment file, so there is a snapshot of a working
   one here:

   ```bash
   micromamba create -f devtools/tcoarse-env.yml   # or: conda env create -f
   ```

   Read its header before using it on a cluster: it snapshots a CPU torch
   install, and the machine running the jobs may already have a shared
   environment to point at instead.
2. *Settings > Plugins > Immunoinformatics > TCoaRse*: set the TCoaRse
   installation folder and the python executable of that environment.
3. Drop in a **TCoaRse** block, open its setup page, point it at the folder of
   predictions and run. Or open the **TCoaRse** flow preset to drive the steps
   one by one.

### Tests

```bash
python Tests/test_tcoarse_blocks.py          # or: python -m pytest Tests -vv
```

The tests fake the block runtime and replace the job launcher with a recorder,
so they check the command, the uploaded files and the outputs of every block
without needing the TCoaRse dependencies or a cluster. Point `HORUS_PATH` at the
Horus checkout if it is not in `~/GitHub/horus`.

Regenerate the flow preset after changing any block id:

```bash
python devtools/generate_tcoarse_flow.py
```
