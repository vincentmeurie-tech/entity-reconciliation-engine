import pytest

from entity_reconciliation.indexing import exact_candidate_pairs
from entity_reconciliation.matching import (
    MatchingPolicy,
    MatchReason,
    RecordPair,
    TaxRelation,
    exhaustive_matches,
)
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)


def record(
    dataset_id: str,
    key: str,
    name: str | None = None,
    tax: str | None = None,
    namespace: str | None = "SYNTHETIC",
    code: str | None = None,
    kind: EntityKind = EntityKind.VENDOR,
) -> EntityRecord:
    return EntityRecord(
        record_id=RecordId(DatasetId(dataset_id), key),
        kind=kind,
        business_code=code,
        name=name,
        tax_id=TaxIdentifier(tax, namespace) if tax is not None else None,
    )


def dataset(
    dataset_id: str,
    *records: EntityRecord,
    kind: EntityKind = EntityKind.VENDOR,
) -> Dataset:
    return Dataset(DatasetId(dataset_id), kind, records)


@pytest.mark.parametrize("threshold", [-1.0, 101.0, float("nan")])
def test_invalid_threshold(threshold: float) -> None:
    with pytest.raises(ValueError):
        MatchingPolicy(threshold=threshold)


def test_vat_priority_does_not_hide_third_record() -> None:
    data = dataset(
        "a",
        record("a", "1", "Alpha Trading", "001"),
        record("a", "2", "Alpha Trading", "001"),
        record("a", "3", "Alpha Trading"),
    )

    matches = exhaustive_matches(data)

    assert len(matches) == 3
    assert sum(item.evidence.tax_relation is TaxRelation.EXACT for item in matches) == 1


def test_tax_conflict_remains_review_candidate() -> None:
    data = dataset(
        "a",
        record("a", "1", "Alpha", "001"),
        record("a", "2", "Alpha", "002"),
    )

    (match,) = exhaustive_matches(data)

    assert match.conflicting
    assert match.evidence.tax_relation is TaxRelation.CONFLICT
    assert MatchReason.NAME_SIMILAR in match.reasons


@pytest.mark.parametrize(
    ("left_namespace", "right_namespace", "expected"),
    [
        ("SYNTHETIC", "SYNTHETIC", TaxRelation.EXACT),
        (None, "SYNTHETIC", TaxRelation.UNSCOPED_EQUAL),
        (None, None, TaxRelation.UNSCOPED_EQUAL),
        ("NAMESPACE_A", "NAMESPACE_B", None),
    ],
)
def test_tax_namespace_matching(
    left_namespace: str | None,
    right_namespace: str | None,
    expected: TaxRelation | None,
) -> None:
    data = dataset(
        "a",
        record("a", "1", tax="001", namespace=left_namespace),
        record("a", "2", tax="001", namespace=right_namespace),
    )

    matches = exhaustive_matches(data)

    if expected is None:
        assert not matches
    else:
        (match,) = matches
        assert match.evidence.tax_relation is expected


def test_unscoped_tax_matching_can_be_disabled() -> None:
    data = dataset(
        "a",
        record("a", "1", tax="001", namespace=None),
        record("a", "2", tax="001"),
    )

    assert not exhaustive_matches(
        data,
        policy=MatchingPolicy(include_unscoped_tax_matches=False),
    )


def test_missing_attributes_do_not_trigger_matches() -> None:
    data = dataset(
        "a",
        record("a", "1", name=" "),
        record("a", "2"),
    )

    assert exhaustive_matches(data) == ()


def test_business_code_matching_is_optional() -> None:
    data = dataset(
        "a",
        record("a", "1", code="V001"),
        record("a", "2", code="V001"),
    )

    assert not exhaustive_matches(data)

    (match,) = exhaustive_matches(
        data,
        policy=MatchingPolicy(include_business_code_matches=True),
    )

    assert match.evidence.business_code_equal
    assert match.reasons == frozenset({MatchReason.BUSINESS_CODE_EQUAL})


def test_similarity_threshold_is_inclusive() -> None:
    data = dataset(
        "a",
        record("a", "1", "abcde"),
        record("a", "2", "abcdf"),
    )

    (match,) = exhaustive_matches(
        data,
        policy=MatchingPolicy(threshold=80.0),
    )

    assert match.evidence.name_similarity == pytest.approx(80.0)

    assert not exhaustive_matches(
        data,
        policy=MatchingPolicy(threshold=80.01),
    )


def test_cross_dataset_scope_preserves_ties() -> None:
    left = dataset("a", record("a", "1", "Alpha"))
    right = dataset(
        "b",
        record("b", "1", "Alpha"),
        record("b", "2", "Alpha"),
    )

    matches = exhaustive_matches(left, right)

    assert len(matches) == 2

    assert {item.pair.second.dataset_id for item in matches} == {DatasetId("b")}


def test_incompatible_scopes_are_rejected() -> None:
    left = dataset("a")

    with pytest.raises(ValueError):
        exhaustive_matches(left, dataset("a"))

    with pytest.raises(ValueError):
        exhaustive_matches(left, dataset("b", kind=EntityKind.CUSTOMER))


def test_exhaustive_result_is_order_independent() -> None:
    records = (
        record("a", "3", "Alpha"),
        record("a", "1", "Alpha"),
        record("a", "2", "Alpha"),
    )

    assert exhaustive_matches(dataset("a", *records)) == exhaustive_matches(
        dataset("a", *reversed(records))
    )


def test_empty_and_singleton_matching() -> None:
    assert not exhaustive_matches(dataset("a"))
    assert not exhaustive_matches(dataset("a", record("a", "1")))


def test_exact_index_mixed_evidence() -> None:
    a = record("a", "1", "Alpha", "001")
    b = record("a", "2", tax="002", namespace=None)
    c = record("a", "3", code="same")

    x = record("b", "1", "Alpha", "999")
    y = record("b", "2", tax="001")
    z = record("b", "3", tax="002")
    w = record("b", "4", code="same")
    q = record("b", "5", tax="001", namespace="OTHER")

    result = exact_candidate_pairs(
        dataset("a", a, b, c),
        dataset("b", x, y, z, w, q),
        MatchingPolicy(include_business_code_matches=True),
    )

    assert set(result) == {
        RecordPair.of(a.record_id, x.record_id),
        RecordPair.of(a.record_id, y.record_id),
        RecordPair.of(b.record_id, z.record_id),
        RecordPair.of(c.record_id, w.record_id),
    }


def test_exact_index_deduplicates_pair_evidence() -> None:
    a = record("a", "1", "Alpha", "001", code="V001")
    b = record("a", "2", "Alpha", "001", code="V001")

    result = exact_candidate_pairs(
        dataset("a", b, a),
        policy=MatchingPolicy(include_business_code_matches=True),
    )

    assert result == (RecordPair.of(a.record_id, b.record_id),)


def test_exact_index_respects_unscoped_policy() -> None:
    data = dataset(
        "a",
        record("a", "1", tax="001", namespace=None),
        record("a", "2", tax="001"),
        record("a", "3", tax="001", namespace="OTHER"),
    )

    assert len(exact_candidate_pairs(data)) == 2

    assert not exact_candidate_pairs(
        data,
        policy=MatchingPolicy(include_unscoped_tax_matches=False),
    )


def test_exact_index_empty_scope() -> None:
    assert exact_candidate_pairs(dataset("a")) == ()

    assert (
        exact_candidate_pairs(
            dataset("a", record("a", "1", "Alpha")),
            dataset("b"),
        )
        == ()
    )
