"""Domain contracts for reference datasets and entity records."""

from dataclasses import dataclass
from enum import StrEnum


def _require_identifier(value: str, field: str) -> None:
    """Reject blank or whitespace-padded technical identifiers."""
    if not value or value != value.strip():
        raise ValueError(f"{field} must be non-empty and unpadded.")


@dataclass(frozen=True, slots=True)
class DatasetId:
    """Stable identifier of a reference dataset."""

    value: str

    def __post_init__(self) -> None:
        _require_identifier(self.value, "DatasetId")


@dataclass(frozen=True, slots=True)
class RecordId:
    """Technical record identifier scoped to a dataset."""

    dataset_id: DatasetId
    value: str

    def __post_init__(self) -> None:
        _require_identifier(self.value, "RecordId")


class EntityKind(StrEnum):
    """Supported categories of business entities."""

    VENDOR = "vendor"
    CUSTOMER = "customer"


@dataclass(frozen=True, slots=True)
class TaxIdentifier:
    """Observed tax identifier, without external validity certification."""

    value: str
    namespace: str | None = None

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("Tax identifier must not be blank.")

        if self.namespace is not None:
            _require_identifier(self.namespace, "Tax namespace")


@dataclass(frozen=True, slots=True)
class EntityRecord:
    """An observed representation of a business entity."""

    record_id: RecordId
    kind: EntityKind
    business_code: str | None = None
    name: str | None = None
    tax_id: TaxIdentifier | None = None


@dataclass(frozen=True, slots=True)
class Dataset:
    """Immutable collection of records within one reference dataset."""

    id: DatasetId
    kind: EntityKind
    records: tuple[EntityRecord, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.records, tuple):
            raise TypeError("Dataset records must be a tuple.")

        seen: set[RecordId] = set()

        for record in self.records:
            if record.record_id.dataset_id != self.id:
                raise ValueError("Record belongs to another dataset.")

            if record.kind is not self.kind:
                raise ValueError("Record kind differs from dataset kind.")

            if record.record_id in seen:
                raise ValueError("Duplicate technical record identifier.")

            seen.add(record.record_id)
