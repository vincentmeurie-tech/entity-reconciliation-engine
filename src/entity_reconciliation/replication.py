"""Explicit, non-destructive auditing of expected entity replication."""

from dataclasses import dataclass
from enum import StrEnum

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    TaxNormalizationPolicy,
    normalize_name,
    normalize_tax_identifier,
)


class ComparisonMode(StrEnum):
    """Attribute comparison semantics."""

    RAW = "raw"
    NORMALIZED = "normalized"


class ReplicationField(StrEnum):
    """Attributes supported by the current domain model."""

    NAME = "name"
    TAX_ID = "tax_id"


class ReplicationIssue(StrEnum):
    """Independent conditions that prevent a consistent replication."""

    MISSING_REFERENCE = "missing_reference"
    MISSING_REPLICA = "missing_replica"
    AMBIGUOUS_REFERENCE = "ambiguous_reference"
    AMBIGUOUS_REPLICA = "ambiguous_replica"
    FIELD_MISMATCH = "field_mismatch"


@dataclass(frozen=True, slots=True)
class KeyMapping:
    """An expected one-to-one correspondence between business keys."""

    reference_code: str
    replica_code: str

    def __post_init__(self) -> None:
        if not self.reference_code.strip() or not self.replica_code.strip():
            raise ValueError("Replication keys must not be blank.")


@dataclass(frozen=True, slots=True)
class ReplicationPolicy:
    """Expected key mappings and attribute comparison rules.

    None means that every distinct non-blank reference business
    key is expected at the destination with the same value.

    An empty mapping tuple means that no replication is expected.
    """

    mappings: tuple[KeyMapping, ...] | None = None
    local_prefixes: tuple[str, ...] = ()
    replica_prefixes: tuple[str, ...] = ()
    fields: tuple[ReplicationField, ...] = (
        ReplicationField.NAME,
        ReplicationField.TAX_ID,
    )
    mode: ComparisonMode = ComparisonMode.RAW
    name_policy: NameNormalizationPolicy = NameNormalizationPolicy()
    tax_policy: TaxNormalizationPolicy = TaxNormalizationPolicy()

    def __post_init__(self) -> None:
        if self.mappings is not None:
            if not isinstance(self.mappings, tuple):
                raise TypeError("Key mappings must be a tuple.")

            source = {mapping.reference_code for mapping in self.mappings}
            target = {mapping.replica_code for mapping in self.mappings}

            if len(source) != len(self.mappings):
                raise ValueError("Reference mappings must be unique.")

            if len(target) != len(self.mappings):
                raise ValueError("Replica mappings must be unique.")

        if not isinstance(self.fields, tuple):
            raise TypeError("Replication fields must be a tuple.")

        if not self.fields or len(set(self.fields)) != len(self.fields):
            raise ValueError("Replication fields must be non-empty and unique.")

        if any(not isinstance(item, ReplicationField) for item in self.fields):
            raise ValueError("Unsupported replication field.")

        if not isinstance(self.mode, ComparisonMode):
            raise ValueError("Unsupported comparison mode.")

        for prefixes in (self.local_prefixes, self.replica_prefixes):
            if not isinstance(prefixes, tuple):
                raise TypeError("Code prefixes must be a tuple.")

            if any(not prefix.strip() for prefix in prefixes):
                raise ValueError("Code prefixes must not be blank.")

        for local in self.local_prefixes:
            for replica in self.replica_prefixes:
                if local.startswith(replica) or replica.startswith(local):
                    raise ValueError("Local and replica prefixes overlap.")


type FieldValue = str | TaxIdentifier | None


@dataclass(frozen=True, slots=True)
class FieldDifference:
    """A raw attribute difference and its normalized interpretation."""

    field: ReplicationField
    reference_value: FieldValue
    replica_value: FieldValue
    normalized_equal: bool


@dataclass(frozen=True, slots=True)
class ReplicationCheck:
    """Evidence relating to one expected business key mapping."""

    mapping: KeyMapping
    reference_records: tuple[RecordId, ...]
    replica_records: tuple[RecordId, ...]
    issues: tuple[ReplicationIssue, ...]
    differences: tuple[FieldDifference, ...]

    @property
    def consistent(self) -> bool:
        return not self.issues


@dataclass(frozen=True, slots=True)
class ReplicationReport:
    """Complete, deterministic accounting of both datasets."""

    reference_id: DatasetId
    replica_id: DatasetId
    checks: tuple[ReplicationCheck, ...]
    invalid_reference_keys: tuple[RecordId, ...]
    invalid_replica_keys: tuple[RecordId, ...]
    unplanned_reference: tuple[RecordId, ...]
    local_records: tuple[RecordId, ...]
    unexpected_replica: tuple[RecordId, ...]
    unclassified_replica: tuple[RecordId, ...]

    @property
    def consistent_count(self) -> int:
        return sum(check.consistent for check in self.checks)

    @property
    def inconsistent_count(self) -> int:
        return len(self.checks) - self.consistent_count


_DEFAULT_POLICY = ReplicationPolicy()


def _record_ids(records: list[EntityRecord]) -> tuple[RecordId, ...]:
    return tuple(
        sorted(
            (record.record_id for record in records),
            key=lambda item: item.value,
        )
    )


def _index(
    dataset: Dataset,
) -> tuple[dict[str, list[EntityRecord]], tuple[RecordId, ...]]:
    indexed: dict[str, list[EntityRecord]] = {}
    invalid: list[EntityRecord] = []

    for record in dataset.records:
        code = record.business_code

        if code is None or not code.strip():
            invalid.append(record)
            continue

        indexed.setdefault(code, []).append(record)

    return indexed, _record_ids(invalid)


def _compare_fields(
    reference: EntityRecord,
    replica: EntityRecord,
    policy: ReplicationPolicy,
) -> tuple[FieldDifference, ...]:
    differences: list[FieldDifference] = []

    for field in policy.fields:
        if field is ReplicationField.NAME:
            if reference.name != replica.name:
                differences.append(
                    FieldDifference(
                        field,
                        reference.name,
                        replica.name,
                        normalize_name(reference.name, policy.name_policy)
                        == normalize_name(replica.name, policy.name_policy),
                    )
                )

        elif field is ReplicationField.TAX_ID:
            if reference.tax_id != replica.tax_id:
                differences.append(
                    FieldDifference(
                        field,
                        reference.tax_id,
                        replica.tax_id,
                        normalize_tax_identifier(reference.tax_id, policy.tax_policy)
                        == normalize_tax_identifier(replica.tax_id, policy.tax_policy),
                    )
                )

    return tuple(differences)


def _check_mapping(
    mapping: KeyMapping,
    reference: list[EntityRecord],
    replica: list[EntityRecord],
    policy: ReplicationPolicy,
) -> ReplicationCheck:
    issues: list[ReplicationIssue] = []

    if not reference:
        issues.append(ReplicationIssue.MISSING_REFERENCE)
    elif len(reference) > 1:
        issues.append(ReplicationIssue.AMBIGUOUS_REFERENCE)

    if not replica:
        issues.append(ReplicationIssue.MISSING_REPLICA)
    elif len(replica) > 1:
        issues.append(ReplicationIssue.AMBIGUOUS_REPLICA)

    differences: tuple[FieldDifference, ...] = ()

    if not issues:
        differences = _compare_fields(reference[0], replica[0], policy)

        relevant_difference = any(
            policy.mode is ComparisonMode.RAW or not item.normalized_equal for item in differences
        )

        if relevant_difference:
            issues.append(ReplicationIssue.FIELD_MISMATCH)

    return ReplicationCheck(
        mapping=mapping,
        reference_records=_record_ids(reference),
        replica_records=_record_ids(replica),
        issues=tuple(issues),
        differences=differences,
    )


def audit_replication(
    reference: Dataset,
    replica: Dataset,
    policy: ReplicationPolicy = _DEFAULT_POLICY,
) -> ReplicationReport:
    """Audit expected key mappings without resolving ambiguous records."""
    if reference.id == replica.id:
        raise ValueError("Replication requires distinct datasets.")

    if reference.kind is not replica.kind:
        raise ValueError("Replication requires compatible entity kinds.")

    source_index, invalid_source = _index(reference)
    target_index, invalid_target = _index(replica)

    mappings = policy.mappings

    if mappings is None:
        mappings = tuple(KeyMapping(code, code) for code in source_index)

    mappings = tuple(sorted(mappings, key=lambda item: (item.reference_code, item.replica_code)))

    expected_source = {item.reference_code for item in mappings}
    expected_target = {item.replica_code for item in mappings}

    checks = tuple(
        _check_mapping(
            mapping,
            source_index.get(mapping.reference_code, []),
            target_index.get(mapping.replica_code, []),
            policy,
        )
        for mapping in mappings
    )

    unplanned: list[EntityRecord] = []
    local: list[EntityRecord] = []
    unexpected: list[EntityRecord] = []
    unclassified: list[EntityRecord] = []

    for code, records in source_index.items():
        if code not in expected_source:
            unplanned.extend(records)

    for code, records in target_index.items():
        if code in expected_target:
            continue

        if code.startswith(policy.local_prefixes):
            local.extend(records)
        elif code.startswith(policy.replica_prefixes):
            unexpected.extend(records)
        else:
            unclassified.extend(records)

    return ReplicationReport(
        reference_id=reference.id,
        replica_id=replica.id,
        checks=checks,
        invalid_reference_keys=invalid_source,
        invalid_replica_keys=invalid_target,
        unplanned_reference=_record_ids(unplanned),
        local_records=_record_ids(local),
        unexpected_replica=_record_ids(unexpected),
        unclassified_replica=_record_ids(unclassified),
    )
