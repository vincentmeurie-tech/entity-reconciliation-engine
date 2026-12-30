"""Initial, bounded evaluation of the reference matching strategies."""

import argparse
import json
import platform
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from entity_reconciliation.evaluation import PairMetrics, evaluate_pairs
from entity_reconciliation.indexing import exact_candidate_pairs
from entity_reconciliation.matching import MatchingPolicy, exhaustive_matches
from entity_reconciliation.synthetic import SyntheticConfig, generate


@dataclass(frozen=True, slots=True)
class Measurement:
    seed: int
    scope: str
    strategy: str
    threshold: float | None
    left_records: int
    right_records: int | None
    elapsed_ms: float
    metrics: PairMetrics
    nonconflicting: PairMetrics | None


def aggregate(metrics: Iterable[PairMetrics]) -> PairMetrics:
    values = list(metrics)

    return PairMetrics(
        sum(item.true_positives for item in values),
        sum(item.false_positives for item in values),
        sum(item.false_negatives for item in values),
        sum(item.true_negatives for item in values),
    )


def metric_value(value: float | None) -> str:
    return "N/A" if value is None else f"{100 * value:.2f}%"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 73, 101])
    parser.add_argument("--entities", type=int, default=150)
    parser.add_argument("--local", type=int, default=15)
    parser.add_argument(
        "--thresholds",
        nargs="+",
        type=float,
        default=[75, 80, 85, 90, 95, 100],
    )
    parser.add_argument("--max-pairs", type=int, default=100_000)
    parser.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()
    rows: list[Measurement] = []
    configurations = []

    for seed in args.seeds:
        config = SyntheticConfig(
            seed=seed,
            entity_count=args.entities,
            local_entities_per_replica=args.local,
        )

        configurations.append(asdict(config))
        batch = generate(config)
        left = batch.reference

        for scope, right in (
            ("intra", None),
            ("cross", batch.replicas[0]),
        ):
            n = len(left.records)
            m = len(right.records) if right is not None else None

            possible = n * (n - 1) // 2 if m is None else n * m

            if possible > args.max_pairs:
                raise ValueError(f"Pair budget exceeded: {scope}, seed={seed}, pairs={possible}")

            start = perf_counter_ns()
            pairs = exact_candidate_pairs(left, right)
            elapsed_ms = (perf_counter_ns() - start) / 1_000_000

            metrics = evaluate_pairs(left, right, pairs, batch.truth)

            rows.append(
                Measurement(
                    seed,
                    scope,
                    "exact",
                    None,
                    n,
                    m,
                    elapsed_ms,
                    metrics,
                    None,
                )
            )

            for threshold in args.thresholds:
                policy = MatchingPolicy(threshold=threshold)

                start = perf_counter_ns()
                matches = exhaustive_matches(left, right, policy)
                elapsed_ms = (perf_counter_ns() - start) / 1_000_000

                metrics = evaluate_pairs(
                    left,
                    right,
                    (match.pair for match in matches),
                    batch.truth,
                )

                nonconflicting = evaluate_pairs(
                    left,
                    right,
                    (match.pair for match in matches if not match.conflicting),
                    batch.truth,
                )

                rows.append(
                    Measurement(
                        seed,
                        scope,
                        "exhaustive",
                        threshold,
                        n,
                        m,
                        elapsed_ms,
                        metrics,
                        nonconflicting,
                    )
                )

    metadata = {
        "python": platform.python_version(),
        "platform": platform.system(),
        "rapidfuzz": version("rapidfuzz"),
        "configurations": configurations,
        "max_pairs": args.max_pairs,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)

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

    print("=== MICRO-AGGREGATED RESULTS BY SCOPE ===")
    print(
        "scope,strategy,threshold,tp,fp,fn,tn,"
        "precision,recall,f1,conflict_tp,conflict_fp,"
        "nonconflict_precision,nonconflict_recall,total_ms"
    )

    for scope in ("intra", "cross"):
        strategies = [
            ("exact", None),
            *(("exhaustive", threshold) for threshold in args.thresholds),
        ]

        for strategy, threshold in strategies:
            selected = [
                row
                for row in rows
                if row.scope == scope and row.strategy == strategy and row.threshold == threshold
            ]

            metrics = aggregate(row.metrics for row in selected)

            filtered = [row.nonconflicting for row in selected if row.nonconflicting is not None]

            if filtered:
                clean = aggregate(filtered)
                conflict_tp = str(metrics.true_positives - clean.true_positives)
                conflict_fp = str(metrics.false_positives - clean.false_positives)
                clean_precision = metric_value(clean.precision)
                clean_recall = metric_value(clean.recall)
            else:
                conflict_tp = "N/A"
                conflict_fp = "N/A"
                clean_precision = "N/A"
                clean_recall = "N/A"

            print(
                f"{scope},{strategy},{threshold},"
                f"{metrics.true_positives},{metrics.false_positives},"
                f"{metrics.false_negatives},{metrics.true_negatives},"
                f"{metric_value(metrics.precision)},"
                f"{metric_value(metrics.recall)},"
                f"{metric_value(metrics.f1)},"
                f"{conflict_tp},{conflict_fp},"
                f"{clean_precision},{clean_recall},"
                f"{sum(row.elapsed_ms for row in selected):.2f}"
            )

    print(f"\nMeasurements: {len(rows)}")
    print(f"Results saved: {args.output}")


if __name__ == "__main__":
    main()
