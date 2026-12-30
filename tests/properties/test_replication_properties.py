from hypothesis import given
from hypothesis import strategies as st

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
)
from entity_reconciliation.replication import (
    ReplicationIssue,
    audit_replication,
)


def dataset(label: str, keys: list[str | None]) -> Dataset:
    dataset_id = DatasetId(label)

    return Dataset(
        dataset_id,
        EntityKind.VENDOR,
        tuple(
            EntityRecord(
                RecordId(dataset_id, str(index)),
                EntityKind.VENDOR,
                business_code=key,
                name="Synthetic Entity",
            )
            for index, key in enumerate(keys)
        ),
    )


keys = st.lists(
    st.sampled_from([None, "", " ", "A", "B", "C", "D"]),
    max_size=30,
)


@given(keys, keys)
def test_against_independent_scan(
    source_keys: list[str | None],
    target_keys: list[str | None],
) -> None:
    source = dataset("source", source_keys)
    target = dataset("target", target_keys)

    report = audit_replication(source, target)

    expected_keys = sorted({key for key in source_keys if key is not None and key.strip()})

    assert [item.mapping.reference_code for item in report.checks] == expected_keys

    for check in report.checks:
        key = check.mapping.reference_code

        expected_source = {
            record.record_id for record in source.records if record.business_code == key
        }

        expected_target = {
            record.record_id for record in target.records if record.business_code == key
        }

        assert set(check.reference_records) == expected_source
        assert set(check.replica_records) == expected_target

        issues: set[ReplicationIssue] = set()

        if len(expected_source) > 1:
            issues.add(ReplicationIssue.AMBIGUOUS_REFERENCE)

        if not expected_target:
            issues.add(ReplicationIssue.MISSING_REPLICA)
        elif len(expected_target) > 1:
            issues.add(ReplicationIssue.AMBIGUOUS_REPLICA)

        assert set(check.issues) == issues
        assert check.consistent == (not issues)


@given(keys, keys)
def test_record_conservation(
    source_keys: list[str | None],
    target_keys: list[str | None],
) -> None:
    source = dataset("source", source_keys)
    target = dataset("target", target_keys)

    report = audit_replication(source, target)

    observed_source = (
        [record_id for check in report.checks for record_id in check.reference_records]
        + list(report.invalid_reference_keys)
        + list(report.unplanned_reference)
    )

    observed_target = (
        [record_id for check in report.checks for record_id in check.replica_records]
        + list(report.invalid_replica_keys)
        + list(report.local_records)
        + list(report.unexpected_replica)
        + list(report.unclassified_replica)
    )

    assert len(observed_source) == len(source.records)
    assert len(observed_target) == len(target.records)

    assert set(observed_source) == {record.record_id for record in source.records}

    assert set(observed_target) == {record.record_id for record in target.records}

    assert report.consistent_count + report.inconsistent_count == len(report.checks)
