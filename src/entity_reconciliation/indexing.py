"""Exact candidate selection using hash-based indexes."""

from collections import defaultdict
from collections.abc import Iterator

from entity_reconciliation.matching import (
    MatchingPolicy,
    PreparedRecord,
    RecordPair,
    check_candidate_limit,
    prepare_scope,
)
from entity_reconciliation.models import Dataset


def _keys(
    record: PreparedRecord,
    policy: MatchingPolicy,
    *,
    query: bool,
) -> Iterator[tuple[str, ...]]:
    if record.name is not None:
        yield ("name", record.name)

    if policy.include_business_code_matches and record.business_code is not None:
        yield ("code", record.business_code)

    tax = record.tax_id

    if tax is None:
        return

    if tax.namespace is not None:
        yield ("tax_scoped", tax.namespace, tax.value)

    if not policy.include_unscoped_tax_matches:
        return

    if query:
        if tax.namespace is None:
            yield ("tax_any", tax.value)
        else:
            yield ("tax_unknown", tax.value)

    else:
        yield ("tax_any", tax.value)

        if tax.namespace is None:
            yield ("tax_unknown", tax.value)


def exact_candidate_pairs(
    left: Dataset,
    right: Dataset | None = None,
    policy: MatchingPolicy | None = None,
    *,
    max_candidates: int | None = None,
) -> tuple[RecordPair, ...]:
    """Select pairs sharing an eligible exact matching attribute."""
    active_policy = policy if policy is not None else MatchingPolicy()
    source, target = prepare_scope(left, right, active_policy)

    return exact_pairs_from_prepared(source, target, active_policy, max_candidates=max_candidates)


def exact_pairs_from_prepared(
    source: tuple[PreparedRecord, ...],
    target: tuple[PreparedRecord, ...] | None,
    active_policy: MatchingPolicy,
    *,
    max_candidates: int | None = None,
) -> tuple[RecordPair, ...]:
    """Reuse exact indexing over an already validated and normalized scope."""
    search = source if target is None else target

    index: dict[tuple[str, ...], list[PreparedRecord]] = defaultdict(list)

    for record in search:
        for key in _keys(record, active_policy, query=False):
            index[key].append(record)

    candidates: set[RecordPair] = set()

    for first in source:
        for key in _keys(first, active_policy, query=True):
            for second in index.get(key, []):
                if first.record_id != second.record_id:
                    candidates.add(RecordPair.of(first.record_id, second.record_id))
                    if max_candidates is not None:
                        check_candidate_limit(len(candidates), max_candidates)

    return tuple(sorted(candidates, key=RecordPair.sort_key))
