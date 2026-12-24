#!/usr/bin/env python3
"""
Which attention backends can run ESMC's call, on this GPU and this torch?

ESMC calls F.scaled_dot_product_attention with a boolean mask in bfloat16
(transformers/models/esmc/modeling_esmc.py:656). Job 50505331 died there with
"cuDNN Frontend error: No valid execution plans built". This reproduces that
call in a second, per backend, so a failure is diagnosed rather than guessed at
after another hour in the queue.

Prints a table and always exits 0: it is a diagnostic, and the job that runs it
should not stop because one backend is unavailable.
"""

import sys


def main() -> int:
    import torch
    import torch.nn.functional as F
    from torch.nn.attention import SDPBackend, sdpa_kernel

    if not torch.cuda.is_available():
        print("no CUDA device; nothing to probe")
        return 0

    print(f"torch {torch.__version__}, cuda {torch.version.cuda}")
    print(f"device {torch.cuda.get_device_name(0)}")
    for name in ("cudnn_sdp", "flash_sdp", "mem_efficient_sdp", "math_sdp"):
        getter = getattr(torch.backends.cuda, f"{name}_enabled", None)
        if getter:
            print(f"  {name}_enabled: {getter()}")

    # ESMC's shapes, scaled down: 80 blocks of 40 heads, head_dim 64.
    batch, heads, length, head_dim = 1, 40, 64, 64
    dtype = torch.bfloat16
    query = torch.randn(batch, heads, length, head_dim, device="cuda", dtype=dtype)
    key = torch.randn_like(query)
    value = torch.randn_like(query)
    # The mask ESMC builds: boolean, broadcast over heads.
    sequence_id = torch.zeros(batch, length, device="cuda", dtype=torch.long)
    mask = (sequence_id.unsqueeze(-1) == sequence_id.unsqueeze(-2)).unsqueeze(1)

    backends = [
        ("default (whatever torch picks)", None),
        ("CUDNN_ATTENTION", SDPBackend.CUDNN_ATTENTION),
        ("EFFICIENT_ATTENTION", SDPBackend.EFFICIENT_ATTENTION),
        ("FLASH_ATTENTION", SDPBackend.FLASH_ATTENTION),
        ("MATH", SDPBackend.MATH),
    ]

    print("\nbool mask, bfloat16:")
    for label, backend in backends:
        try:
            if backend is None:
                out = F.scaled_dot_product_attention(query, key, value, mask)
            else:
                with sdpa_kernel(backend):
                    out = F.scaled_dot_product_attention(query, key, value, mask)
            torch.cuda.synchronize()
            print(f"  {label:34} OK   {tuple(out.shape)}")
        except Exception as error:  # pylint: disable=broad-except
            print(f"  {label:34} FAIL {type(error).__name__}: {str(error).splitlines()[0][:90]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
