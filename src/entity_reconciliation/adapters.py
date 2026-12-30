"""Read-only adapters for tabular entity reference datasets."""

import csv
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)


class DatasetImportError(ValueError):
    """The input cannot be converted without losing data integrity."""


@dataclass(frozen=True, slots=True)
class ColumnMapping:
    """Explicit mapping from source column labels to domain attributes."""

    business_code: str = "No."
    name: str | None = "Name"
    tax_identifier: str | None = "VAT Registration No."
    record_id: str | None = None
    namespace_column: str | None = None
    default_namespace: str | None = None

    def __post_init__(self) -> None:
        columns = self.columns()

        if any(not column.strip() for column in columns):
            raise ValueError("Mapped column labels must not be blank.")

        if len(set(columns)) != len(columns):
            raise ValueError("Mapped column labels must be distinct.")

        if self.default_namespace is not None:
            value = self.default_namespace

            if not value or value != value.strip():
                raise ValueError("Default tax namespace must be unpadded.")

        if self.tax_identifier is None:
            if self.namespace_column is not None or self.default_namespace is not None:
                raise ValueError("Tax namespace requires a tax identifier column.")

    def columns(self) -> tuple[str, ...]:
        return tuple(
            column
            for column in (
                self.business_code,
                self.name,
                self.tax_identifier,
                self.record_id,
                self.namespace_column,
            )
            if column is not None
        )


@dataclass(frozen=True, slots=True)
class ImportResult:
    """Imported dataset and accounting of source rows."""

    dataset: Dataset
    rows_read: int
    blank_rows: int


_DEFAULT_MAPPING = ColumnMapping()


def _empty(value: object) -> bool:
    return value is None or value == ""


def _header_index(
    raw: Sequence[object],
    mapping: ColumnMapping,
) -> dict[str, int]:
    index: dict[str, int] = {}

    for position, value in enumerate(raw):
        if not isinstance(value, str) or not value.strip():
            raise DatasetImportError("Headers must be non-blank text.")

        if value in index:
            raise DatasetImportError("Duplicate column labels.")

        index[value] = position

    for column in mapping.columns():
        if column not in index:
            raise DatasetImportError(f"Required mapped column missing: {column}")

    return index


def _text(
    row: Sequence[object],
    index: dict[str, int],
    column: str | None,
) -> str | None:
    if column is None:
        return None

    value = row[index[column]]

    if value is None or value == "":
        return None

    if not isinstance(value, str):
        raise DatasetImportError(
            f"Mapped column requires text: {column}. "
            "Numeric, formula and error cells are not accepted."
        )

    return value


def _read_rows(
    rows: Iterator[Sequence[object]],
    dataset_id: DatasetId,
    kind: EntityKind,
    mapping: ColumnMapping,
    *,
    spreadsheet: bool = False,
) -> ImportResult:
    first = next(rows, None)

    if first is None:
        raise DatasetImportError("Input does not contain a header.")

    header = list(first)

    if spreadsheet:
        while header and _empty(header[-1]):
            header.pop()

    if not header:
        raise DatasetImportError("Input does not contain a usable header.")

    index = _header_index(header, mapping)
    width = len(header)

    records: list[EntityRecord] = []
    identifiers: set[RecordId] = set()

    rows_read = 0
    blank_rows = 0

    for row_number, raw in enumerate(rows, start=2):
        rows_read += 1
        values = list(raw)

        if not values:
            blank_rows += 1
            continue

        if spreadsheet:
            if len(values) > width:
                if any(not _empty(value) for value in values[width:]):
                    raise DatasetImportError(f"Row {row_number}: values beyond the header width.")

                values = values[:width]

            if len(values) < width:
                values.extend([None] * (width - len(values)))

        if len(values) != width:
            raise DatasetImportError(f"Row {row_number}: inconsistent number of columns.")

        if all(_empty(value) for value in values):
            blank_rows += 1
            continue

        try:
            code = _text(values, index, mapping.business_code)
            name = _text(values, index, mapping.name)
            tax_value = _text(values, index, mapping.tax_identifier)

            namespace = _text(values, index, mapping.namespace_column)

            if namespace is None:
                namespace = mapping.default_namespace

            tax = (
                TaxIdentifier(tax_value, namespace)
                if tax_value is not None and tax_value.strip()
                else None
            )

            if mapping.record_id is None:
                technical_id = f"row-{row_number:08d}"
            else:
                explicit_id = _text(values, index, mapping.record_id)

                if explicit_id is None:
                    raise DatasetImportError("Explicit technical record identifier is missing.")

                technical_id = explicit_id

            record_id = RecordId(dataset_id, technical_id)

            if record_id in identifiers:
                raise DatasetImportError("Duplicate technical identifier.")

            identifiers.add(record_id)

            records.append(
                EntityRecord(
                    record_id=record_id,
                    kind=kind,
                    business_code=code,
                    name=name,
                    tax_id=tax,
                )
            )

        except ValueError as exc:
            raise DatasetImportError(f"Row {row_number}: {exc}") from exc

    return ImportResult(
        dataset=Dataset(dataset_id, kind, tuple(records)),
        rows_read=rows_read,
        blank_rows=blank_rows,
    )


def read_csv(
    path: Path,
    dataset_id: DatasetId,
    kind: EntityKind,
    mapping: ColumnMapping = _DEFAULT_MAPPING,
    *,
    delimiter: str = ",",
    encoding: str = "utf-8-sig",
) -> ImportResult:
    """Import CSV text without automatic numeric conversions."""
    if len(delimiter) != 1:
        raise DatasetImportError("CSV delimiter must be one character.")

    try:
        with path.open("r", encoding=encoding, newline="") as stream:
            reader = csv.reader(
                stream,
                delimiter=delimiter,
                strict=True,
            )

            return _read_rows(
                reader,
                dataset_id,
                kind,
                mapping,
            )

    except (OSError, UnicodeError, csv.Error, LookupError) as exc:
        raise DatasetImportError("Unable to read CSV input.") from exc


def read_xlsx(
    path: Path,
    dataset_id: DatasetId,
    kind: EntityKind,
    mapping: ColumnMapping = _DEFAULT_MAPPING,
    *,
    sheet: str | None = None,
) -> ImportResult:
    """Import a worksheet without evaluating formulas or altering the file."""
    try:
        workbook = load_workbook(
            path,
            read_only=True,
            data_only=False,
            keep_links=False,
        )

    except ParseError as exc:
        raise DatasetImportError("Malformed XLSX XML.") from exc

    except (OSError, BadZipFile, InvalidFileException) as exc:
        raise DatasetImportError("Unable to open XLSX input.") from exc

    try:
        worksheets = workbook.worksheets

        if sheet is None:
            if len(worksheets) != 1:
                raise DatasetImportError("A worksheet name is required for a multi-sheet workbook.")

            worksheet = worksheets[0]

        else:
            selected = [candidate for candidate in worksheets if candidate.title == sheet]

            if len(selected) != 1:
                raise DatasetImportError("Requested worksheet was not found.")

            worksheet = selected[0]

        # Read-only worksheets may trust stale declared dimensions. Scan the
        # actual rows and columns instead of silently omitting populated cells.
        assert isinstance(worksheet, ReadOnlyWorksheet)
        worksheet.reset_dimensions()

        def rows() -> Iterator[Sequence[object]]:
            for cells in worksheet.iter_rows(values_only=False):
                values: list[object] = []

                for cell in cells:
                    if cell.data_type in ("f", "e"):
                        values.append(object())
                    else:
                        values.append(cell.value)

                yield values

        return _read_rows(
            rows(),
            dataset_id,
            kind,
            mapping,
            spreadsheet=True,
        )

    except ParseError as exc:
        raise DatasetImportError("Malformed XLSX XML.") from exc

    finally:
        workbook.close()
