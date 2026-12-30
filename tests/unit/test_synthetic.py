import pytest

from entity_reconciliation.models import DatasetId, EntityKind
from entity_reconciliation.synthetic import (
    ScenarioRates,
    SyntheticConfig,
    generate,
)


@pytest.mark.parametrize("rate", [-0.1, 1.1, float("nan")])
def test_invalid_rate(rate: float) -> None:
    with pytest.raises(ValueError):
        ScenarioRates(duplicate=rate)


def test_excessive_tax_anomaly_probability() -> None:
    with pytest.raises(ValueError):
        ScenarioRates(missing_tax=0.8, conflicting_tax=0.5)


def test_duplicate_dataset_identifiers() -> None:
    with pytest.raises(ValueError):
        SyntheticConfig(replica_ids=(DatasetId("reference"),))


def test_negative_entity_count() -> None:
    with pytest.raises(ValueError):
        SyntheticConfig(entity_count=-1)


def test_reproducibility() -> None:
    config = SyntheticConfig(seed=42, entity_count=30)
    assert generate(config) == generate(config)


def test_seed_changes_observed_data() -> None:
    first = generate(SyntheticConfig(seed=42, entity_count=20))
    second = generate(SyntheticConfig(seed=43, entity_count=20))
    assert first.reference != second.reference


def test_ground_truth_covers_every_record() -> None:
    config = SyntheticConfig(
        entity_count=20,
        replica_ids=(DatasetId("a"), DatasetId("b")),
    )

    batch = generate(config)

    records = [
        record for dataset in (batch.reference, *batch.replicas) for record in dataset.records
    ]

    assert len(batch.truth) == len(records)

    assert {item.record_id for item in batch.truth} == {record.record_id for record in records}

    assert len(batch.replication_truth) == 40


def test_clean_replication_and_local_entities() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=10,
            local_entities_per_replica=3,
            rates=ScenarioRates(),
        )
    )

    assert len(batch.reference.records) == 10
    assert len(batch.replicas[0].records) == 13

    records = {
        record.record_id: record
        for dataset in (batch.reference, *batch.replicas)
        for record in dataset.records
    }

    truth = {item.record_id: item.entity_id for item in batch.truth}

    for link in batch.replication_truth:
        assert link.replica_record_id is not None
        assert link.raw_differences == ()

        reference = records[link.reference_record_id]
        replica = records[link.replica_record_id]

        assert reference.name == replica.name
        assert reference.tax_id == replica.tax_id
        assert reference.business_code == replica.business_code

        assert truth[reference.record_id] == truth[replica.record_id]

    assert len(set(truth.values())) == 13


def test_missing_replicas_are_represented_in_truth() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=10,
            local_entities_per_replica=0,
            rates=ScenarioRates(missing_replica=1.0),
        )
    )

    assert not batch.replicas[0].records
    assert len(batch.replication_truth) == 10
    assert all(link.replica_record_id is None for link in batch.replication_truth)


def test_name_and_tax_divergences() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=10,
            local_entities_per_replica=0,
            rates=ScenarioRates(
                name_variant=1.0,
                typo=1.0,
                conflicting_tax=1.0,
            ),
        )
    )

    assert all(link.raw_differences == ("name", "tax_id") for link in batch.replication_truth)


def test_missing_tax_identifier_scenario() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=10,
            local_entities_per_replica=0,
            rates=ScenarioRates(missing_tax=1.0),
        )
    )

    assert all(record.tax_id is None for record in batch.replicas[0].records)


def test_homonyms_and_duplicate_business_keys() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=2,
            local_entities_per_replica=0,
            rates=ScenarioRates(
                homonym=1.0,
                duplicate=1.0,
                duplicate_key=1.0,
            ),
        )
    )

    records = batch.reference.records

    assert len(records) == 4
    assert len({record.name for record in records}) == 1
    assert len({record.business_code for record in records}) == 2
    assert len({record.tax_id for record in records}) == 2

    reference_truth = {
        item.entity_id for item in batch.truth if item.record_id.dataset_id == batch.reference.id
    }

    assert len(reference_truth) == 2


def test_customer_dataset_and_code_format() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=2,
            local_entities_per_replica=0,
            kind=EntityKind.CUSTOMER,
            code_prefix="CUSTOMER-",
            code_width=4,
            rates=ScenarioRates(),
        )
    )

    assert batch.reference.kind is EntityKind.CUSTOMER
    assert batch.reference.records[0].business_code == "CUSTOMER-0001"

    assert all(record.kind is EntityKind.CUSTOMER for record in batch.replicas[0].records)


def test_empty_synthetic_batch() -> None:
    batch = generate(
        SyntheticConfig(
            entity_count=0,
            local_entities_per_replica=0,
        )
    )

    assert not batch.reference.records
    assert not batch.replicas[0].records
    assert not batch.truth
    assert not batch.replication_truth
