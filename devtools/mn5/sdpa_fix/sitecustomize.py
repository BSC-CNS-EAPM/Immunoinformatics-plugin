"""
Turn off torch's cuDNN attention backend, for the ESMC steps on MareNostrum.

Job 50505331 (2026-12-24) died inside the ESMC forward pass with

    RuntimeError: cuDNN Frontend error: [cudnn_frontend] Error: No valid
    execution plans built.

at transformers/models/esmc/modeling_esmc.py:656, which calls

    F.scaled_dot_product_attention(q, k, v, mask)

with a **boolean** mask (`seq_id.unsqueeze(-1) == seq_id.unsqueeze(-2)`), in
bfloat16, on an H100 under torch 2.11.0+cu130. The cuDNN backend cannot build a
plan for that combination; torch's other backends can. None of the fused
attention libraries the model prefers (xformers, flash-attn,
transformer_engine) is installed in that environment, so the cuDNN path is
reached by default.

TCoaRse is read-only here and the call site cannot be touched, so the backend
is switched off from outside: Python imports `sitecustomize` at startup from
anywhere on `sys.path`, and the job puts this folder on `PYTHONPATH`.

This changes **which kernel computes attention, not what it computes**. The
arithmetic differs only by bf16 rounding, the same order as the fallbacks the
model already reports taking. It is a workaround for one environment on one
machine, not a fix: the real fix is a torch and cuDNN pairing that works, or
installing xformers, and it belongs with whoever maintains that environment.

Deliberately silent on anything it cannot do: the harness interpreter has no
torch at all, and an import error here would break every step.
"""

import os
import sys

if os.environ.get("TCOARSE_DISABLE_CUDNN_SDPA", "1") == "1":
    try:
        import torch

        if hasattr(torch.backends.cuda, "enable_cudnn_sdp"):
            torch.backends.cuda.enable_cudnn_sdp(False)
            # On stderr, never stdout. This runs at the startup of every Python
            # process that inherits PYTHONPATH, and job 50505784 died because
            # the line landed inside a `$(python -c 'print(...)')` and made a
            # one-line answer two. The job reports the backend state itself.
            print(
                "[sitecustomize] cuDNN SDPA backend disabled",
                file=sys.stderr,
                flush=True,
            )
    except Exception:  # pylint: disable=broad-except
        pass
