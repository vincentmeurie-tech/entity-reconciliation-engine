"""Explainable pairwise entity matching."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from rapidfuzz import fuzz

from entity_reconciliation.models import Dataset, RecordId
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    NormalizedTaxIdentifier,
    TaxNormalizationPolicy,
    normalize_name,
    normalize_tax_identifier,
)


def _record_key(record_id: RecordId) -> tuple[str, str]:
    return record_id.dataset_id.value, record_id.value


@dataclass(frozen=True, slots=True)
class RecordPair:
    """Canonical unordered pair of distinct records."""

    first: RecordId
    second: RecordId

    def __post_init__(self) -> None:
        if _record_key(self.first) >= _record_key(self.second):
            raise ValueError("Record pairs must be distinct and canonical.")

    @classmethod
    def of(cls, left: RecordId, right: RecordId) -> RecordPair:
        if _record_key(left) > _record_key(right):
            left, right = right, left

        return cls(left, right)

    def sort_key(self) -> tuple[str, str, str, str]:
        return (*_record_key(self.first), *_record_key(self.second))


class TaxRelation(StrEnum):
    EXACT = "exact"
    CONFLICT = "conflict"
    UNSCOPED_EQUAL = "unscoped_equal"
    INCOMPARABLE = "incomparable"
    MISSING = "missing"


class MatchReason(StrEnum):
    TAX_EXACT = "tax_exact"
    TAX_UNSCOPED_EQUAL = "tax_unscoped_equal"
    NAME_SIMILAR = "name_similar"
    BUSINESS_CODE_EQUAL = "business_code_equal"


@dataclass(frozen=True, slots=True)
class MatchingPolicy:
    threshold: float = 85.0
    name_policy: NameNormalizationPolicy = NameNormalizationPolicy()
    tax_policy: TaxNormalizationPolicy = TaxNormalizationPolicy()
    include_unscoped_tax_matches: bool = True
    include_business_code_matches: bool = False

    def __post_init__(self) -> None:
        if not 0.0 <= self.threshold <= 100.0:
            raise ValueError("Similarity threshold must be between 0 and 100.")


@dataclass(frozen=True, slots=True)
class PreparedRecord:
    record_id: RecordId
    name: str | None
    tax_id: NormalizedTaxIdentifier | None
    business_code: str | None


@dataclass(frozen=True, slots=True)
class MatchEvidence:
    name_similarity: float | None
    name_exact: bool
    tax_relation: TaxRelation
    business_code_equal: bool


@dataclass(frozen=True, slots=True)
class CandidateMatch:
    pair: RecordPair
    evidence: MatchEvidence
    reasons: frozenset[MatchReason]

    @property
    def conflicting(self) -> bool:
        return self.evidence.tax_relation is TaxRelation.CONFLICT


def prepare_dataset(
    dataset: Dataset,
    policy: MatchingPolicy,
) -> tuple[PreparedRecord, ...]:
    """Normalize each record once before pair generation."""
    return tuple(
        PreparedRecord(
            record_id=record.record_id,
            name=normalize_name(record.name, policy.name_policy),
            tax_id=normalize_tax_identifier(record.tax_id, policy.tax_policy),
            business_code=(
                record.business_code
                if record.business_code and record.business_code.strip()
                else None
            ),
        )
        for record in sorted(
            dataset.records,
            key=lambda item: _record_key(item.record_id),
        )
    )


def prepare_scope(
    left: Dataset,
    right: Dataset | None,
    policy: MatchingPolicy,
) -> tuple[tuple[PreparedRecord, ...], tuple[PreparedRecord, ...] | None]:
    if right is not None:
        if left.id == right.id:
            raise ValueError("Cross-dataset resolution requires distinct datasets.")

        if left.kind is not right.kind:
            raise ValueError("Cannot reconcile different entity categories.")

    return (
        prepare_dataset(left, policy),
        prepare_dataset(right, policy) if right is not None else None,
    )


def _tax_relation(
    left: NormalizedTaxIdentifier | None,
    right: NormalizedTaxIdentifier | None,
) -> TaxRelation:
    if left is None or right is None:
        return TaxRelation.MISSING

    if left.namespace is None or right.namespace is None:
        if left.value == right.value:
            return TaxRelation.UNSCOPED_EQUAL

        return TaxRelation.INCOMPARABLE

    if left.namespace != right.namespace:
        return TaxRelation.INCOMPARABLE

    if left.value == right.value:
        return TaxRelation.EXACT

    return TaxRelation.CONFLICT


def evaluate_pair(
    left: PreparedRecord,
    right: PreparedRecord,
    policy: MatchingPolicy,
) -> CandidateMatch | None:
    """Evaluate every available signal without discarding contradictions."""
    tax_relation = _tax_relation(left.tax_id, right.tax_id)

    name_exact = left.name is not None and left.name == right.name

    similarity = (
        float(fuzz.token_sort_ratio(left.name, right.name))
        if left.name is not None and right.name is not None
        else None
    )

    code_equal = left.business_code is not None and left.business_code == right.business_code

    reasons: set[MatchReason] = set()

    if tax_relation is TaxRelation.EXACT:
        reasons.add(MatchReason.TAX_EXACT)

    if tax_relation is TaxRelation.UNSCOPED_EQUAL and policy.include_unscoped_tax_matches:
        reasons.add(MatchReason.TAX_UNSCOPED_EQUAL)

    if similarity is not None and similarity >= policy.threshold:
        reasons.add(MatchReason.NAME_SIMILAR)

    if code_equal and policy.include_business_code_matches:
        reasons.add(MatchReason.BUSINESS_CODE_EQUAL)

    if not reasons:
        return None

    return CandidateMatch(
        pair=RecordPair.of(left.record_id, right.record_id),
        evidence=MatchEvidence(
            name_similarity=similarity,
            name_exact=name_exact,
            tax_relation=tax_relation,
            business_code_equal=code_equal,
        ),
        reasons=frozenset(reasons),
    )


def check_candidate_limit(count: int, maximum: int) -> None:
    """Reject oversized result sets; never return a truncated result."""
    if count > maximum:
        raise ValueError(
            f"Candidate limit exceeded ({maximum}); increase --max-candidates explicitly."
        )


def exhaustive_matches(
    left: Dataset,
    right: Dataset | None = None,
    policy: MatchingPolicy | None = None,
    *,
    max_candidates: int | None = None,
) -> tuple[CandidateMatch, ...]:
    """Reference algorithm evaluating every eligible pair."""
    active_policy = policy if policy is not None else MatchingPolicy()
    source, target = prepare_scope(left, right, active_policy)

    intra_dataset = target is None
    search = source if intra_dataset else target

    if search is None:
        raise RuntimeError("Matching scope is missing.")

    results: list[CandidateMatch] = []

    for i, first in enumerate(source):
        start = i + 1 if intra_dataset else 0

        for j in range(start, len(search)):
            result = evaluate_pair(first, search[j], active_policy)

            if result is not None:
                results.append(result)
                if max_candidates is not None:
                    check_candidate_limit(len(results), max_candidates)

    return tuple(sorted(results, key=lambda match: match.pair.sort_key()))
