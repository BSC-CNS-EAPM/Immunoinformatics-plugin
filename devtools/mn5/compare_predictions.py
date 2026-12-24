#!/usr/bin/env python3
"""
Put two runs' predictions side by side, per TCR.

Built for the normalization question: `inference.nf` generates the ESMC
embeddings un-normalized and the plugin's blocks match it, while the author's
own emb_generator.sh passes `-norm`. One of the two is what the shipped
classifiers were trained on, and nothing in either repository says which. Job
50506393 is the reason to ask: scored on un-normalized embeddings, every one of
the eleven TCRs came out at tcoarse_seq 0.9993-0.99999.

This only shows what the two runs produce. It cannot say which is right --
there is no reference output to compare a score against. What it can show is
whether the choice matters at all, and whether one of the two is degenerate.

    python compare_predictions.py A/final_results/tcoarse_predictions.csv \
                                  B/final_results/tcoarse_predictions.csv \
                                  --labels un-normalized normalized
"""

import argparse
import csv
import sys

SCORES = ("tcoarse_str", "tcoarse_seq", "tcoarse_bi")


def load(path):
    with open(path, encoding="utf-8") as handle:
        return {row["tcr_id"]: row for row in csv.DictReader(handle)}


def spread(values):
    """
    How much variation there is, and whether it is degenerate.

    A classifier that returns the same number for every input carries no
    information about any of them, however confident the number looks.
    """
    if not values:
        return "no values"

    low, high = min(values), max(values)
    return f"min {low:.6f}  max {high:.6f}  range {high - low:.6f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--labels", nargs=2, default=["A", "B"])
    arguments = parser.parse_args()

    first, second = load(arguments.first), load(arguments.second)
    left, right = arguments.labels

    shared = sorted(set(first) & set(second))
    print(f"{left}: {len(first)} rows   {right}: {len(second)} rows   shared: {len(shared)}")
    for name, rows in ((left, first), (right, second)):
        missing = sorted(set(rows) - set(shared))
        if missing:
            print(f"  only in {name}: {', '.join(missing)}")

    for score in SCORES:
        if score not in next(iter(first.values()), {}):
            continue

        print(f"\n=== {score}")
        values_left, values_right = [], []

        print(f"  {'tcr_id':10} {left:>14} {right:>14} {'difference':>14}")
        for tcr in shared:
            try:
                a = float(first[tcr][score])
                b = float(second[tcr][score])
            except (KeyError, ValueError):
                print(f"  {tcr:10} {'absent':>14} {'absent':>14}")
                continue

            values_left.append(a)
            values_right.append(b)
            print(f"  {tcr:10} {a:14.6f} {b:14.6f} {b - a:14.6f}")

        print(f"  {left:>14}: {spread(values_left)}")
        print(f"  {right:>14}: {spread(values_right)}")

        if values_left and values_right:
            largest = max(abs(b - a) for a, b in zip(values_left, values_right))
            print(f"  largest difference: {largest:.6f}")
            # Ranking is what a shortlist is built from, so a change of order
            # matters even where the scores themselves move little.
            order_left = sorted(shared, key=lambda t: -float(first[t][score]))
            order_right = sorted(shared, key=lambda t: -float(second[t][score]))
            print(f"  ranking unchanged: {order_left == order_right}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
