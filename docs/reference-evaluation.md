# Initial reference evaluation

This experiment compares exact candidate selection with exhaustive
name and tax identifier matching. Its purpose is to establish a
reference against which subsequent candidate selection strategies
can be evaluated.

The datasets were generated from seeds 42, 73 and 101, with 150
reference entities and 15 additional local entities per replica.
All records are synthetic. Results are micro-aggregated separately
for intra-dataset and cross-dataset matching.

## Results

| Scope | Strategy | TP | FP | FN | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| Intra | Exact | 63 | 24 | 3 | 72.41% | 95.45% | 82.35% |
| Intra | Exhaustive, threshold 85 | 66 | 26 | 0 | 71.74% | 100.00% | 83.54% |
| Cross | Exact | 539 | 36 | 26 | 93.74% | 95.40% | 94.56% |
| Cross | Exhaustive, threshold 85 | 560 | 47 | 5 | 92.26% | 99.12% | 95.56% |

Among the thresholds evaluated (75, 80, 85, 90, 95 and 100),
85 produced the highest F1 score in both scopes. This is a
provisional development setting, not a threshold calibrated on
real-world business records.

## Contradictory tax identifiers

At threshold 85, excluding all candidates with contradictory tax
identifiers would remove 25 false positives and two true positives
in the intra-dataset scope.

In the cross-dataset scope, the same policy would remove 40 false
positives and 27 true positives. Contradictions should consequently
remain visible to reviewers rather than being silently discarded.

The proposed clustering policy excludes conflicting edges from
connected component construction while retaining the corresponding
pairwise evidence separately.

## Reproducibility

Run from the repository root with the development dependencies installed:

```text
python benchmarks/evaluate_reference.py --seeds 42 73 101 --entities 150 --local 15 --thresholds 75 80 85 90 95 100 --output artifacts/reference.json
```

The original 42 measurements are preserved in
`benchmarks/results/reference_phase2.json`.

The recorded runtime was Python 3.13.17 with RapidFuzz 3.14.7
on Windows.

## Limitations

This experiment uses three development seeds and a controlled
synthetic data generation process. It does not establish accuracy
on real reference datasets or the general optimality of the
selected threshold.

Elapsed times are preliminary observations. They are not repeated,
warm-up-controlled performance measurements. Moreover, exact and
exhaustive matching produce different candidate sets, so their
runtime difference does not demonstrate an equivalent-output
optimization.

A subsequent experiment must use separate evaluation seeds.
