import csv
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from entity_reconciliation.adapters import ImportResult
from entity_reconciliation.clustering import review_clusters
from entity_reconciliation.configuration import MatchingStrategy, Operation
from entity_reconciliation.execution import MatchingExecution, ReplicationExecution
from entity_reconciliation.matching import MatchingPolicy, exhaustive_matches
from entity_reconciliation.models import (
    Dataset,
    DatasetId,
    EntityKind,
    EntityRecord,
    RecordId,
    TaxIdentifier,
)
from entity_reconciliation.replication import ReplicationPolicy, audit_replication
from entity_reconciliation.reporting import build_report
from entity_reconciliation.tabular import export_report


def matching_report(tmp_path: Path) -> Path:
    dataset_id = DatasetId("reference")

    data = Dataset(
        dataset_id,
        EntityKind.VENDOR,
        (
            EntityRecord(
                RecordId(dataset_id, "001"),
                EntityKind.VENDOR,
                "00001",
                "=1+2",
                TaxIdentifier("T01", "TEST"),
            ),
            EntityRecord(
                RecordId(dataset_id, "002"),
                EntityKind.VENDOR,
                "00002",
                "Example Company",
                TaxIdentifier("T01", "TEST"),
            ),
        ),
    )

    policy = MatchingPolicy()
    matches = exhaustive_matches(data, policy=policy)

    result = MatchingExecution(
        operation=Operation.DEDUPLICATE,
        source=ImportResult(data, 2, 0),
        target=None,
        strategy=MatchingStrategy.EXHAUSTIVE,
        policy=policy,
        matches=matches,
        review=review_clusters(data, None, matches, policy),
        possible_pairs=1,
        evaluated_pairs=1,
        optimization_stats=None,
    )

    path = tmp_path / "report.json"
    path.write_text(
        json.dumps(build_report(result)),
        encoding="utf-8",
    )
    return path


def test_csv_review_and_formula_protection(tmp_path: Path) -> None:
    source = matching_report(tmp_path)
    original = source.read_bytes()
    target = tmp_path / "review.csv"

    export_report(source, target)

    with target.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))

    assert len(rows) == 1
    assert rows[0]["first_business_code"] == "00001"
    assert rows[0]["first_name"] == "'=1+2"
    assert rows[0]["second_record_id"] == "002"
    assert source.read_bytes() == original


def test_xlsx_preserves_literal_text(tmp_path: Path) -> None:
    source = matching_report(tmp_path)
    target = tmp_path / "review.xlsx"

    export_report(source, target)

    workbook = load_workbook(target, data_only=False)

    try:
        assert {"Summary", "Records", "Matches", "Clusters"} <= set(workbook.sheetnames)

        sheet = workbook["Records"]
        headers = [cell.value for cell in sheet[1]]
        name = headers.index("name") + 1
        code = headers.index("business_code") + 1

        assert sheet.cell(2, name).value == "=1+2"
        assert sheet.cell(2, name).data_type == "s"
        assert sheet.cell(2, code).value == "00001"
        assert sheet.cell(2, code).data_type == "s"

        assert workbook["Matches"].max_row == 2

        assert all(
            cell.data_type != "f" for table in workbook for row in table.iter_rows() for cell in row
        )
    finally:
        workbook.close()


def test_replication_review(tmp_path: Path) -> None:
    source_id = DatasetId("source")
    target_id = DatasetId("target")

    source = Dataset(
        source_id,
        EntityKind.VENDOR,
        (
            EntityRecord(
                RecordId(source_id, "s1"),
                EntityKind.VENDOR,
                "001",
                "Original",
            ),
        ),
    )

    target = Dataset(
        target_id,
        EntityKind.VENDOR,
        (
            EntityRecord(
                RecordId(target_id, "t1"),
                EntityKind.VENDOR,
                "001",
                "Modified",
            ),
        ),
    )

    policy = ReplicationPolicy()

    result = ReplicationExecution(
        source=ImportResult(source, 1, 0),
        target=ImportResult(target, 1, 0),
        policy=policy,
        report=audit_replication(source, target, policy),
    )

    report_path = tmp_path / "replication.json"
    report_path.write_text(
        json.dumps(build_report(result)),
        encoding="utf-8",
    )

    output = tmp_path / "replication.xlsx"
    export_report(report_path, output)

    workbook = load_workbook(output)

    try:
        assert workbook["Replication"].max_row == 2
        assert workbook["Differences"].max_row == 2
        assert workbook["Records"].max_row == 3
    finally:
        workbook.close()


def test_existing_output_is_not_overwritten(tmp_path: Path) -> None:
    source = matching_report(tmp_path)
    output = tmp_path / "review.xlsx"
    output.write_bytes(b"existing")

    with pytest.raises(FileExistsError):
        export_report(source, output)

    assert output.read_bytes() == b"existing"


def test_invalid_report_version(tmp_path: Path) -> None:
    source = tmp_path / "invalid.json"
    source.write_text('{"schema_version": 999}', encoding="utf-8")
    output = tmp_path / "review.csv"

    with pytest.raises(ValueError):
        export_report(source, output)

    assert not output.exists()


def test_rejects_duplicate_json_keys(tmp_path: Path) -> None:
    source = matching_report(tmp_path)
    original = source.read_text(encoding="utf-8")

    modified = original.replace(
        '"schema_version": 1',
        '"schema_version": 999, "schema_version": 1',
        1,
    )

    assert modified != original

    source.write_text(modified, encoding="utf-8")
    output = tmp_path / "review.csv"

    with pytest.raises(ValueError):
        export_report(source, output)

    assert not output.exists()


@pytest.mark.parametrize(
    "constant",
    ["NaN", "Infinity", "-Infinity", "1e309"],
)
def test_rejects_nonfinite_json_numbers(
    tmp_path: Path,
    constant: str,
) -> None:
    source = matching_report(tmp_path)

    document = json.loads(source.read_text(encoding="utf-8"))

    document["matches"][0]["evidence"]["name_similarity"] = float("nan")

    content = json.dumps(document).replace("NaN", constant)

    source.write_text(content, encoding="utf-8")

    output = tmp_path / "review.csv"

    with pytest.raises(ValueError):
        export_report(source, output)

    assert not output.exists()


def test_rejects_invalid_excel_text_before_creation(
    tmp_path: Path,
) -> None:
    source = matching_report(tmp_path)

    document = json.loads(source.read_text(encoding="utf-8"))

    document["source"]["records"][0]["name"] = "Invalid\ufffftext"

    source.write_text(
        json.dumps(document),
        encoding="utf-8",
    )

    output = tmp_path / "review.xlsx"

    with pytest.raises(ValueError):
        export_report(source, output)

    assert not output.exists()
