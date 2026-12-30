"""Reproducible, entirely synthetic multi-company demonstration."""

import argparse
import csv
import json
import sys
from hashlib import sha256
from pathlib import Path
from typing import cast

from openpyxl import Workbook

from entity_reconciliation.cli import main as run_cli
from entity_reconciliation.tabular import export_report

type VendorRow = tuple[str, str, str, str]
type JsonObject = dict[str, object]

_HEADERS = (
    "Record ID",
    "No.",
    "Name",
    "VAT Registration No.",
)

_REFERENCE: tuple[VendorRow, ...] = (
    ("S001", "0001", "Fictional Aster Components", "SYN-TAX-001"),
    ("S002", "0002", "Fictional Aster Components Ltd.", "SYN-TAX-001"),
    ("S003", "0003", "Fictional Birch Logistics", "SYN-TAX-003"),
    ("S004", "0003", "Fictional Birch Logistics", "SYN-TAX-003"),
    ("S005", "0004", "Fictional Cedar Supplies", "SYN-TAX-004"),
    ("S006", "0005", "Fictional Delta Precision", "SYN-TAX-005"),
    ("S007", "0006", "Fictional Echo Materials", "SYN-TAX-006"),
)

_AFFILIATE_A: tuple[VendorRow, ...] = (
    ("A001", "0001", "Fictional Aster Components", "SYN-TAX-001"),
    ("A002", "0003", "Fictional Birch Logistics", "SYN-TAX-003"),
    ("A003", "0005", "Fictional Delta Precision", "SYN-TAX-999"),
    ("A004", "0006", "Fictional Echo Materials", "SYN-TAX-006"),
    ("A005", "0006", "Fictional Echo Materials", "SYN-TAX-006"),
    ("A006", "LOCAL-01", "Fictional Local Orion", "SYN-TAX-A01"),
)

_AFFILIATE_B: tuple[VendorRow, ...] = (
    ("B001", "B-0001", "Fictional Aster Components", "SYN-TAX-001"),
    ("B002", "B-0003", "Fictional Birch Logistics", "SYN-TAX-003"),
    ("B003", "B-0004", "Fictional Cedar Supplies Ltd.", "SYN-TAX-004"),
    ("B004", "B-0005", "Fictional Delta Precision", ""),
    ("B005", "B-0006", "Fictional Echo Materials", "SYN-TAX-006"),
    ("B006", "LOCAL-01", "Fictional Local Lyra", "SYN-TAX-B01"),
    ("B007", "B-9999", "Fictional Unexpected Vega", "SYN-TAX-B99"),
)

_EXPECTED_KEYS = ("0001", "0003", "0004", "0005", "0006")

_DATASETS = {
    "reference": ("reference.xlsx", "xlsx"),
    "affiliate-a": ("affiliate-a.csv", "csv"),
    "affiliate-b": ("affiliate-b.xlsx", "xlsx"),
}


def _write_text(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def _write_csv(
    path: Path,
    rows: tuple[VendorRow, ...],
) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(_HEADERS)
        writer.writerows(rows)


def _write_xlsx(
    path: Path,
    rows: tuple[VendorRow, ...],
) -> None:
    workbook = Workbook()

    try:
        sheet = workbook.active

        if sheet is None:
            raise RuntimeError("Workbook has no active worksheet.")

        sheet.title = "Vendors"

        for i, row in enumerate((_HEADERS, *rows), start=1):
            for j, value in enumerate(row, start=1):
                cell = sheet.cell(i, j, value or None)

                if value:
                    cell.data_type = "s"

        sheet.freeze_panes = "A2"

        with path.open("xb") as stream:
            workbook.save(stream)

    finally:
        workbook.close()


def _dataset_section(role: str, dataset_id: str) -> str:
    filename, file_format = _DATASETS[dataset_id]

    lines = [
        f"[{role}]",
        f'id = "{dataset_id}"',
        'kind = "vendor"',
        f'path = "../inputs/{filename}"',
        f'format = "{file_format}"',
    ]

    if file_format == "xlsx":
        lines.append('sheet = "Vendors"')

    lines.extend(
        [
            "",
            f"[{role}.columns]",
            'record_id = "Record ID"',
            'default_namespace = "SYNTHETIC-DEMO"',
            "",
        ]
    )

    return "\n".join(lines)


def _configuration(
    operation: str,
    source: str,
    target: str | None,
) -> str:
    lines = [
        f'operation = "{operation}"',
        "",
        _dataset_section("source", source),
    ]

    if target is not None:
        lines.append(_dataset_section("target", target))

    if operation in ("deduplicate", "resolve"):
        strategy = "optimized" if operation == "resolve" else "exhaustive"

        lines.extend(
            [
                "[matching]",
                f'strategy = "{strategy}"',
                "threshold = 85.0",
                "include_unscoped_tax_matches = false",
                "",
            ]
        )

    if operation == "replication":
        prefix = "B-" if target == "affiliate-b" else ""
        replica_prefix = "B-" if prefix else "000"

        lines.extend(
            [
                "[replication]",
                'mode = "raw"',
                'fields = ["name", "tax_id"]',
                'local_prefixes = ["LOCAL-"]',
                f'replica_prefixes = ["{replica_prefix}"]',
                "",
            ]
        )

        for key in _EXPECTED_KEYS:
            lines.extend(
                [
                    "[[replication.mappings]]",
                    f'reference_code = "{key}"',
                    f'replica_code = "{prefix}{key}"',
                    "",
                ]
            )

    lines.extend(
        [
            "[normalization.name]",
            'legal_suffixes = ["Ltd."]',
            "",
        ]
    )

    return "\n".join(lines)


def _read_report(path: Path) -> JsonObject:
    result = json.loads(path.read_text(encoding="utf-8"))

    if not isinstance(result, dict):
        raise ValueError("Invalid generated report.")

    return cast(JsonObject, result)


def _object(value: object) -> JsonObject:
    if not isinstance(value, dict):
        raise ValueError("Expected report object.")

    return cast(JsonObject, value)


def _checks(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("Expected replication checks.")

    return cast(list[object], value)


def _verify_replication(
    report: JsonObject,
    expected_consistent: int,
    expected_issues: dict[str, list[str]],
) -> None:
    summary = _object(report["summary"])

    expected = {
        "expected_mappings": 5,
        "consistent": expected_consistent,
        "inconsistent": 5 - expected_consistent,
        "local_records": 1,
        "unplanned_reference": 1,
    }

    for name, count in expected.items():
        if summary[name] != count:
            raise RuntimeError(f"Unexpected replication metric {name}: {summary[name]} != {count}")

    review = _object(report["replication_review"])

    actual: dict[str, object] = {}

    for value in _checks(review["checks"]):
        check = _object(value)
        mapping = _object(check["mapping"])

        code = mapping["reference_code"]

        if not isinstance(code, str):
            raise ValueError("Invalid reference code.")

        actual[code] = check["issues"]

    if actual != expected_issues:
        raise RuntimeError(f"Unexpected replication issue classification: {actual}")


def _input_hashes(directory: Path) -> dict[str, str]:
    return {
        path.name: sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def run_demo(directory: Path) -> Path:
    """Generate fictional exports, execute jobs and verify outcomes."""
    directory.mkdir(parents=True, exist_ok=False)

    inputs = directory / "inputs"
    jobs = directory / "jobs"
    reports = directory / "reports"

    for path in (inputs, jobs, reports):
        path.mkdir()

    _write_xlsx(inputs / "reference.xlsx", _REFERENCE)
    _write_csv(inputs / "affiliate-a.csv", _AFFILIATE_A)
    _write_xlsx(inputs / "affiliate-b.xlsx", _AFFILIATE_B)

    initial_hashes = _input_hashes(inputs)

    specifications = (
        ("deduplicate-reference", "deduplicate", "reference", None),
        ("deduplicate-a", "deduplicate", "affiliate-a", None),
        ("deduplicate-b", "deduplicate", "affiliate-b", None),
        ("resolve-a", "resolve", "reference", "affiliate-a"),
        ("resolve-b", "resolve", "reference", "affiliate-b"),
        ("replication-a", "replication", "reference", "affiliate-a"),
        ("replication-b", "replication", "reference", "affiliate-b"),
    )

    summaries: dict[str, JsonObject] = {}
    documents: dict[str, JsonObject] = {}

    for name, operation, source, target in specifications:
        config_path = jobs / f"{name}.toml"
        report_path = reports / f"{name}.json"

        _write_text(
            config_path,
            _configuration(operation, source, target),
        )

        code = run_cli(
            [
                "run",
                "--config",
                str(config_path),
                "--output",
                str(report_path),
            ]
        )

        if code != 0:
            raise RuntimeError(f"Demo job failed: {name}")

        export_report(report_path, reports / f"{name}.csv")
        export_report(report_path, reports / f"{name}.xlsx")

        document = _read_report(report_path)
        documents[name] = document
        summaries[name] = _object(document["summary"])

    _verify_replication(
        documents["replication-a"],
        1,
        {
            "0001": [],
            "0003": ["ambiguous_reference"],
            "0004": ["missing_replica"],
            "0005": ["field_mismatch"],
            "0006": ["ambiguous_replica"],
        },
    )

    _verify_replication(
        documents["replication-b"],
        2,
        {
            "0001": [],
            "0003": ["ambiguous_reference"],
            "0004": ["field_mismatch"],
            "0005": ["field_mismatch"],
            "0006": [],
        },
    )

    if summaries["replication-b"]["unexpected_replica"] != 1:
        raise RuntimeError("Unexpected replica classification failed.")

    conflicts = summaries["resolve-a"]["conflicting_matches"]

    if not isinstance(conflicts, int) or conflicts < 1:
        raise RuntimeError("Expected fiscal conflict was not reported.")

    duplicates = summaries["deduplicate-reference"]["candidate_matches"]

    if not isinstance(duplicates, int) or duplicates < 2:
        raise RuntimeError("Expected duplicate candidates were not reported.")

    if _input_hashes(inputs) != initial_hashes:
        raise RuntimeError("Original input bytes were modified.")

    report_count = len(list(reports.iterdir()))

    if report_count != 21:
        raise RuntimeError("Unexpected report count.")

    manifest = {
        "schema_version": 1,
        "synthetic_only": True,
        "validation": "passed",
        "jobs": len(specifications),
        "reports": report_count,
        "input_sha256": initial_hashes,
        "dataset_record_counts": {
            "reference": len(_REFERENCE),
            "affiliate-a": len(_AFFILIATE_A),
            "affiliate-b": len(_AFFILIATE_B),
        },
        "summaries": summaries,
    }

    manifest_path = directory / "manifest.json"

    _write_text(
        manifest_path,
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n",
    )

    return manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="entity-reconcile-demo",
        description="Run an entirely synthetic multi-company ERP demonstration.",
    )

    parser.add_argument(
        "--output-directory",
        type=Path,
        required=True,
        help="New directory for fictional inputs, configurations and reports.",
    )

    arguments = parser.parse_args(argv)

    try:
        manifest = run_demo(arguments.output_directory)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(f"Demonstration verified: {manifest}")
    print("Seven jobs, twenty-one reports. Original inputs preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
