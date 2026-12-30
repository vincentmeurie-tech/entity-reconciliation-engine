"""Measure reference and optimized matching at identical output quality."""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import tracemalloc
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from entity_reconciliation.evaluation import PairMetrics, evaluate_pairs
from entity_reconciliation.matching import (
    CandidateMatch,
    MatchingPolicy,
    exhaustive_matches,
    prepare_scope,
)
from entity_reconciliation.models import Dataset
from entity_reconciliation.optimized import (
    OptimizationStats,
    OptimizedResult,
    optimized_matches,
)
from entity_reconciliation.synthetic import SyntheticBatch, SyntheticConfig, generate

type RunOutput = tuple[CandidateMatch, ...] | OptimizedResult
type Runner = Callable[[], RunOutput]


@dataclass(frozen=True, slots=True)
class Measurement:
    profile: str
    seed: int
    entities: int
    scope: str
    left_records: int
    right_records: int | None
    baseline_similarity_comparisons: int
    optimized_stats: OptimizationStats
    exhaustive_times_ms: tuple[float, ...]
    optimized_times_ms: tuple[float, ...]
    exhaustive_peak_bytes: int | None
    optimized_peak_bytes: int | None
    metrics: PairMetrics


def matches(output: RunOutput) -> tuple[CandidateMatch, ...]:
    return output.matches if isinstance(output, OptimizedResult) else output


def verify(
    output: RunOutput,
    expected: tuple[CandidateMatch, ...],
) -> None:
    if matches(output) != expected:
        raise RuntimeError("Optimized and reference outputs differ.")


def timed_run(
    runner: Runner,
    expected: tuple[CandidateMatch, ...],
) -> float:
    gc.collect()

    start = perf_counter_ns()
    result = runner()
    elapsed_ms = (perf_counter_ns() - start) / 1_000_000

    verify(result, expected)

    return elapsed_ms


def memory_run(
    runner: Runner,
    expected: tuple[CandidateMatch, ...],
) -> int:
    gc.collect()
    tracemalloc.start()

    try:
        result = runner()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    verify(result, expected)

    return peak


def unicode_dataset(dataset: Dataset) -> Dataset:
    """Force the conservative Unicode path for a controlled stress test."""
    return replace(
        dataset,
        records=tuple(
            replace(
                record,
                name="\u6771\u4eac " + record.name,
            )
            if record.name is not None
            else record
            for record in dataset.records
        ),
    )


def measure(
    batch: SyntheticBatch,
    config: SyntheticConfig,
    profile: str,
    scope: str,
    repetitions: int,
    max_pairs: int,
    memory_max_pairs: int,
    measure_memory: bool,
) -> Measurement:
    left = batch.reference
    right = batch.replicas[0] if scope == "cross" else None

    if profile == "unicode_fallback":
        left = unicode_dataset(left)

        if right is not None:
            right = unicode_dataset(right)

    n = len(left.records)
    m = len(right.records) if right is not None else None

    possible = n * (n - 1) // 2 if m is None else n * m

    if possible > max_pairs:
        raise ValueError(f"Pair budget exceeded: {possible}")

    policy = MatchingPolicy(threshold=85.0)

    source, target = prepare_scope(left, right, policy)
    named_left = sum(record.name is not None for record in source)

    if target is None:
        baseline_comparisons = named_left * (named_left - 1) // 2
    else:
        named_right = sum(record.name is not None for record in target)
        baseline_comparisons = named_left * named_right

    del source, target

    def reference() -> tuple[CandidateMatch, ...]:
        return exhaustive_matches(left, right, policy)

    def optimized() -> OptimizedResult:
        return optimized_matches(left, right, policy)

    # Warm-up runs also establish the exact expected output.
    expected = reference()
    first_optimized = optimized()
    verify(first_optimized, expected)

    stats = first_optimized.stats

    if stats.possible_pairs != possible:
        raise RuntimeError("Inconsistent possible-pair count.")

    if stats.similarity_comparisons > baseline_comparisons:
        raise RuntimeError("Optimization comparison count exceeds baseline.")

    del first_optimized

    durations: dict[str, list[float]] = {
        "exhaustive": [],
        "optimized": [],
    }

    runners: tuple[tuple[str, Runner], ...] = (
        ("exhaustive", reference),
        ("optimized", optimized),
    )

    # Alternate execution order to reduce systematic ordering effects.
    for index in range(repetitions):
        order = runners if index % 2 == 0 else tuple(reversed(runners))

        for name, runner in order:
            durations[name].append(timed_run(runner, expected))

    reference_peak = None
    optimized_peak = None

    # Memory instrumentation is deliberately separated from timing.
    if measure_memory and possible <= memory_max_pairs:
        reference_peak = memory_run(reference, expected)
        optimized_peak = memory_run(optimized, expected)

    metrics = evaluate_pairs(
        left,
        right,
        (match.pair for match in expected),
        batch.truth,
    )

    return Measurement(
        profile=profile,
        seed=config.seed,
        entities=config.entity_count,
        scope=scope,
        left_records=n,
        right_records=m,
        baseline_similarity_comparisons=baseline_comparisons,
        optimized_stats=stats,
        exhaustive_times_ms=tuple(durations["exhaustive"]),
        optimized_times_ms=tuple(durations["optimized"]),
        exhaustive_peak_bytes=reference_peak,
        optimized_peak_bytes=optimized_peak,
        metrics=metrics,
    )


def display(row: Measurement) -> None:
    baseline = row.baseline_similarity_comparisons
    optimized = row.optimized_stats.similarity_comparisons

    reduction = 100.0 * (1.0 - optimized / baseline) if baseline > 0 else 0.0

    reference_ms = median(row.exhaustive_times_ms)
    optimized_ms = median(row.optimized_times_ms)

    speedup = reference_ms / optimized_ms if optimized_ms > 0 else None

    ref_memory = (
        f"{row.exhaustive_peak_bytes / 2**20:.2f}"
        if row.exhaustive_peak_bytes is not None
        else "N/A"
    )

    opt_memory = (
        f"{row.optimized_peak_bytes / 2**20:.2f}" if row.optimized_peak_bytes is not None else "N/A"
    )

    speedup_text = f"{speedup:.3f}" if speedup is not None else "N/A"

    f1 = row.metrics.f1
    f1_text = f"{100 * f1:.2f}%" if f1 is not None else "N/A"

    print(
        f"{row.profile},{row.seed},{row.entities},{row.scope},"
        f"{row.left_records},{row.right_records},"
        f"{row.optimized_stats.possible_pairs},"
        f"{baseline},{optimized},{reduction:.3f}%,"
        f"{row.optimized_stats.exact_seed_pairs},"
        f"{row.optimized_stats.prefix_candidate_pairs},"
        f"{row.optimized_stats.length_rejected},"
        f"{row.optimized_stats.histogram_rejected},"
        f"{row.optimized_stats.fallback_pairs},"
        f"{reference_ms:.3f},{optimized_ms:.3f},{speedup_text},"
        f"{ref_memory},{opt_memory},{f1_text},PASS",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument("--sizes", nargs="+", type=int, default=[150, 500, 1000])
    parser.add_argument("--seeds", nargs="+", type=int, default=[137, 509])
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--max-pairs", type=int, default=2_000_000)
    parser.add_argument("--memory-max-pairs", type=int, default=350_000)
    parser.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()

    if args.repetitions < 1:
        raise ValueError("At least one timing repetition is required.")

    if any(size < 1 for size in args.sizes):
        raise ValueError("Dataset sizes must be positive.")

    rows: list[Measurement] = []
    configurations = []

    jobs: list[tuple[str, int, int]] = [
        ("standard", seed, size) for size in args.sizes for seed in args.seeds
    ]

    jobs.extend(
        [
            ("homonym_stress", args.seeds[0], 150),
            ("unicode_fallback", args.seeds[0], 150),
        ]
    )

    print("=== CONTROLLED OPTIMIZATION BENCHMARK ===", flush=True)

    print(
        "profile,seed,entities,scope,left_records,right_records,"
        "possible_pairs,baseline_scores,optimized_scores,reduction,"
        "exact_seeds,prefix_candidates,length_rejected,histogram_rejected,"
        "fallback_pairs,reference_median_ms,optimized_median_ms,"
        "speedup,reference_peak_mib,optimized_peak_mib,f1,equivalence",
        flush=True,
    )

    for profile, seed, size in jobs:
        config = SyntheticConfig(
            seed=seed,
            entity_count=size,
            local_entities_per_replica=max(1, size // 10),
        )

        if profile == "homonym_stress":
            config = replace(
                config,
                rates=replace(config.rates, homonym=1.0),
            )

        configurations.append({"profile": profile, "config": asdict(config)})

        batch = generate(config)

        for scope in ("intra", "cross"):
            row = measure(
                batch,
                config,
                profile,
                scope,
                args.repetitions,
                args.max_pairs,
                args.memory_max_pairs,
                measure_memory=seed == args.seeds[0],
            )

            rows.append(row)
            display(row)

    args.output.parent.mkdir(parents=True, exist_ok=True)

    metadata = {
        "python": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "logical_cpu_count": os.cpu_count(),
        "rapidfuzz": version("rapidfuzz"),
        "threshold": 85.0,
        "warmup_runs_per_strategy": 1,
        "timing_repetitions": args.repetitions,
        "timing_summary": "median",
        "max_pairs": args.max_pairs,
        "memory_max_pairs": args.memory_max_pairs,
        "memory_method": "tracemalloc peak Python allocations",
        "configurations": configurations,
    }

    args.output.write_text(
        json.dumps(
            {
                "metadata": metadata,
                "measurements": [asdict(row) for row in rows],
            },
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"\nMeasurements: {len(rows)}")
    print(f"Results saved: {args.output}")
    print("PASS: Full output equivalence for every measured run.")


if __name__ == "__main__":
    main()
