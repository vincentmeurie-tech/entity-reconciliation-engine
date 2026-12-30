"""Spreadsheet-oriented views of versioned reconciliation reports."""

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, cast

from openpyxl import Workbook

type CellValue = str | int | float | bool | None
type JsonObject = dict[str, object]
type Row = tuple[CellValue, ...]


@dataclass(frozen=True, slots=True)
class ReviewTable:
    name: str
    columns: tuple[str, ...]
    rows: tuple[Row, ...]


def _unique_json_object(
    pairs: list[tuple[str, object]],
) -> JsonObject:
    result: JsonObject = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")

        result[key] = value

    return result


def _finite_json_float(value: str) -> float:
    result = float(value)

    if not math.isfinite(result):
        raise ValueError("Non-finite JSON number.")

    return result


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError("Non-standard JSON numeric constant.")


def _object(value: object) -> JsonObject:
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")

    return cast(JsonObject, value)


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("Expected a JSON array.")

    return cast(list[object], value)


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a JSON string.")

    return value


def _cell(value: object) -> CellValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
    )


def _identity(value: object) -> tuple[str, str]:
    record = _object(value)
    dataset = _object(record["dataset_id"])

    return _string(dataset["value"]), _string(record["value"])


def _record_row(record: JsonObject) -> Row:
    dataset, record_id = _identity(record["record_id"])

    tax = _object(record["tax_id"]) if record.get("tax_id") is not None else {}

    return (
        dataset,
        record_id,
        _cell(record.get("kind")),
        _cell(record.get("business_code")),
        _cell(record.get("name")),
        _cell(tax.get("namespace")),
        _cell(tax.get("value")),
    )


_RECORD_COLUMNS = (
    "dataset_id",
    "record_id",
    "kind",
    "business_code",
    "name",
    "tax_namespace",
    "tax_identifier",
)


def _records(
    report: JsonObject,
) -> tuple[ReviewTable, dict[tuple[str, str], JsonObject]]:
    rows: list[Row] = []
    lookup: dict[tuple[str, str], JsonObject] = {}

    for side in ("source", "target"):
        if report.get(side) is None:
            continue

        dataset = _object(report[side])

        for value in _array(dataset["records"]):
            record = _object(value)
            identity = _identity(record["record_id"])

            if identity in lookup:
                raise ValueError("Duplicate record identity in report.")

            lookup[identity] = record
            rows.append(_record_row(record))

    return ReviewTable("Records", _RECORD_COLUMNS, tuple(rows)), lookup


def _pair_identity(value: object) -> tuple[str, str, str, str]:
    pair = _object(value)

    return (
        *_identity(pair["first"]),
        *_identity(pair["second"]),
    )


def _record_attributes(record: JsonObject) -> Row:
    tax = _object(record["tax_id"]) if record.get("tax_id") is not None else {}

    return (
        _cell(record.get("business_code")),
        _cell(record.get("name")),
        _cell(tax.get("namespace")),
        _cell(tax.get("value")),
    )


def _matching_tables(
    report: JsonObject,
    records: dict[tuple[str, str], JsonObject],
) -> tuple[ReviewTable, ...]:
    matches: list[Row] = []

    for value in _array(report["matches"]):
        match = _object(value)

        first_dataset, first_id, second_dataset, second_id = _pair_identity(match["pair"])

        first = records[first_dataset, first_id]
        second = records[second_dataset, second_id]
        evidence = _object(match["evidence"])

        matches.append(
            (
                first_dataset,
                first_id,
                *_record_attributes(first),
                second_dataset,
                second_id,
                *_record_attributes(second),
                _cell(evidence.get("name_similarity")),
                _cell(evidence.get("name_exact")),
                _cell(evidence.get("tax_relation")),
                _cell(evidence.get("business_code_equal")),
                _cell(match.get("reasons")),
                _cell(match.get("conflicting")),
            )
        )

    match_table = ReviewTable(
        "Matches",
        (
            "first_dataset_id",
            "first_record_id",
            "first_business_code",
            "first_name",
            "first_tax_namespace",
            "first_tax_identifier",
            "second_dataset_id",
            "second_record_id",
            "second_business_code",
            "second_name",
            "second_tax_namespace",
            "second_tax_identifier",
            "name_similarity",
            "name_exact",
            "tax_relation",
            "business_code_equal",
            "reasons",
            "conflicting",
        ),
        tuple(matches),
    )

    review = _object(report["cluster_review"])

    clusters: list[Row] = []
    members: list[Row] = []
    edges: list[Row] = []
    conflicts: list[Row] = []
    multiple: list[Row] = []

    for number, value in enumerate(
        _array(review["clusters"]),
        start=1,
    ):
        cluster = _object(value)

        clusters.append(
            (
                number,
                len(_array(cluster["members"])),
                _cell(cluster.get("eligible_pair_count")),
                _cell(cluster.get("out_of_scope_pair_count")),
                _cell(cluster.get("density")),
                _cell(cluster.get("unlinked_eligible_pairs")),
                _cell(cluster.get("complete_within_scope")),
            )
        )

        for member in _array(cluster["members"]):
            members.append((number, *_identity(member)))

        for pair in _array(cluster["direct_pairs"]):
            edges.append((number, *_pair_identity(pair)))

        for entry in _array(cluster["namespace_conflicts"]):
            conflict = _object(entry)

            for tax_value in _array(conflict["values"]):
                conflicts.append(
                    (
                        number,
                        _cell(conflict["namespace"]),
                        _cell(tax_value),
                    )
                )

    for value in _array(review["multiple_candidates"]):
        entry = _object(value)

        for candidate in _array(entry["candidates"]):
            multiple.append(
                (
                    *_identity(entry["record_id"]),
                    *_identity(candidate),
                )
            )

    return (
        match_table,
        ReviewTable(
            "Clusters",
            (
                "cluster_id",
                "member_count",
                "eligible_pairs",
                "out_of_scope_pairs",
                "density",
                "unlinked_pairs",
                "complete_within_scope",
            ),
            tuple(clusters),
        ),
        ReviewTable(
            "Cluster Members",
            ("cluster_id", "dataset_id", "record_id"),
            tuple(members),
        ),
        ReviewTable(
            "Cluster Edges",
            (
                "cluster_id",
                "first_dataset_id",
                "first_record_id",
                "second_dataset_id",
                "second_record_id",
            ),
            tuple(edges),
        ),
        ReviewTable(
            "Fiscal Conflicts",
            ("cluster_id", "namespace", "tax_identifier"),
            tuple(conflicts),
        ),
        ReviewTable(
            "Singletons",
            ("dataset_id", "record_id"),
            tuple(_identity(value) for value in _array(review["singletons"])),
        ),
        ReviewTable(
            "Multiple Candidates",
            (
                "dataset_id",
                "record_id",
                "candidate_dataset_id",
                "candidate_record_id",
            ),
            tuple(multiple),
        ),
    )


def _replication_tables(
    report: JsonObject,
) -> tuple[ReviewTable, ...]:
    review = _object(report["replication_review"])

    checks: list[Row] = []
    members: list[Row] = []
    differences: list[Row] = []
    classifications: list[Row] = []

    for number, value in enumerate(
        _array(review["checks"]),
        start=1,
    ):
        check = _object(value)
        mapping = _object(check["mapping"])

        source = _array(check["reference_records"])
        target = _array(check["replica_records"])
        fields = _array(check["differences"])

        checks.append(
            (
                number,
                _cell(mapping["reference_code"]),
                _cell(mapping["replica_code"]),
                len(source),
                len(target),
                _cell(check["consistent"]),
                _cell(check["issues"]),
                len(fields),
            )
        )

        for side, entries in (
            ("reference", source),
            ("replica", target),
        ):
            for entry in entries:
                members.append((number, side, *_identity(entry)))

        for value in fields:
            difference = _object(value)

            differences.append(
                (
                    number,
                    _cell(difference["field"]),
                    _cell(difference.get("reference_value")),
                    _cell(difference.get("replica_value")),
                    _cell(difference.get("normalized_equal")),
                )
            )

    for category in (
        "invalid_reference_keys",
        "invalid_replica_keys",
        "unplanned_reference",
        "local_records",
        "unexpected_replica",
        "unclassified_replica",
    ):
        for value in _array(review[category]):
            classifications.append((category, *_identity(value)))

    return (
        ReviewTable(
            "Replication",
            (
                "check_id",
                "reference_code",
                "replica_code",
                "reference_count",
                "replica_count",
                "consistent",
                "issues",
                "difference_count",
            ),
            tuple(checks),
        ),
        ReviewTable(
            "Replication Members",
            ("check_id", "side", "dataset_id", "record_id"),
            tuple(members),
        ),
        ReviewTable(
            "Differences",
            (
                "check_id",
                "field",
                "reference_value",
                "replica_value",
                "normalized_equal",
            ),
            tuple(differences),
        ),
        ReviewTable(
            "Classifications",
            ("classification", "dataset_id", "record_id"),
            tuple(classifications),
        ),
    )


def _tables(report: JsonObject) -> tuple[ReviewTable, ...]:
    if type(report.get("schema_version")) is not int or report["schema_version"] != 1:
        raise ValueError("Unsupported report schema version.")

    operation = _string(report["operation"])

    summary: list[Row] = [
        ("schema_version", 1),
        ("operation", operation),
    ]

    if "strategy" in report:
        summary.append(("strategy", _cell(report["strategy"])))

    for name, value in sorted(_object(report["summary"]).items()):
        summary.append((name, _cell(value)))

    records, lookup = _records(report)

    if operation in ("deduplicate", "resolve"):
        detail = _matching_tables(report, lookup)
    elif operation == "replication":
        detail = _replication_tables(report)
    else:
        raise ValueError("Unsupported report operation.")

    return (
        ReviewTable("Summary", ("metric", "value"), tuple(summary)),
        records,
        *detail,
    )


def _csv_value(value: CellValue) -> CellValue:
    if not isinstance(value, str) or not value:
        return value

    dangerous_prefixes = (
        "=",
        "+",
        "-",
        "@",
        "\t",
        "\r",
        "\n",
        "\uff1d",
        "\uff0b",
        "\uff0d",
        "\uff20",
    )

    if value.startswith(dangerous_prefixes) or value.lstrip().startswith(dangerous_prefixes):
        return "'" + value

    return value


def _write_csv(path: Path, table: ReviewTable) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(table.columns)

        for row in table.rows:
            writer.writerow(tuple(_csv_value(value) for value in row))


def _validate_excel_text(value: str) -> None:
    if any(ord(character) in (0xFFFE, 0xFFFF) for character in value):
        raise ValueError("Text contains an invalid XML character.")

    if len(value.encode("utf-16-le")) // 2 > 32767:
        raise ValueError("Excel cell text limit exceeded.")

    if any(ord(character) < 32 and character not in "\t\r\n" for character in value):
        raise ValueError("Text contains an invalid XML control character.")


def _write_xlsx(
    path: Path,
    tables: tuple[ReviewTable, ...],
) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)  # type: ignore[arg-type]

    try:
        for table in tables:
            if len(table.rows) + 1 > 1048576:
                raise ValueError("Excel worksheet row limit exceeded.")

            sheet = workbook.create_sheet(table.name)

            for row_number, row in enumerate(
                (table.columns, *table.rows),
                start=1,
            ):
                for column, value in enumerate(row, start=1):
                    if isinstance(value, str):
                        _validate_excel_text(value)

                    cell = sheet.cell(
                        row=row_number,
                        column=column,
                        value=value,
                    )

                    if isinstance(value, str):
                        cell.data_type = "s"

            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions

        with path.open("xb") as stream:
            workbook.save(stream)

    finally:
        workbook.close()


def export_report(report_path: Path, output_path: Path) -> None:
    """Produce a review projection of a versioned JSON report."""
    suffix = output_path.suffix.lower()

    if suffix not in (".csv", ".xlsx"):
        raise ValueError("Output must have a CSV or XLSX extension.")

    if output_path.exists():
        raise FileExistsError(output_path)

    with report_path.open(encoding="utf-8") as stream:
        report = _object(
            json.load(
                stream,
                object_pairs_hook=_unique_json_object,
                parse_float=_finite_json_float,
                parse_constant=_reject_json_constant,
            )
        )

    try:
        tables = _tables(report)
    except (KeyError, TypeError) as error:
        raise ValueError("Malformed report structure.") from error

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if suffix == ".csv":
        primary = tables[2]
        _write_csv(output_path, primary)
    else:
        _write_xlsx(output_path, tables)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="entity-reconcile-export",
        description="Export an existing JSON review report.",
    )

    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)

    arguments = parser.parse_args(argv)

    try:
        export_report(arguments.report, arguments.output)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(f"Review exported: {arguments.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
