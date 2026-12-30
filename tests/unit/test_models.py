from dataclasses import FrozenInstanceError

import pytest

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)

DATASET_ID = DatasetId("reference")


def make_record(
    record_id: str = "r001",
    dataset_id: DatasetId = DATASET_ID,
    kind: EntityKind = EntityKind.VENDOR,
    business_code: str | None = "V001",
) -> EntityRecord:
    return EntityRecord(
        record_id=RecordId(dataset_id, record_id),
        kind=kind,
        business_code=business_code,
    )


@pytest.mark.parametrize("value", ["", " ", " padded", "padded "])
def test_dataset_id_rejects_invalid_value(value: str) -> None:
    with pytest.raises(ValueError):
        DatasetId(value)


@pytest.mark.parametrize("value", ["", " ", " padded", "padded "])
def test_record_id_rejects_invalid_value(value: str) -> None:
    with pytest.raises(ValueError):
        RecordId(DATASET_ID, value)


@pytest.mark.parametrize("value", ["", " \t"])
def test_tax_identifier_rejects_blank_value(value: str) -> None:
    with pytest.raises(ValueError):
        TaxIdentifier(value)


@pytest.mark.parametrize("namespace", ["", " ", " EXAMPLE "])
def test_tax_identifier_rejects_invalid_namespace(namespace: str) -> None:
    with pytest.raises(ValueError):
        TaxIdentifier("TAX001", namespace)


def test_dataset_rejects_duplicate_record_ids() -> None:
    first = make_record(business_code="V001")
    second = make_record(business_code="V002")

    with pytest.raises(ValueError):
        Dataset(
            DATASET_ID,
            EntityKind.VENDOR,
            (first, second),
        )


def test_dataset_rejects_foreign_record() -> None:
    record = make_record(dataset_id=DatasetId("other"))

    with pytest.raises(ValueError):
        Dataset(DATASET_ID, EntityKind.VENDOR, (record,))


def test_dataset_rejects_incompatible_kind() -> None:
    record = make_record(kind=EntityKind.CUSTOMER)

    with pytest.raises(ValueError):
        Dataset(DATASET_ID, EntityKind.VENDOR, (record,))


def test_dataset_rejects_mutable_records() -> None:
    with pytest.raises(TypeError):
        Dataset(
            DATASET_ID,
            EntityKind.VENDOR,
            [make_record()],  # type: ignore[arg-type]
        )


def test_empty_dataset_is_valid() -> None:
    dataset = Dataset(DATASET_ID, EntityKind.VENDOR)
    assert dataset.records == ()


def test_dataset_accepts_duplicate_business_codes() -> None:
    first = make_record("r001", business_code="V001")
    second = make_record("r002", business_code="V001")

    dataset = Dataset(
        DATASET_ID,
        EntityKind.VENDOR,
        (first, second),
    )

    assert len(dataset.records) == 2


def test_record_id_is_scoped_to_dataset() -> None:
    first = RecordId(DatasetId("alpha"), "r001")
    second = RecordId(DatasetId("beta"), "r001")

    assert first != second
    assert len({first, second}) == 2


def test_record_preserves_observed_values() -> None:
    record = EntityRecord(
        record_id=RecordId(DATASET_ID, "r001"),
        kind=EntityKind.CUSTOMER,
        business_code="000123",
        name="  Example Trading Ltd.  ",
        tax_id=TaxIdentifier(" TAX-001 ", "EXAMPLE"),
    )

    assert record.business_code == "000123"
    assert record.name == "  Example Trading Ltd.  "
    assert record.tax_id is not None
    assert record.tax_id.value == " TAX-001 "


def test_missing_attributes_are_representable() -> None:
    record = EntityRecord(
        record_id=RecordId(DATASET_ID, "r001"),
        kind=EntityKind.VENDOR,
    )

    assert record.business_code is None
    assert record.name is None
    assert record.tax_id is None


def test_record_is_immutable() -> None:
    record = make_record()

    with pytest.raises(FrozenInstanceError):
        record.name = "Modified"  # type: ignore[misc]
