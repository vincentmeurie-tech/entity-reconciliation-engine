from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from entity_reconciliation.adapters import (
    ColumnMapping,
    DatasetImportError,
    read_csv,
    read_xlsx,
)
from entity_reconciliation.models import DatasetId, EntityKind, TaxIdentifier

DATASET_ID = DatasetId("reference")
KIND = EntityKind.VENDOR


def test_csv_configurable_schema_and_leading_zeroes(tmp_path: Path) -> None:
    path = tmp_path / "vendors.csv"

    path.write_text(
        "Code;Company;Tax\n00001;Alpha Trading;000123\n00002;Beta Trading;\n",
        encoding="utf-8-sig",
    )

    result = read_csv(
        path,
        DATASET_ID,
        KIND,
        ColumnMapping(
            business_code="Code",
            name="Company",
            tax_identifier="Tax",
            default_namespace="SYNTHETIC",
        ),
        delimiter=";",
    )

    first, second = result.dataset.records

    assert first.business_code == "00001"
    assert first.tax_id == TaxIdentifier("000123", "SYNTHETIC")
    assert second.tax_id is None
    assert result.rows_read == 2
    assert result.blank_rows == 0


def test_csv_blank_rows_and_generated_ids(tmp_path: Path) -> None:
    path = tmp_path / "vendors.csv"
    path.write_text(
        "No.,Name,VAT Registration No.\n001,Alpha,T01\n,,\n002,Beta,T02\n",
        encoding="utf-8",
    )

    result = read_csv(path, DATASET_ID, KIND)

    assert result.rows_read == 3
    assert result.blank_rows == 1
    assert len(result.dataset.records) == 2

    assert result.dataset.records[0].record_id.value == "row-00000002"
    assert result.dataset.records[1].record_id.value == "row-00000004"


def test_duplicate_technical_ids_rejected(tmp_path: Path) -> None:
    path = tmp_path / "vendors.csv"

    path.write_text(
        "No.,Name,VAT Registration No.,RowID\n001,Alpha,T01,id-1\n002,Beta,T02,id-1\n",
        encoding="utf-8",
    )

    with pytest.raises(DatasetImportError):
        read_csv(
            path,
            DATASET_ID,
            KIND,
            ColumnMapping(record_id="RowID"),
        )


@pytest.mark.parametrize("row", ["001,Alpha", "001,Alpha,T01,Extra"])
def test_csv_inconsistent_row_width(tmp_path: Path, row: str) -> None:
    path = tmp_path / "vendors.csv"

    path.write_text(
        "No.,Name,VAT Registration No.\n" + row + "\n",
        encoding="utf-8",
    )

    with pytest.raises(DatasetImportError):
        read_csv(path, DATASET_ID, KIND)


@pytest.mark.parametrize(
    "header",
    [
        "No.,Name,Name",
        "No.,Name,Other",
    ],
)
def test_invalid_csv_header(tmp_path: Path, header: str) -> None:
    path = tmp_path / "vendors.csv"
    path.write_text(header + "\n", encoding="utf-8")

    with pytest.raises(DatasetImportError):
        read_csv(path, DATASET_ID, KIND)


def workbook_with_rows(
    path: Path,
    rows: list[list[str | int | None]],
) -> None:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None

    sheet.title = "Vendors"

    for row in rows:
        sheet.append(row)

    workbook.save(path)
    workbook.close()


def test_xlsx_preserves_text_identifiers(tmp_path: Path) -> None:
    path = tmp_path / "vendors.xlsx"

    workbook_with_rows(
        path,
        [
            ["No.", "Name", "VAT Registration No."],
            ["00001", "Alpha Trading", "000123"],
            ["00002", "Synthetic Entity", None],
        ],
    )

    result = read_xlsx(
        path,
        DATASET_ID,
        KIND,
        sheet="Vendors",
    )

    assert result.dataset.records[0].business_code == "00001"
    assert result.dataset.records[0].tax_id == TaxIdentifier("000123")
    assert result.dataset.records[1].tax_id is None


@pytest.mark.parametrize("value", [123, "=1+2", "#REF!"])
def test_xlsx_unsafe_mapped_cells(
    tmp_path: Path,
    value: str | int,
) -> None:
    path = tmp_path / "vendors.xlsx"

    workbook_with_rows(
        path,
        [
            ["No.", "Name", "VAT Registration No."],
            [value, "Alpha Trading", "00123"],
        ],
    )

    with pytest.raises(DatasetImportError):
        read_xlsx(path, DATASET_ID, KIND)


def test_xlsx_requires_unambiguous_sheet(tmp_path: Path) -> None:
    path = tmp_path / "vendors.xlsx"
    workbook = Workbook()
    first = workbook.active
    assert first is not None

    first.title = "Reference"
    first.append(["No.", "Name", "VAT Registration No."])
    first.append(["0001", "Alpha", "001"])

    second = workbook.create_sheet("Local")
    second.append(["No.", "Name", "VAT Registration No."])
    second.append(["0002", "Beta", "002"])

    workbook.save(path)
    workbook.close()

    with pytest.raises(DatasetImportError):
        read_xlsx(path, DATASET_ID, KIND)

    result = read_xlsx(
        path,
        DATASET_ID,
        KIND,
        sheet="Local",
    )

    assert result.dataset.records[0].business_code == "0002"


def test_duplicate_column_mapping_rejected() -> None:
    with pytest.raises(ValueError):
        ColumnMapping(business_code="No.", name="No.")


def rewrite_sheet_xml(path: Path, old: bytes, new: bytes) -> None:
    rewritten = path.with_suffix(".rewritten.xlsx")
    with ZipFile(path) as original, ZipFile(rewritten, "w") as output:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "xl/worksheets/sheet1.xml":
                assert old in data
                data = data.replace(old, new, 1)
            output.writestr(entry, data)
    rewritten.replace(path)


@pytest.mark.parametrize("dimension", [b"A1:C2", b"A1:A1", b"A1:B4", b"A1:E10"])
def test_xlsx_incorrect_dimensions_do_not_lose_records(tmp_path: Path, dimension: bytes) -> None:
    path = tmp_path / "vendors.xlsx"
    workbook_with_rows(
        path,
        [
            ["No.", "Name", "VAT Registration No."],
            ["0001", "Alpha", "001"],
            [None, None, None],
            ["0002", "Beta", "002"],
        ],
    )
    expected = read_xlsx(path, DATASET_ID, KIND)
    rewrite_sheet_xml(path, b"A1:C4", dimension)
    assert read_xlsx(path, DATASET_ID, KIND) == expected
    assert expected.rows_read == 3
    assert expected.blank_rows == 1
    assert len(expected.dataset.records) == 2


def test_xlsx_understated_width_does_not_hide_unmapped_values(tmp_path: Path) -> None:
    path = tmp_path / "vendors.xlsx"
    workbook_with_rows(
        path,
        [
            ["No.", "Name", "VAT Registration No."],
            ["0001", "Alpha", "001", "Unexpected"],
        ],
    )
    rewrite_sheet_xml(path, b"A1:D2", b"A1:C2")
    with pytest.raises(DatasetImportError, match="beyond the header width"):
        read_xlsx(path, DATASET_ID, KIND)


def test_xlsx_malformed_sheet_xml_is_import_error(tmp_path: Path) -> None:
    path = tmp_path / "vendors.xlsx"
    workbook_with_rows(
        path,
        [
            ["No.", "Name", "VAT Registration No."],
            ["0001", "Alpha", "001"],
        ],
    )
    rewrite_sheet_xml(path, b"</sheetData>", b"</BROKEN>")
    with pytest.raises(DatasetImportError, match="Malformed XLSX XML"):
        read_xlsx(path, DATASET_ID, KIND)
