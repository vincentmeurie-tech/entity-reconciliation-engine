"""Typed operational configuration loaded from TOML files."""

import math
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import cast

from entity_reconciliation.adapters import (
    ColumnMapping,
    ImportResult,
    read_csv,
    read_xlsx,
)
from entity_reconciliation.matching import MatchingPolicy
from entity_reconciliation.models import DatasetId, EntityKind
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    TaxNormalizationPolicy,
    UnicodeForm,
)
from entity_reconciliation.replication import (
    ComparisonMode,
    KeyMapping,
    ReplicationField,
    ReplicationPolicy,
)


class ConfigurationError(ValueError):
    """Invalid or unsupported operational configuration."""


class Operation(StrEnum):
    DEDUPLICATE = "deduplicate"
    RESOLVE = "resolve"
    REPLICATION = "replication"


class MatchingStrategy(StrEnum):
    EXACT = "exact"
    EXHAUSTIVE = "exhaustive"
    OPTIMIZED = "optimized"


class InputFormat(StrEnum):
    CSV = "csv"
    XLSX = "xlsx"


@dataclass(frozen=True, slots=True)
class DatasetConfig:
    dataset_id: DatasetId
    kind: EntityKind
    path: Path
    format: InputFormat
    columns: ColumnMapping
    delimiter: str = ","
    encoding: str = "utf-8-sig"
    sheet: str | None = None

    def load(self) -> ImportResult:
        if self.format is InputFormat.CSV:
            return read_csv(
                self.path,
                self.dataset_id,
                self.kind,
                self.columns,
                delimiter=self.delimiter,
                encoding=self.encoding,
            )

        return read_xlsx(
            self.path,
            self.dataset_id,
            self.kind,
            self.columns,
            sheet=self.sheet,
        )


@dataclass(frozen=True, slots=True)
class JobConfig:
    operation: Operation
    source: DatasetConfig
    target: DatasetConfig | None
    strategy: MatchingStrategy
    matching: MatchingPolicy
    replication: ReplicationPolicy


type Table = dict[str, object]


def _as_table(value: object, label: str) -> Table:
    if not isinstance(value, dict):
        raise ConfigurationError(f"{label} must be a table.")

    return cast(Table, value)


def _table(
    parent: Table,
    key: str,
    *,
    required: bool = False,
) -> Table:
    if key not in parent:
        if required:
            raise ConfigurationError(f"Missing required table: {key}")

        return {}

    return _as_table(parent[key], key)


def _keys(table: Table, allowed: set[str], label: str) -> None:
    unknown = set(table) - allowed

    if unknown:
        raise ConfigurationError(f"Unknown keys in {label}: {', '.join(sorted(unknown))}")


def _string(
    table: Table,
    key: str,
    default: str | None = None,
) -> str:
    value = table.get(key, default)

    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{key} must be non-blank text.")

    return value


def _optional_string(
    table: Table,
    key: str,
    default: str | None = None,
) -> str | None:
    value = table.get(key, default)

    if value is None or value is False:
        return None

    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{key} must be text or false.")

    return value


def _boolean(table: Table, key: str, default: bool) -> bool:
    value = table.get(key, default)

    if not isinstance(value, bool):
        raise ConfigurationError(f"{key} must be a Boolean.")

    return value


def _number(table: Table, key: str, default: float) -> float:
    value = table.get(key, default)

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{key} must be numeric.")

    number = float(value)

    if not math.isfinite(number):
        raise ConfigurationError(f"{key} must be finite.")

    return number


def _strings(
    table: Table,
    key: str,
    default: tuple[str, ...] = (),
) -> tuple[str, ...]:
    if key not in table:
        return default

    value = table[key]

    if not isinstance(value, list):
        raise ConfigurationError(f"{key} must be an array.")

    result: list[str] = []

    for item in value:
        if not isinstance(item, str):
            raise ConfigurationError(f"{key} must contain text values.")

        result.append(item)

    return tuple(result)


def _unicode_form(table: Table) -> UnicodeForm:
    form = _string(table, "unicode_form", "NFKC")

    if form == "NFC":
        return "NFC"

    if form == "NFKC":
        return "NFKC"

    raise ConfigurationError("Unsupported Unicode normalization form.")


def _columns(table: Table) -> ColumnMapping:
    _keys(
        table,
        {
            "business_code",
            "name",
            "tax_identifier",
            "record_id",
            "namespace_column",
            "default_namespace",
        },
        "columns",
    )

    return ColumnMapping(
        business_code=_string(table, "business_code", "No."),
        name=_optional_string(table, "name", "Name"),
        tax_identifier=_optional_string(
            table,
            "tax_identifier",
            "VAT Registration No.",
        ),
        record_id=_optional_string(table, "record_id"),
        namespace_column=_optional_string(table, "namespace_column"),
        default_namespace=_optional_string(table, "default_namespace"),
    )


def _dataset(table: Table, directory: Path) -> DatasetConfig:
    _keys(
        table,
        {
            "id",
            "kind",
            "path",
            "format",
            "columns",
            "delimiter",
            "encoding",
            "sheet",
        },
        "dataset",
    )

    format_ = InputFormat(_string(table, "format"))
    delimiter = _string(table, "delimiter", ",")
    encoding = _string(table, "encoding", "utf-8-sig")
    sheet = _optional_string(table, "sheet")

    if format_ is InputFormat.CSV:
        if "sheet" in table:
            raise ConfigurationError("CSV input cannot specify a worksheet.")

        if len(delimiter) != 1:
            raise ConfigurationError("CSV delimiter must be one character.")

    elif "delimiter" in table or "encoding" in table:
        raise ConfigurationError("XLSX input cannot specify CSV options.")

    input_path = Path(_string(table, "path"))

    if not input_path.is_absolute():
        input_path = directory / input_path

    if input_path.suffix.lower() != f".{format_.value}":
        raise ConfigurationError("Input file extension differs from format.")

    return DatasetConfig(
        dataset_id=DatasetId(_string(table, "id")),
        kind=EntityKind(_string(table, "kind")),
        path=input_path.resolve(),
        format=format_,
        columns=_columns(_table(table, "columns")),
        delimiter=delimiter,
        encoding=encoding,
        sheet=sheet,
    )


def _normalization(
    table: Table,
) -> tuple[NameNormalizationPolicy, TaxNormalizationPolicy]:
    _keys(table, {"name", "tax"}, "normalization")

    name = _table(table, "name")
    tax = _table(table, "tax")

    _keys(
        name,
        {
            "unicode_form",
            "fold_case",
            "punctuation_to_space",
            "strip_diacritics",
            "legal_suffixes",
        },
        "normalization.name",
    )

    _keys(
        tax,
        {
            "unicode_form",
            "fold_case",
            "remove_whitespace",
            "ignored_separators",
        },
        "normalization.tax",
    )

    return (
        NameNormalizationPolicy(
            unicode_form=_unicode_form(name),
            fold_case=_boolean(name, "fold_case", True),
            punctuation_to_space=_boolean(name, "punctuation_to_space", True),
            strip_diacritics=_boolean(name, "strip_diacritics", False),
            legal_suffixes=_strings(name, "legal_suffixes"),
        ),
        TaxNormalizationPolicy(
            unicode_form=_unicode_form(tax),
            fold_case=_boolean(tax, "fold_case", True),
            remove_whitespace=_boolean(tax, "remove_whitespace", True),
            ignored_separators=frozenset(_strings(tax, "ignored_separators", ("-", "."))),
        ),
    )


def _matching(
    table: Table,
    name: NameNormalizationPolicy,
    tax: TaxNormalizationPolicy,
) -> tuple[MatchingStrategy, MatchingPolicy]:
    _keys(
        table,
        {
            "strategy",
            "threshold",
            "include_unscoped_tax_matches",
            "include_business_code_matches",
        },
        "matching",
    )

    return (
        MatchingStrategy(_string(table, "strategy", "exhaustive")),
        MatchingPolicy(
            threshold=_number(table, "threshold", 85.0),
            name_policy=name,
            tax_policy=tax,
            include_unscoped_tax_matches=_boolean(table, "include_unscoped_tax_matches", True),
            include_business_code_matches=_boolean(table, "include_business_code_matches", False),
        ),
    )


def _mappings(table: Table) -> tuple[KeyMapping, ...] | None:
    if "mappings" not in table:
        return None

    raw = table["mappings"]

    if not isinstance(raw, list):
        raise ConfigurationError("Replication mappings must be an array.")

    result: list[KeyMapping] = []

    for value in raw:
        mapping = _as_table(value, "mapping")

        _keys(
            mapping,
            {"reference_code", "replica_code"},
            "mapping",
        )

        result.append(
            KeyMapping(
                _string(mapping, "reference_code"),
                _string(mapping, "replica_code"),
            )
        )

    return tuple(result)


def _replication(
    table: Table,
    name: NameNormalizationPolicy,
    tax: TaxNormalizationPolicy,
) -> ReplicationPolicy:
    _keys(
        table,
        {
            "mappings",
            "mode",
            "fields",
            "local_prefixes",
            "replica_prefixes",
        },
        "replication",
    )

    return ReplicationPolicy(
        mappings=_mappings(table),
        local_prefixes=_strings(table, "local_prefixes"),
        replica_prefixes=_strings(table, "replica_prefixes"),
        fields=tuple(
            ReplicationField(value)
            for value in _strings(
                table,
                "fields",
                ("name", "tax_id"),
            )
        ),
        mode=ComparisonMode(_string(table, "mode", "raw")),
        name_policy=name,
        tax_policy=tax,
    )


def _parse(root: Table, directory: Path) -> JobConfig:
    _keys(
        root,
        {
            "operation",
            "source",
            "target",
            "normalization",
            "matching",
            "replication",
        },
        "root",
    )

    operation = Operation(_string(root, "operation"))

    source = _dataset(
        _table(root, "source", required=True),
        directory,
    )

    target: DatasetConfig | None = None

    if operation is Operation.DEDUPLICATE:
        if "target" in root:
            raise ConfigurationError("Deduplication accepts one dataset.")

    else:
        target = _dataset(
            _table(root, "target", required=True),
            directory,
        )

        if source.dataset_id == target.dataset_id:
            raise ConfigurationError("Dataset identifiers must be distinct.")

        if source.kind is not target.kind:
            raise ConfigurationError("Dataset entity kinds must match.")

    if operation is Operation.REPLICATION:
        if "matching" in root:
            raise ConfigurationError("Replication does not use matching policies.")

    elif "replication" in root:
        raise ConfigurationError("Matching does not use replication policies.")

    name, tax = _normalization(_table(root, "normalization"))

    strategy, matching = _matching(
        _table(root, "matching"),
        name,
        tax,
    )

    replication = _replication(
        _table(root, "replication"),
        name,
        tax,
    )

    return JobConfig(
        operation=operation,
        source=source,
        target=target,
        strategy=strategy,
        matching=matching,
        replication=replication,
    )


def load_config(path: Path) -> JobConfig:
    """Load a validated operational job without reading its datasets."""
    try:
        with path.open("rb") as stream:
            root: Table = tomllib.load(stream)

        return _parse(root, path.resolve().parent)

    except ConfigurationError:
        raise

    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        raise ConfigurationError(f"Unable to load operational configuration: {exc}") from exc
