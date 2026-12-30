"""Versioned JSON reports containing non-destructive review evidence."""

import json
from dataclasses import asdict
from pathlib import Path

from entity_reconciliation.adapters import ImportResult
from entity_reconciliation.clustering import CandidateCluster
from entity_reconciliation.execution import (
    ExecutionResult,
    MatchingExecution,
    ReplicationExecution,
)
from entity_reconciliation.matching import CandidateMatch
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    TaxNormalizationPolicy,
)

REPORT_SCHEMA_VERSION = 1


def _dataset(result: ImportResult) -> dict[str, object]:
    return {
        "dataset_id": result.dataset.id.value,
        "kind": result.dataset.kind.value,
        "rows_read": result.rows_read,
        "blank_rows": result.blank_rows,
        "record_count": len(result.dataset.records),
        "records": [asdict(record) for record in result.dataset.records],
    }


def _normalization(
    name: NameNormalizationPolicy,
    tax: TaxNormalizationPolicy,
) -> dict[str, object]:
    return {
        "name": {
            "unicode_form": name.unicode_form,
            "fold_case": name.fold_case,
            "punctuation_to_space": name.punctuation_to_space,
            "strip_diacritics": name.strip_diacritics,
            "legal_suffixes": list(name.legal_suffixes),
        },
        "tax": {
            "unicode_form": tax.unicode_form,
            "fold_case": tax.fold_case,
            "remove_whitespace": tax.remove_whitespace,
            "ignored_separators": sorted(tax.ignored_separators),
        },
    }


def _match(match: CandidateMatch) -> dict[str, object]:
    return {
        "pair": asdict(match.pair),
        "evidence": asdict(match.evidence),
        "reasons": sorted(reason.value for reason in match.reasons),
        "conflicting": match.conflicting,
    }


def _cluster(cluster: CandidateCluster) -> dict[str, object]:
    return {
        "members": [asdict(member) for member in cluster.members],
        "direct_pairs": [asdict(match.pair) for match in cluster.direct_matches],
        "eligible_pair_count": cluster.eligible_pair_count,
        "out_of_scope_pair_count": cluster.out_of_scope_pair_count,
        "density": cluster.density,
        "unlinked_eligible_pairs": cluster.unlinked_eligible_pairs,
        "complete_within_scope": cluster.complete_within_scope,
        "namespace_conflicts": [asdict(conflict) for conflict in cluster.namespace_conflicts],
    }


def _matching_document(
    result: MatchingExecution,
) -> dict[str, object]:
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "operation": result.operation.value,
        "strategy": result.strategy.value,
        "source": _dataset(result.source),
        "target": _dataset(result.target) if result.target else None,
        "policy": {
            "threshold": result.policy.threshold,
            "include_unscoped_tax_matches": (result.policy.include_unscoped_tax_matches),
            "include_business_code_matches": (result.policy.include_business_code_matches),
            "normalization": _normalization(
                result.policy.name_policy,
                result.policy.tax_policy,
            ),
        },
        "summary": {
            "possible_pairs": result.possible_pairs,
            "evaluated_pairs": result.evaluated_pairs,
            "candidate_matches": len(result.matches),
            "conflicting_matches": len(result.review.conflicting_matches),
            "clusters": len(result.review.clusters),
            "singletons": len(result.review.singletons),
            "multiple_candidates": len(result.review.multiple_candidates),
        },
        "matches": [_match(match) for match in result.matches],
        "cluster_review": {
            "clusters": [_cluster(cluster) for cluster in result.review.clusters],
            "singletons": [asdict(record_id) for record_id in result.review.singletons],
            "conflicting_pairs": [
                asdict(match.pair) for match in result.review.conflicting_matches
            ],
            "multiple_candidates": [asdict(item) for item in result.review.multiple_candidates],
        },
        "optimization_stats": (
            asdict(result.optimization_stats) if result.optimization_stats is not None else None
        ),
    }


def _replication_document(
    result: ReplicationExecution,
) -> dict[str, object]:
    policy = result.policy
    report = result.report

    review = asdict(report)

    review["checks"] = [
        {
            **asdict(check),
            "consistent": check.consistent,
        }
        for check in report.checks
    ]

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "operation": "replication",
        "source": _dataset(result.source),
        "target": _dataset(result.target),
        "policy": {
            "mode": policy.mode.value,
            "fields": [field.value for field in policy.fields],
            "mappings": (
                [asdict(mapping) for mapping in policy.mappings]
                if policy.mappings is not None
                else None
            ),
            "local_prefixes": list(policy.local_prefixes),
            "replica_prefixes": list(policy.replica_prefixes),
            "normalization": _normalization(
                policy.name_policy,
                policy.tax_policy,
            ),
        },
        "summary": {
            "expected_mappings": len(report.checks),
            "consistent": report.consistent_count,
            "inconsistent": report.inconsistent_count,
            "invalid_reference_keys": len(report.invalid_reference_keys),
            "invalid_replica_keys": len(report.invalid_replica_keys),
            "unplanned_reference": len(report.unplanned_reference),
            "local_records": len(report.local_records),
            "unexpected_replica": len(report.unexpected_replica),
            "unclassified_replica": len(report.unclassified_replica),
        },
        "replication_review": review,
    }


def build_report(result: ExecutionResult) -> dict[str, object]:
    """Build a report independently of the destination file format."""
    if isinstance(result, MatchingExecution):
        return _matching_document(result)

    return _replication_document(result)


def write_json(
    path: Path,
    document: dict[str, object],
) -> None:
    """Write a deterministic JSON document without replacing a file."""
    content = (
        json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )

    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content)
