import json
from hashlib import sha256
from pathlib import Path

import pytest
from openpyxl import load_workbook

from entity_reconciliation.demo import run_demo


def test_complete_operational_demo(tmp_path: Path) -> None:
    directory = tmp_path / "demo"
    manifest_path = run_demo(directory)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["synthetic_only"] is True
    assert manifest["jobs"] == 7
    assert manifest["reports"] == 21
    assert manifest["validation"] == "passed"

    reports = directory / "reports"

    assert len(list(reports.glob("*.json"))) == 7
    assert len(list(reports.glob("*.xlsx"))) == 7
    assert len(list(reports.glob("*.csv"))) == 7

    assert len(list((directory / "jobs").glob("*.toml"))) == 7

    for filename, expected in (
        ("replication-a.json", (5, 1, 4)),
        ("replication-b.json", (5, 2, 3)),
    ):
        report = json.loads((reports / filename).read_text(encoding="utf-8"))

        summary = report["summary"]

        assert (
            summary["expected_mappings"],
            summary["consistent"],
            summary["inconsistent"],
        ) == expected

        assert summary["local_records"] == 1


def test_demo_preserves_inputs_and_text_identifiers(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "demo"
    manifest_path = run_demo(directory)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for name, expected in manifest["input_sha256"].items():
        assert sha256((directory / "inputs" / name).read_bytes()).hexdigest() == expected

    workbook = load_workbook(
        directory / "inputs" / "reference.xlsx",
        data_only=False,
    )

    try:
        assert workbook["Vendors"]["B2"].value == "0001"
        assert workbook["Vendors"]["B2"].data_type == "s"
    finally:
        workbook.close()


def test_existing_demo_directory_is_protected(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "demo"
    directory.mkdir()

    sentinel = directory / "existing.txt"
    sentinel.write_text("original", encoding="utf-8")

    with pytest.raises(FileExistsError):
        run_demo(directory)

    assert sentinel.read_text(encoding="utf-8") == "original"
    assert len(list(directory.iterdir())) == 1
