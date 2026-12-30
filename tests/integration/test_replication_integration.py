import pytest

from entity_reconciliation.models import DatasetId
from entity_reconciliation.replication import (
    KeyMapping,
    ReplicationIssue,
    ReplicationPolicy,
    audit_replication,
)
from entity_reconciliation.synthetic import (
    ScenarioRates,
    SyntheticConfig,
    generate,
)


def test_clean_fully_replicated_population() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=30,
            local_entities_per_replica=5,
            rates=ScenarioRates(),
        )
    )

    policy = ReplicationPolicy(
        mappings=tuple(KeyMapping(code, code) for code in batch.replication_keys)
    )

    report = audit_replication(
        batch.reference,
        batch.replicas[0],
        policy,
    )

    assert len(batch.replication_keys) == 30
    assert report.consistent_count == 30
    assert report.inconsistent_count == 0
    assert len(report.unclassified_replica) == 5
    assert report.unexpected_replica == ()


def test_complete_replication_failure() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=20,
            local_entities_per_replica=0,
            rates=ScenarioRates(missing_replica=1.0),
        )
    )

    report = audit_replication(
        batch.reference,
        batch.replicas[0],
        ReplicationPolicy(
            mappings=tuple(KeyMapping(code, code) for code in batch.replication_keys)
        ),
    )

    assert report.consistent_count == 0
    assert report.inconsistent_count == 20

    assert all(check.issues == (ReplicationIssue.MISSING_REPLICA,) for check in report.checks)


@pytest.mark.parametrize("seed", [42, 137, 509])
def test_mixed_anomalies_against_generation_truth(seed: int) -> None:
    batch = generate(
        SyntheticConfig(
            seed=seed,
            entity_count=80,
            local_entities_per_replica=10,
            replica_ids=(DatasetId("a"), DatasetId("b")),
            rates=ScenarioRates(
                duplicate=0.5,
                duplicate_key=0.5,
                name_variant=0.3,
                typo=0.2,
                missing_tax=0.15,
                conflicting_tax=0.15,
                missing_replica=0.2,
                homonym=0.2,
            ),
        )
    )

    policy = ReplicationPolicy(
        mappings=tuple(KeyMapping(code, code) for code in batch.replication_keys)
    )

    assert len(batch.replication_keys) == 80
    assert len(set(batch.replication_keys)) == 80

    source_records = {record.record_id: record for record in batch.reference.records}

    for replica in batch.replicas:
        report = audit_replication(batch.reference, replica, policy)

        checks = {check.mapping.reference_code: check for check in report.checks}

        assert len(checks) == 80

        links = [item for item in batch.replication_truth if item.replica_dataset_id == replica.id]

        assert len(links) == 80

        for link in links:
            source = source_records[link.reference_record_id]
            code = source.business_code

            assert code is not None

            check = checks[code]

            assert source.record_id in check.reference_records

            if link.replica_record_id is None:
                assert ReplicationIssue.MISSING_REPLICA in check.issues
                assert not check.replica_records
            else:
                assert link.replica_record_id in check.replica_records

            if len(check.reference_records) > 1:
                assert ReplicationIssue.AMBIGUOUS_REFERENCE in check.issues

            if len(check.replica_records) > 1:
                assert ReplicationIssue.AMBIGUOUS_REPLICA in check.issues

            if len(check.reference_records) == 1 and len(check.replica_records) == 1:
                assert tuple(item.field.value for item in check.differences) == link.raw_differences

                assert check.consistent == (not link.raw_differences)

            else:
                assert not check.differences

        all_replica_ids = {record.record_id for record in replica.records}

        accounted_ids = {
            record_id for check in report.checks for record_id in check.replica_records
        } | set(report.unclassified_replica)

        assert accounted_ids == all_replica_ids
