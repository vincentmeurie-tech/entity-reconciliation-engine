import pytest

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)
from entity_reconciliation.replication import (
    ComparisonMode,
    KeyMapping,
    ReplicationField,
    ReplicationIssue,
    ReplicationPolicy,
    audit_replication,
)


def dataset(
    label: str,
    *rows: tuple[str | None, str | None, TaxIdentifier | None],
) -> Dataset:
    dataset_id = DatasetId(label)

    return Dataset(
        dataset_id,
        EntityKind.VENDOR,
        tuple(
            EntityRecord(
                RecordId(dataset_id, str(index)),
                EntityKind.VENDOR,
                code,
                name,
                tax_id,
            )
            for index, (code, name, tax_id) in enumerate(rows)
        ),
    )


def test_consistent_replication() -> None:
    tax = TaxIdentifier("SYN-001", "SYNTHETIC")
    source = dataset("source", ("A", "Alpha", tax))
    target = dataset("target", ("A", "Alpha", tax))

    report = audit_replication(source, target)

    (check,) = report.checks

    assert check.consistent
    assert check.reference_records == (source.records[0].record_id,)
    assert check.replica_records == (target.records[0].record_id,)
    assert check.differences == ()
    assert report.consistent_count == 1
    assert report.inconsistent_count == 0


def test_raw_and_normalized_comparison() -> None:
    source = dataset(
        "source",
        ("A", "Alpha Trading", TaxIdentifier("SYN-001", "TEST")),
    )
    target = dataset(
        "target",
        ("A", "ALPHA TRADING", TaxIdentifier("SYN001", "TEST")),
    )

    (raw,) = audit_replication(source, target).checks

    (normalized,) = audit_replication(
        source,
        target,
        ReplicationPolicy(mode=ComparisonMode.NORMALIZED),
    ).checks

    assert raw.issues == (ReplicationIssue.FIELD_MISMATCH,)
    assert normalized.consistent
    assert raw.differences == normalized.differences
    assert len(raw.differences) == 2
    assert all(item.normalized_equal for item in raw.differences)


def test_missing_source_and_replica() -> None:
    source = dataset("source")
    target = dataset("target")

    (check,) = audit_replication(
        source,
        target,
        ReplicationPolicy(mappings=(KeyMapping("A", "A"),)),
    ).checks

    assert set(check.issues) == {
        ReplicationIssue.MISSING_REFERENCE,
        ReplicationIssue.MISSING_REPLICA,
    }
    assert not check.consistent
    assert not check.differences


def test_multiple_candidates_are_preserved() -> None:
    source = dataset(
        "source",
        ("A", "Alpha", None),
        ("A", "Beta", None),
    )
    target = dataset(
        "target",
        ("A", "Alpha", None),
        ("A", "Gamma", None),
    )

    (check,) = audit_replication(source, target).checks

    assert len(check.reference_records) == 2
    assert len(check.replica_records) == 2
    assert set(check.issues) == {
        ReplicationIssue.AMBIGUOUS_REFERENCE,
        ReplicationIssue.AMBIGUOUS_REPLICA,
    }
    assert check.differences == ()


def test_explicit_mappings_and_scope() -> None:
    source = dataset(
        "source",
        ("MASTER-1", "Alpha", None),
        ("MASTER-2", "Beta", None),
    )
    target = dataset(
        "target",
        ("REPLICA-1", "Alpha", None),
        ("LOCAL-1", "Gamma", None),
    )

    report = audit_replication(
        source,
        target,
        ReplicationPolicy(
            mappings=(KeyMapping("MASTER-1", "REPLICA-1"),),
        ),
    )

    assert len(report.checks) == 1
    assert report.checks[0].consistent
    assert report.unplanned_reference == (source.records[1].record_id,)
    assert report.unclassified_replica == (target.records[1].record_id,)
    assert report.local_records == ()


def test_explicit_prefix_classification() -> None:
    source = dataset("source", ("A", "Alpha", None))
    target = dataset(
        "target",
        ("A", "Alpha", None),
        ("LOCAL-1", "Beta", None),
        ("REPLICA-9", "Gamma", None),
        ("UNKNOWN", "Delta", None),
    )

    report = audit_replication(
        source,
        target,
        ReplicationPolicy(
            local_prefixes=("LOCAL-",),
            replica_prefixes=("REPLICA-",),
        ),
    )

    assert report.consistent_count == 1
    assert report.local_records == (target.records[1].record_id,)
    assert report.unexpected_replica == (target.records[2].record_id,)
    assert report.unclassified_replica == (target.records[3].record_id,)


def test_invalid_keys_are_not_joined() -> None:
    source = dataset(
        "source",
        (None, "Alpha", None),
        (" ", "Beta", None),
    )
    target = dataset(
        "target",
        ("", "Alpha", None),
        (None, "Beta", None),
    )

    report = audit_replication(source, target)

    assert report.checks == ()
    assert len(report.invalid_reference_keys) == 2
    assert len(report.invalid_replica_keys) == 2


def test_selected_fields_and_namespace_conflict() -> None:
    source = dataset(
        "source",
        ("A", "Alpha", TaxIdentifier("001", "X")),
    )
    target = dataset(
        "target",
        ("A", "Beta", TaxIdentifier("001", "Y")),
    )

    (check,) = audit_replication(
        source,
        target,
        ReplicationPolicy(
            fields=(ReplicationField.TAX_ID,),
            mode=ComparisonMode.NORMALIZED,
        ),
    ).checks

    assert len(check.differences) == 1
    assert check.differences[0].field is ReplicationField.TAX_ID
    assert not check.differences[0].normalized_equal
    assert check.issues == (ReplicationIssue.FIELD_MISMATCH,)


def test_order_independence() -> None:
    source = dataset(
        "source",
        ("B", "Beta", None),
        ("A", "Alpha", None),
    )
    target = dataset(
        "target",
        ("A", "Alpha", None),
        ("B", "Beta", None),
        ("A", "Other", None),
    )

    reversed_source = Dataset(source.id, source.kind, tuple(reversed(source.records)))
    reversed_target = Dataset(target.id, target.kind, tuple(reversed(target.records)))

    assert audit_replication(source, target) == audit_replication(reversed_source, reversed_target)


def test_invalid_scope() -> None:
    source = dataset("source")

    with pytest.raises(ValueError):
        audit_replication(source, source)

    target = Dataset(DatasetId("target"), EntityKind.CUSTOMER)

    with pytest.raises(ValueError):
        audit_replication(source, target)


def test_empty_explicit_mapping() -> None:
    source = dataset("source", ("A", "Alpha", None))
    target = dataset("target", ("A", "Alpha", None))

    report = audit_replication(source, target, ReplicationPolicy(mappings=()))

    assert report.checks == ()
    assert report.unplanned_reference == (source.records[0].record_id,)
    assert report.unclassified_replica == (target.records[0].record_id,)


def test_duplicate_mappings_are_rejected() -> None:
    with pytest.raises(ValueError):
        ReplicationPolicy(mappings=(KeyMapping("A", "X"), KeyMapping("A", "Y")))

    with pytest.raises(ValueError):
        ReplicationPolicy(mappings=(KeyMapping("A", "X"), KeyMapping("B", "X")))


def test_overlapping_prefixes_are_rejected() -> None:
    with pytest.raises(ValueError):
        ReplicationPolicy(
            local_prefixes=("A",),
            replica_prefixes=("AB",),
        )
