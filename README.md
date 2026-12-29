# Immunoinformatics-plugin

The Horus plugin for BSC - Immunoinformatics

## TCoaRse

The `TCoaRse` block category predicts TCR-pMHC binding from a folder of
predicted structures: a local AlphaFold3 output, an AlphaFold Server one, or
plain PDB files. It is a Horus port of
[TCoaRse](https://github.com/Alexasparis/TCoaRse)'s `inference.nf`: one block per
process, the same scripts and the same outputs, plus the **TCoaRse** flow preset
with the whole pipeline wired.

There are two ways to use it, for two different audiences:

- **The individual blocks**, wired into a flow. Each step is its own block, so
  a step can be rerun, swapped or fed from somewhere else, and the
  intermediates are all on the canvas. This is what the plugin is for.
- **The all-in-one TCoaRse block**, which runs every step as a single job from
  one setup page. This is the web-server shape: the user fills in the inputs
  and gets the predictions back, with nothing to wire. It exists for a hosted
  Horus where that is the only sensible interface.

What the pipeline does is documented in the TCoaRse repository; the blocks, the
configuration and the flow are documented in
**[docs/TCoaRse.md](docs/TCoaRse.md)**.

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
3. Drop in a **Check Setup** block and run it: it reports which of those paths
   the machine running the jobs can actually see, before anything is queued.
4. Open the **TCoaRse** flow preset and run it, or drop in a single **TCoaRse**
   block and drive the whole pipeline from its setup page.

### Running somewhere other than MareNostrum

The job settings are plain SLURM: *Partition* is free text, and *QoS*,
*Account* and *Walltime* are there for clusters that want them separately.
A cluster the plugin does not recognise gets a plain `sbatch` job array rather
than being refused, so only the paths in the configuration are machine-specific.

This has not been run against a real non-BSC cluster yet. What can be checked
without one is, with a dry run that renders the script and submits nothing:

```bash
python devtools/dry_run_generic_slurm.py --host login01.hpc.example.edu \
    --partition gpu --qos normal --account proj123 --walltime 02:00:00 --gpus 1
```

It runs the real combined block and the real launcher against a fake remote,
prints the `sbatch` script that would have been uploaded and the commands that
would have been run on the cluster, and checks the script. `--host
glogin1.bsc.es` renders the MareNostrum one instead, to compare.

### Tests

```bash
python Tests/test_tcoarse_blocks.py          # or: python -m pytest Tests -vv
```

The tests fake the block runtime and replace the job launcher with a recorder,
so they check the command, the uploaded files and the outputs of every block
without needing the TCoaRse dependencies or a cluster. Point `HORUS_PATH` at the
Horus checkout if it is not in `~/GitHub/horus`.

The suite fakes the runtime, so it checks what the plugin *would* submit, never
whether TCoaRse's scripts accept it. For that, run the built commands against
TCoaRse's own examples:

```bash
python devtools/run_tcoarse_examples.py --layout test_pdbs --steps structure
```

`--dry-run` prints every command and runs none, which is enough to catch a
builder called with the wrong arguments. `--steps` picks a group
(`structure`, `analyses`, `consensus`, `embeddings`, `all`); the ESMC groups
need the ESMC-6B weights and cannot run on a machine without them.

Regenerate the flow preset after changing any block id:

```bash
python devtools/generate_tcoarse_flow.py
```
