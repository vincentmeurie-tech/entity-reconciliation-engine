# Replication consistency auditing

Entity resolution and replication auditing answer different
questions. Entity resolution searches for evidence that records
may represent the same entity. Replication auditing examines
records whose correspondence is defined by a replication contract.

A missing candidate in entity resolution is not necessarily a
missing replica. Local records and records outside the expected
replication population must remain distinguishable from anomalies.

## Replication contract

The audit accepts expected one-to-one mappings between source
and destination business keys. The two keys need not be identical.

When mappings are omitted, every distinct non-blank source key
is expected at the destination with the same value. An explicitly
empty mapping collection means that no replication is expected.

Blank and missing business keys are reported separately.
Non-blank business keys are compared exactly. The audit does
not infer replication links through fuzzy name matching.

An unmatched destination record is classified as local or
unexpected only when an explicit prefix convention supports
that interpretation. Otherwise, it remains unclassified.

## Cardinality and field comparison

Missing records and ambiguous cardinalities are retained as
independent issues. An expected mapping may have several issues
simultaneously.

Attribute comparison occurs only when exactly one source and
one destination record are present. No arbitrary candidate
selection is permitted.

The default mode compares raw attribute values. Normalized
comparison is optional and reuses the shared normalization
policies. Original differences are retained in both modes.
Tax namespaces remain part of the normalized comparison.

A consistent mapping does not certify entity identity, fiscal
validity or overall dataset quality. It establishes only that
the selected attributes satisfy the configured contract.

## Computational complexity

Let n and m denote the numbers of source and destination
records, q the number of expected key mappings and k the
number of selected comparison attributes.

Hash index construction takes expected O(n + m) time under
ordinary hash table assumptions. The audit examines q mappings
and compares at most q unambiguous record pairs.

Ignoring sorting and string processing, the expected cost is
O(n + m + qk). Normalization introduces additional costs related
to the lengths of the compared attributes.

Deterministic output requires sorting mapping keys and record
identifiers. The overall sorting cost is bounded by
O((n + m + q) log(n + m + q)) comparisons.

Auxiliary storage and report size are linear in the population
and the number of mappings for a fixed number of attributes.
Ambiguous mappings do not produce a Cartesian product.

## Independent synthetic evaluation

The synthetic generator exposes a replication plan separately
from observations and evaluation truth. The plan is populated
before destination records are generated.

The audit receives observed records and the expected plan.
It does not receive generation truth. Ground truth is used
after execution to assess the output.

The evaluation checks mapping coverage, issue classification,
record identity, candidate cardinality, raw attribute
differences and complete record conservation.

All ten experimental configurations passed these checks.

The original synthetic observations and evaluation truth were
also compared with the previous generator implementation.
No differences were observed across twelve tested configurations.

## Performance measurements

The standard campaign used populations of 150, 1,000, 5,000
and 10,000 entities with seeds 137 and 509.

Each reported timing is the median of three executions of
the raw audit. Dataset generation, policy construction,
truth verification and memory measurement occur outside
the timed interval.

Peak memory is measured separately using tracemalloc. It does
not represent total process memory or all native allocations.

| Entities | Seed 137 (ms) | Seed 509 (ms) | Seed 137 peak (MiB) | Seed 509 peak (MiB) |
| ---: | ---: | ---: | ---: | ---: |
| 150 | 1.603 | 1.789 | 0.097 | 0.096 |
| 1,000 | 11.207 | 11.113 | 0.590 | 0.592 |
| 5,000 | 62.517 | 62.402 | 3.640 | 3.633 |
| 10,000 | 127.878 | 129.658 | 6.164 | 6.167 |

Increasing the underlying population from 1,000 to 10,000
entities increased the mean of the two timing medians by a
factor of approximately 11.54.

The corresponding mean measured peak Python memory increased
by approximately 10.43.

These observations are compatible with near-linear growth
over the measured range. They do not prove a strictly linear
runtime, nor do they establish production performance.

## Adverse distributions and interpretation

A clean customer dataset contained 1,000 expected mappings.
All were consistent. Five additional destination records were
retained as unclassified.

The intensive ambiguity scenario contained 1,000 expected
mappings. None had sufficient cardinality for attribute
comparison. All source mappings were ambiguous; 191 destination
mappings were missing and 809 were ambiguous.

These issue counts overlap and are not an exclusive partition.

For the standard population of 10,000 entities with seed 137,
5,324 mappings were consistent, 3,466 had raw field differences,
and 1,210 could not be compared because of missing or ambiguous
records.

The normalized audit did not increase the consistency count
in the ten measured configurations. These synthetic anomalies
are not necessarily removable through the default normalization
policy. Separate unit tests exercise normalization equivalence.

The experimental truth verification primarily assesses raw
audit decisions. The normalized audit is not independently
validated against a separate normalization-aware truth model.

## Reproduction

Run from the repository root using Python 3.13:

    python benchmarks/evaluate_replication.py --sizes 150 1000 5000 10000 --seeds 137 509 --repetitions 3 --output artifacts/replication.json

The original experimental snapshot is retained in
`benchmarks/results/replication_phase4.json`.

The measurements describe synthetic workloads on one
development machine. They exclude input parsing and report
serialization and should not be interpreted as end-to-end
Business Central processing times.
