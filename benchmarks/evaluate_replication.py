"""Benchmark replication auditing against synthetic generation truth."""

import argparse
import gc
import json
import platform
import tracemalloc
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from entity_reconciliation.models import Dataset, EntityKind
from entity_reconciliation.replication import (
    ComparisonMode,
    KeyMapping,
    ReplicationIssue,
    ReplicationPolicy,
    ReplicationReport,
    audit_replication,
)
from entity_reconciliation.synthetic import (
    ScenarioRates,
    SyntheticBatch,
    SyntheticConfig,
    generate,
)


@dataclass(frozen=True, slots=True)
class Measurement:
    profile: str
    seed: int
    entities: int
    source_records: int
    target_records: int
    expected_mappings: int
    comparable_mappings: int
    raw_consistent: int
    normalized_consistent: int
    issues: dict[str, int]
    unplanned_reference: int
    unclassified_replica: int
    times_ms: tuple[float, ...]
    median_ms: float
    peak_python_bytes: int
    truth_verified: bool


def verify_truth(
    batch: SyntheticBatch,
    replica: Dataset,
    report: ReplicationReport,
) -> int:
    source_by_id = {record.record_id: record for record in batch.reference.records}

    source_counts = Counter(record.business_code for record in batch.reference.records)

    target_counts = Counter(record.business_code for record in replica.records)

    checks = {item.mapping.reference_code: item for item in report.checks}

    if set(checks) != set(batch.replication_keys):
        raise AssertionError("Replication plan coverage mismatch.")

    links = [item for item in batch.replication_truth if item.replica_dataset_id == replica.id]

    if len(links) != len(checks):
        raise AssertionError("Ground truth cardinality mismatch.")

    comparable = 0

    for link in links:
        source_record = source_by_id[link.reference_record_id]
        code = source_record.business_code

        if code is None:
            raise AssertionError("Synthetic primary key is missing.")

        check = checks[code]
        expected_issues: set[ReplicationIssue] = set()

        if source_counts[code] > 1:
            expected_issues.add(ReplicationIssue.AMBIGUOUS_REFERENCE)

        if link.replica_record_id is None:
            expected_issues.add(ReplicationIssue.MISSING_REPLICA)
        elif target_counts[code] > 1:
            expected_issues.add(ReplicationIssue.AMBIGUOUS_REPLICA)

        if link.reference_record_id not in check.reference_records:
            raise AssertionError("Reference identity was lost.")

        if link.replica_record_id is not None:
            if link.replica_record_id not in check.replica_records:
                raise AssertionError("Replica identity was lost.")

        if len(check.reference_records) != source_counts[code]:
            raise AssertionError("Reference cardinality mismatch.")

        if len(check.replica_records) != target_counts[code]:
            raise AssertionError("Replica cardinality mismatch.")

        if not expected_issues:
            comparable += 1

            actual_fields = tuple(item.field.value for item in check.differences)

            if actual_fields != link.raw_differences:
                raise AssertionError("Raw field differences mismatch.")

            if link.raw_differences:
                expected_issues.add(ReplicationIssue.FIELD_MISMATCH)

        elif check.differences:
            raise AssertionError("Ambiguous records must not be compared.")

        if set(check.issues) != expected_issues:
            raise AssertionError("Replication issue mismatch.")

    source_ids = (
        [record_id for check in report.checks for record_id in check.reference_records]
        + list(report.unplanned_reference)
        + list(report.invalid_reference_keys)
    )

    target_ids = [record_id for check in report.checks for record_id in check.replica_records] + (
        list(report.unclassified_replica)
        + list(report.local_records)
        + list(report.unexpected_replica)
        + list(report.invalid_replica_keys)
    )

    if len(source_ids) != len(batch.reference.records):
        raise AssertionError("Source record count mismatch.")

    if set(source_ids) != {record.record_id for record in batch.reference.records}:
        raise AssertionError("Source record conservation failure.")

    if len(target_ids) != len(replica.records):
        raise AssertionError("Target record count mismatch.")

    if set(target_ids) != {record.record_id for record in replica.records}:
        raise AssertionError("Target record conservation failure.")

    return comparable


def measure(
    profile: str,
    config: SyntheticConfig,
    repetitions: int,
) -> Measurement:
    batch = generate(config)
    replica = batch.replicas[0]

    mappings = tuple(KeyMapping(code, code) for code in batch.replication_keys)

    policy = ReplicationPolicy(mappings=mappings)

    reference = audit_replication(
        batch.reference,
        replica,
        policy,
    )

    comparable = verify_truth(batch, replica, reference)

    normalized = audit_replication(
        batch.reference,
        replica,
        ReplicationPolicy(
            mappings=mappings,
            mode=ComparisonMode.NORMALIZED,
        ),
    )

    if normalized.consistent_count < reference.consistent_count:
        raise AssertionError("Unexpected normalization result.")

    times: list[float] = []

    for _ in range(repetitions):
        gc.collect()
        start = perf_counter_ns()

        result = audit_replication(
            batch.reference,
            replica,
            policy,
        )

        elapsed = perf_counter_ns() - start
        times.append(elapsed / 1_000_000)

        if result != reference:
            raise AssertionError("Non-deterministic audit result.")

    gc.collect()
    tracemalloc.start()

    try:
        memory_result = audit_replication(
            batch.reference,
            replica,
            policy,
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    if memory_result != reference:
        raise AssertionError("Memory measurement changed output.")

    counts = Counter(issue.value for check in reference.checks for issue in check.issues)

    return Measurement(
        profile=profile,
        seed=config.seed,
        entities=config.entity_count,
        source_records=len(batch.reference.records),
        target_records=len(replica.records),
        expected_mappings=len(reference.checks),
        comparable_mappings=comparable,
        raw_consistent=reference.consistent_count,
        normalized_consistent=normalized.consistent_count,
        issues=dict(sorted(counts.items())),
        unplanned_reference=len(reference.unplanned_reference),
        unclassified_replica=len(reference.unclassified_replica),
        times_ms=tuple(times),
        median_ms=median(times),
        peak_python_bytes=peak,
        truth_verified=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[150, 1000, 5000, 10000],
    )
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=[137, 509],
    )
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()

    if args.repetitions < 1:
        parser.error("Repetitions must be positive.")

    if any(size < 1 for size in args.sizes):
        parser.error("Sizes must be positive.")

    configurations: list[tuple[str, SyntheticConfig]] = []

    for size in args.sizes:
        for seed in args.seeds:
            configurations.append(
                (
                    "standard",
                    SyntheticConfig(
                        seed=seed,
                        entity_count=size,
                        local_entities_per_replica=size // 10,
                    ),
                )
            )

    configurations.extend(
        [
            (
                "clean_customer",
                SyntheticConfig(
                    seed=args.seeds[0],
                    entity_count=1000,
                    kind=EntityKind.CUSTOMER,
                    rates=ScenarioRates(),
                ),
            ),
            (
                "ambiguity_stress",
                SyntheticConfig(
                    seed=args.seeds[0],
                    entity_count=1000,
                    rates=ScenarioRates(
                        duplicate=1.0,
                        duplicate_key=1.0,
                        missing_replica=0.2,
                    ),
                ),
            ),
        ]
    )

    rows: list[Measurement] = []

    print("=== REPLICATION AUDIT BENCHMARK ===")
    print(
        "profile,seed,entities,source_records,target_records,"
        "comparable,raw_consistent,normalized_consistent,"
        "missing_replica,ambiguous_reference,ambiguous_replica,"
        "field_mismatch,unplanned_reference,unclassified_replica,"
        "median_ms,peak_python_mib,truth"
    )

    for profile, config in configurations:
        row = measure(profile, config, args.repetitions)
        rows.append(row)

        print(
            f"{row.profile},{row.seed},{row.entities},"
            f"{row.source_records},{row.target_records},"
            f"{row.comparable_mappings},{row.raw_consistent},"
            f"{row.normalized_consistent},"
            f"{row.issues.get('missing_replica', 0)},"
            f"{row.issues.get('ambiguous_reference', 0)},"
            f"{row.issues.get('ambiguous_replica', 0)},"
            f"{row.issues.get('field_mismatch', 0)},"
            f"{row.unplanned_reference},{row.unclassified_replica},"
            f"{row.median_ms:.3f},"
            f"{row.peak_python_bytes / 2**20:.3f},PASS"
        )

    payload = {
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "repetitions": args.repetitions,
        "sizes": args.sizes,
        "seeds": args.seeds,
        "measurements": [asdict(row) for row in rows],
    }

    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"\nMeasurements: {len(rows)}")
    print(f"Results saved: {output}")
    print("PASS: Every configuration verified against generation truth.")


if __name__ == "__main__":
    main()
