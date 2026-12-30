"""Deterministic synthetic datasets with independent evaluation truth."""

from dataclasses import dataclass, field
from random import Random

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)


@dataclass(frozen=True, slots=True)
class ScenarioRates:
    """Probabilities used to introduce controlled data anomalies."""

    duplicate: float = 0.0
    duplicate_key: float = 0.0
    name_variant: float = 0.0
    typo: float = 0.0
    missing_tax: float = 0.0
    conflicting_tax: float = 0.0
    missing_replica: float = 0.0
    homonym: float = 0.0

    def __post_init__(self) -> None:
        rates = (
            self.duplicate,
            self.duplicate_key,
            self.name_variant,
            self.typo,
            self.missing_tax,
            self.conflicting_tax,
            self.missing_replica,
            self.homonym,
        )

        if any(not 0.0 <= rate <= 1.0 for rate in rates):
            raise ValueError("Scenario rates must be between zero and one.")

        if self.missing_tax + self.conflicting_tax > 1.0:
            raise ValueError("Tax anomaly probabilities cannot exceed one.")


_DEFAULT_RATES = ScenarioRates(
    duplicate=0.15,
    duplicate_key=0.25,
    name_variant=0.20,
    typo=0.10,
    missing_tax=0.10,
    conflicting_tax=0.05,
    missing_replica=0.05,
    homonym=0.05,
)


@dataclass(frozen=True, slots=True)
class SyntheticConfig:
    """Dataset sizes, identifier conventions and anomaly probabilities."""

    seed: int = 42
    entity_count: int = 100
    reference_id: DatasetId = DatasetId("reference")
    replica_ids: tuple[DatasetId, ...] = (DatasetId("replica"),)
    kind: EntityKind = EntityKind.VENDOR
    local_entities_per_replica: int = 5
    code_prefix: str = "SYN-"
    code_width: int = 6
    rates: ScenarioRates = _DEFAULT_RATES

    def __post_init__(self) -> None:
        if self.entity_count < 0 or self.local_entities_per_replica < 0:
            raise ValueError("Entity counts must not be negative.")

        if not isinstance(self.replica_ids, tuple):
            raise TypeError("Replica identifiers must be a tuple.")

        dataset_ids = (self.reference_id, *self.replica_ids)

        if len(set(dataset_ids)) != len(dataset_ids):
            raise ValueError("Dataset identifiers must be unique.")

        if not self.code_prefix or self.code_prefix != self.code_prefix.strip():
            raise ValueError("Code prefix must be non-empty and unpadded.")

        if not 1 <= self.code_width <= 16:
            raise ValueError("Code width must be between 1 and 16.")

        total = self.entity_count + (len(self.replica_ids) * self.local_entities_per_replica)

        if total > 26**8:
            raise ValueError("Synthetic name population exhausted.")


@dataclass(frozen=True, slots=True)
class RecordTruth:
    """Identity and generation history of an observed record."""

    record_id: RecordId
    entity_id: str
    scenarios: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReplicationTruth:
    """Expected primary replication and raw attribute differences."""

    reference_record_id: RecordId
    replica_dataset_id: DatasetId
    replica_record_id: RecordId | None
    raw_differences: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SyntheticBatch:
    """Observed datasets and separately retained evaluation truth."""

    reference: Dataset
    replicas: tuple[Dataset, ...]
    truth: tuple[RecordTruth, ...]
    replication_truth: tuple[ReplicationTruth, ...]
    replication_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _LatentEntity:
    entity_id: str
    name: str
    tax_id: TaxIdentifier
    homonym: bool


@dataclass(slots=True)
class _DatasetBuilder:
    dataset_id: DatasetId
    kind: EntityKind
    records: list[EntityRecord] = field(default_factory=list)
    truth: list[RecordTruth] = field(default_factory=list)

    def add(
        self,
        entity: _LatentEntity,
        code: str,
        name: str,
        tax_id: TaxIdentifier | None,
        scenarios: tuple[str, ...],
    ) -> EntityRecord:
        record_id = RecordId(
            self.dataset_id,
            f"r{len(self.records) + 1:08d}",
        )

        record = EntityRecord(
            record_id=record_id,
            kind=self.kind,
            business_code=code,
            name=name,
            tax_id=tax_id,
        )

        flags = scenarios + (("homonym",) if entity.homonym else ())

        self.records.append(record)
        self.truth.append(RecordTruth(record_id, entity.entity_id, flags))

        return record

    def build(self) -> Dataset:
        return Dataset(self.dataset_id, self.kind, tuple(self.records))


def _fictional_name(number: int) -> str:
    letters: list[str] = []

    for _ in range(8):
        number, remainder = divmod(number, 26)
        letters.append(chr(ord("a") + remainder))

    token = "".join(reversed(letters))

    return f"{token[:4].title()}via {token[4:].title()}nex"


def _make_entities(
    total: int,
    rng: Random,
    rates: ScenarioRates,
) -> list[_LatentEntity]:
    entities: list[_LatentEntity] = []

    for index, number in enumerate(
        rng.sample(range(26**8), total),
        start=1,
    ):
        homonym = bool(entities) and rng.random() < rates.homonym

        name = entities[-1].name if homonym else _fictional_name(number)

        entities.append(
            _LatentEntity(
                entity_id=f"entity-{index:08d}",
                name=name,
                tax_id=TaxIdentifier(
                    value=f"SYN-TAX-{index:08d}",
                    namespace="SYNTHETIC",
                ),
                homonym=homonym,
            )
        )

    return entities


def _observe(
    entity: _LatentEntity,
    rng: Random,
    rates: ScenarioRates,
) -> tuple[str, TaxIdentifier | None, tuple[str, ...]]:
    name = entity.name
    tax_id: TaxIdentifier | None = entity.tax_id
    flags: list[str] = []

    if rng.random() < rates.name_variant:
        name += " Ltd."
        flags.append("name_variant")

    if rng.random() < rates.typo:
        replacement = "Y" if name.startswith("X") else "X"
        name = replacement + name[1:]
        flags.append("typo")

    tax_roll = rng.random()

    if tax_roll < rates.missing_tax:
        tax_id = None
        flags.append("missing_tax")

    elif tax_roll < rates.missing_tax + rates.conflicting_tax:
        tax_id = TaxIdentifier(
            f"SYN-ERROR-{rng.getrandbits(64):016x}",
            "SYNTHETIC",
        )
        flags.append("conflicting_tax")

    return name, tax_id, tuple(flags)


def generate(
    config: SyntheticConfig,
) -> SyntheticBatch:
    """Generate observed datasets and reproducible evaluation truth."""
    rng = Random(config.seed)
    rates = config.rates

    total = config.entity_count + (len(config.replica_ids) * config.local_entities_per_replica)

    entities = _make_entities(total, rng, rates)
    code_counter = 0

    def next_code() -> str:
        nonlocal code_counter
        code_counter += 1
        return f"{config.code_prefix}{code_counter:0{config.code_width}d}"

    def add_duplicate(
        builder: _DatasetBuilder,
        entity: _LatentEntity,
        primary: EntityRecord,
    ) -> None:
        if rng.random() >= rates.duplicate:
            return

        same_key = rng.random() < rates.duplicate_key
        code = primary.business_code if same_key else next_code()

        if code is None:
            raise RuntimeError("Synthetic primary code is missing.")

        name, tax_id, flags = _observe(entity, rng, rates)

        duplicate_flags = ("duplicate",) + (("duplicate_business_key",) if same_key else ())

        builder.add(
            entity,
            code,
            name,
            tax_id,
            duplicate_flags + flags,
        )

    reference = _DatasetBuilder(config.reference_id, config.kind)
    canonical_records: list[tuple[_LatentEntity, EntityRecord]] = []
    replication_keys: list[str] = []

    for entity in entities[: config.entity_count]:
        code = next_code()
        replication_keys.append(code)

        record = reference.add(
            entity,
            code,
            entity.name,
            entity.tax_id,
            ("reference",),
        )

        canonical_records.append((entity, record))
        add_duplicate(reference, entity, record)

    replicas: list[Dataset] = []
    truth = list(reference.truth)
    replication_truth: list[ReplicationTruth] = []

    local_offset = config.entity_count

    for replica_id in config.replica_ids:
        builder = _DatasetBuilder(replica_id, config.kind)

        for entity, source in canonical_records:
            if rng.random() < rates.missing_replica:
                replication_truth.append(
                    ReplicationTruth(
                        source.record_id,
                        replica_id,
                        None,
                        (),
                    )
                )
                continue

            if source.business_code is None:
                raise RuntimeError("Synthetic reference code is missing.")

            name, tax_id, flags = _observe(entity, rng, rates)

            replicated = builder.add(
                entity,
                source.business_code,
                name,
                tax_id,
                ("replica",) + flags,
            )

            differences: list[str] = []

            if name != source.name:
                differences.append("name")

            if tax_id != source.tax_id:
                differences.append("tax_id")

            replication_truth.append(
                ReplicationTruth(
                    source.record_id,
                    replica_id,
                    replicated.record_id,
                    tuple(differences),
                )
            )

            add_duplicate(builder, entity, replicated)

        local_end = local_offset + config.local_entities_per_replica

        for entity in entities[local_offset:local_end]:
            name, tax_id, flags = _observe(entity, rng, rates)

            local_record = builder.add(
                entity,
                next_code(),
                name,
                tax_id,
                ("local",) + flags,
            )

            add_duplicate(builder, entity, local_record)

        local_offset = local_end

        replicas.append(builder.build())
        truth.extend(builder.truth)

    return SyntheticBatch(
        reference=reference.build(),
        replicas=tuple(replicas),
        truth=tuple(truth),
        replication_truth=tuple(replication_truth),
        replication_keys=tuple(replication_keys),
    )
