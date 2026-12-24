<!--
Draft comment for BSC-CNS-EAPM/Immunoinformatics-plugin PR #15, where the four
upstream TCoaRse issues were posted on 2026-12-23. Nothing has been posted.
Evidence: devtools/mn5/README.md, jobs 50506393 and 50507754 on MareNostrum 5.
-->

## The embeddings normalization question, now with numbers

Alex — following up on the fourth item from
[the earlier comment](https://github.com/BSC-CNS-EAPM/Immunoinformatics-plugin/pull/15#issuecomment-8004682763):
`inference.nf:15` generates the ESMC embeddings un-normalized, the plugin used
to normalize them, and I said then that only you could settle which is right
because it depends on what the shipped classifiers were trained on.

I have run it both ways on MareNostrum and it does not look like a free choice.

### What I ran

Two runs of the inference pipeline on `examples/inference/test_af3` (11 TCRs,
55 models), on one H100, one model load, the same kernels — the only difference
is the `-norm` flag on `emb_generator.py`. TCoaRse at `ae599e4`, your
`f_conda_envs/esmc` environment, ESMC-6B from
`/gpfs/projects/bsc72/weights/ESMC-6B`. Job `50507754`.

`tcoarse_str` is the control: it never touches the embeddings, and it came out
identical in both runs for all 11 TCRs, difference `0.000000`. So nothing but
normalization varied.

The embeddings themselves differ as you would expect (key `tcr_17_Epitope`):

| run | L2 | mean | abs max |
|---|---|---|---|
| un-normalized | 56.879 | +0.016 | 20.375 |
| normalized | 0.847 | +0.0002 | 0.305 |

### What it does to the predictions

| score | un-normalized | normalized | largest change | ranking |
|---|---|---|---|---|
| `tcoarse_str` | 0.001271–0.305622 | identical | 0.000000 | unchanged |
| `tcoarse_seq` | 0.999308–0.999998 (**range 0.0007**) | 0.080446–0.891196 (range 0.81) | 0.919 | **changed** |
| `tcoarse_bi` | 0.196315–0.710288 | 0.003068–0.429869 | 0.575 | **changed** |

Per TCR, `tcoarse_seq`:

| TCR | un-normalized | normalized |
|---|---|---|
| tcr_17 | 0.999997 | 0.126153 |
| tcr_18 | 0.999929 | 0.186922 |
| tcr_19 | 0.999308 | 0.891196 |
| tcr_20 | 0.999993 | 0.192753 |
| tcr_21 | 0.999948 | 0.136637 |
| tcr_22 | 0.999386 | 0.310895 |
| tcr_23 | 0.999908 | 0.080446 |
| tcr_24 | 0.999963 | 0.242088 |
| tcr_25 | 0.999998 | 0.160209 |
| tcr_26 | 0.999993 | 0.204863 |
| tcr_27 | 0.999957 | 0.092897 |

### Why I think this needs settling rather than documenting

I cannot say which run is correct — there is no reference output in the
repository to check a score against, and I am not claiming the normalized
numbers are right.

What I can say is that one of the two is uninformative, and that needs no
reference: un-normalized, `tcoarse_seq` varies by 0.0007 across eleven TCRs
whose `tcoarse_str` scores span two orders of magnitude (0.0013 to 0.31). A
classifier returning 0.9993–0.99999 for every input is reporting nothing about
any of them. Normalized, the same classifier on the same inputs spreads over
0.81 and ranks them differently. `tcoarse_bi` moves substantially too, and its
ranking also changes.

That is consistent with `tcoarse_seq.json` and `tcoarse_bi.json` having been
fitted on normalized embeddings — which your own
`old_scripts_but_useful/scripts/slurm/emb_generator.sh` passes `-norm` to
generate — while `inference.nf` generates them un-normalized.

**The question:** were the shipped classifiers trained on normalized
embeddings? If yes, `inference.nf:15` is wrong rather than the old plugin
behaviour, and I will put `-norm` back as the default. Only the training runs
know, which is why I would rather ask than pick.

Two comments in the plugin currently assert the opposite of the measurement and
I will correct them whichever way you answer
(`Blocks/TCoaRse/Embeddings.py:67`, `Blocks/TCoaRse/TCoaRsePipeline.py:773`).

### Separately: that environment cannot run `emb_generator.py` on an H100 today

Unrelated to the above, but you will hit it. In `f_conda_envs/esmc` as it
stands, `emb_generator.py` dies in the forward pass:

```
RuntimeError: cuDNN Frontend error: [cudnn_frontend] Error: No valid execution plans built.
```

at `transformers/models/esmc/modeling_esmc.py:656`, which calls
`F.scaled_dot_product_attention(q, k, v, mask)` with a **boolean** mask in
bfloat16. Probed on the node, with ESMC's own shapes:

| backend | result |
|---|---|
| `CUDNN_ATTENTION` | FAIL — no valid execution plans |
| `EFFICIENT_ATTENTION` | OK |
| `FLASH_ATTENTION` | FAIL — no available kernel |
| `MATH` | OK |

So only the cuDNN backend is affected, and it is the default under
`torch 2.11.0+cu130` with none of xformers, flash-attn or transformer_engine
installed. `torch.backends.cuda.enable_cudnn_sdp(False)` is enough to get past
it, which is what my runs did; installing xformers would be the better fix. The
env also mixes `torch 2.11.0+cu130` with `torchaudio 2.5.1+cu121`, so I suspect
torch was upgraded after your runs in July.

The weights themselves are fine: ESMC-6B loads from that folder with 0 missing,
0 unexpected and 0 mismatched tensors, 6.35 B parameters.
