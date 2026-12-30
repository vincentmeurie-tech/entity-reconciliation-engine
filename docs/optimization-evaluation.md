# Conservative candidate selection

## Purpose

Exhaustive entity resolution examines every eligible record pair.
For a dataset containing n records, this requires n(n-1)/2 pair
evaluations. Comparing datasets containing n and m records
requires nm pair evaluations.

Candidate selection aims to avoid unnecessary similarity
calculations without changing the reconciliation decisions.

The exhaustive implementation remains the reference algorithm.

## Mathematical basis

RapidFuzz token-sort similarity operates on strings after token
sorting. The underlying normalized Indel similarity is related
to the length of their longest common subsequence.

For non-empty strings of lengths a and b, with longest common
subsequence length L, the similarity is:

    S = 200 L / (a + b)

Since L cannot exceed min(a, b), string lengths provide an upper
bound on similarity. Character multiplicities provide another
upper bound: a common subsequence cannot contain more
occurrences of a character than are present in both strings.

The optimized implementation combines conservative prefix
selection, length bounds and character multiplicity bounds.
Exact evidence bypasses these filters. Names outside the
supported filtering domain use the exhaustive fallback.

Threshold boundaries are handled conservatively. The RapidFuzz
version is pinned because the filtering argument depends on
the semantics of the reference scorer.

These bounds reduce the number of similarity calculations but
do not establish a subquadratic worst-case runtime. Dense
indexes and highly repetitive names can still generate a
quadratic number of candidates.

## Experimental protocol

The campaign used synthetic datasets generated from seeds 137
and 509, independent of the preliminary reference evaluation.

Standard experiments used 150, 500 and 1,000 underlying
entities. Intra-dataset and cross-dataset scopes were evaluated
separately. Additional experiments examined intensive homonymy
and the Unicode fallback.

Each configuration used three repeated timing measurements.
Reference and optimized outputs were compared in full.
Peak Python-traced memory was measured separately on selected
configurations using tracemalloc. These measurements do not
represent total process memory or all native allocations.

The similarity threshold was 85. This value was retained from
the preliminary synthetic evaluation; it is not an empirically
established production threshold.

## Results

All 16 measured configurations produced identical reference
and optimized outputs.

The following results concern cross-dataset matching with
seed 137 under the standard synthetic profile.

| Entities | Eligible pairs | Optimized similarity calculations | Reference median (ms) | Optimized median (ms) | Speedup |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 150 | 31,146 | 228 | 104.858 | 87.170 | 1.203 |
| 500 | 351,056 | 858 | 1,129.278 | 895.403 | 1.261 |
| 1,000 | 1,369,014 | 2,067 | 4,346.236 | 3,334.872 | 1.303 |

Across standard experiments, similarity calculations decreased
by approximately 99.26% to 99.91%. The measured speedup ranged
from 1.083 to 1.311.

The difference between comparison reduction and runtime
reduction is substantial. Candidate construction and filtering
introduce Python-level work, while the reference scorer uses
compiled code. Similarity calculation counts alone are
therefore insufficient to predict runtime.

## Adverse distributions

The optimization performed worse under dense homonymy and
Unicode fallback.

Results below concern 150 entities and seed 137.

| Profile | Scope | Reference median (ms) | Optimized median (ms) | Speedup |
| --- | --- | ---: | ---: | ---: |
| Homonym stress | Intra | 137.627 | 314.729 | 0.437 |
| Homonym stress | Cross | 256.548 | 501.915 | 0.511 |
| Unicode fallback | Intra | 58.744 | 73.974 | 0.794 |
| Unicode fallback | Cross | 123.914 | 154.071 | 0.804 |

The optimization also required more Python-traced peak memory
in the measured configurations.

The homonym stress profile produced very low pairwise F1
scores: 0.31% for intra-dataset matching and 1.32% for
cross-dataset matching. Exact output equivalence does not imply
that either algorithm correctly identifies real entities.

## Graph interpretation

Union-Find constructs connected components from non-conflicting
candidate edges. With union by size and path compression, a
sequence of disjoint-set operations has an amortized cost
proportional to the inverse Ackermann function per operation.

This property concerns the disjoint-set operations, not the
entire reconciliation pipeline.

Connected components are not necessarily sets of mutually
matching records. Pairwise similarity need not be transitive.
Cluster review therefore reports direct evidence, graph density,
missing eligible edges and fiscal contradictions. Cross-dataset
multiplicity is retained for review.

No component is interpreted as authorization to merge records.

## Engineering decision

Both exhaustive and optimized matching are retained.

The exhaustive implementation is the conservative default for
the first operational release. Optimized matching will be an
explicitly selectable strategy.

An adaptive strategy selector is deferred until additional
experiments justify its complexity.

The measured results describe synthetic workloads on one
development machine. They are not production performance
guarantees and do not establish matching quality on operational
Business Central data.

## Reproduction

Run from the repository root using Python 3.13:

    python benchmarks/benchmark_optimization.py --sizes 150 500 1000 --seeds 137 509 --repetitions 3 --max-pairs 2000000 --memory-max-pairs 350000 --output artifacts/optimization.json

The original experimental snapshot is retained in
`benchmarks/results/optimization_phase3.json`.
