#!/usr/bin/env python3
"""
Does this ESMC checkpoint actually load into this transformers?

A checkpoint whose tensor names do not match the model class loads anyway:
transformers initialises whatever it could not find *at random*, prints a
warning among the rest of the output, and returns a working model. Every step
after it then succeeds, and the predictions are meaningless. The MareNostrum
snapshot of ESMC-6B is an older layout than the one on the Hugging Face hub --
1048 tensor names, none of them shared -- so this is not hypothetical here.

So before the pipeline runs, load the model once the way emb_generator.py loads
it and fail the job if anything was missing, unexpected or mismatched.

    python check_esmc_weights.py /path/to/ESMC-6B --device cuda

Exit 0 only when every tensor the model wanted came from the checkpoint and
every tensor in the checkpoint was used.
"""

import argparse
import os
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", help="Folder of the ESMC weights")
    parser.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    arguments = parser.parse_args()

    import torch
    from transformers import AutoModelForMaskedLM, AutoTokenizer

    if not os.path.isdir(arguments.weights):
        print(f"FAIL: no such weights folder: {arguments.weights}")
        return 1

    # The same choices emb_generator.py makes, so that what is checked is what
    # will run: bfloat16, device_map on a GPU, and strictly local files.
    dtype = torch.bfloat16
    if arguments.device == "cuda":
        if not torch.cuda.is_available():
            print("FAIL: --device cuda but torch.cuda.is_available() is False")
            return 1
        if not torch.cuda.is_bf16_supported():
            dtype = torch.float16

    print(f"Loading {arguments.weights} (dtype={dtype}, device={arguments.device})")
    started = time.time()

    model, info = AutoModelForMaskedLM.from_pretrained(
        arguments.weights,
        dtype=dtype,
        device_map="auto" if arguments.device == "cuda" else None,
        local_files_only=True,
        trust_remote_code=True,
        output_loading_info=True,
    )

    print(f"Loaded in {time.time() - started:.1f}s as {type(model).__name__}")

    parameters = sum(p.numel() for p in model.parameters())
    print(f"Parameters: {parameters / 1e9:.2f} B")

    problems = 0
    for name in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs"):
        entries = list(info.get(name) or [])
        print(f"{name}: {len(entries)}")
        # Enough to recognise the pattern without printing a thousand lines.
        for entry in entries[:10]:
            print(f"  {entry}")
        if len(entries) > 10:
            print(f"  ... and {len(entries) - 10} more")
        problems += len(entries)

    if problems:
        print(
            "FAIL: the checkpoint and the model class do not agree. Any tensor "
            "listed above was left at its random initialisation, so every score "
            "downstream would be meaningless."
        )
        return 1

    # A tokenizer the model cannot be used without, and the one piece of the
    # hub fallback that would otherwise surface only mid-run.
    tokenizer = AutoTokenizer.from_pretrained(
        arguments.weights, local_files_only=True, trust_remote_code=True
    )
    print(f"Tokenizer: {type(tokenizer).__name__}")

    print("OK: every tensor came from the checkpoint and every one was used")
    return 0


if __name__ == "__main__":
    sys.exit(main())
