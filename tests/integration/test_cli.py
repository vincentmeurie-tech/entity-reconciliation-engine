import json
from pathlib import Path

import pytest

from entity_reconciliation.cli import main

SOURCE_CONFIG = """
[source]
id = "reference"
kind = "vendor"
path = "source.csv"
format = "csv"
"""


TARGET_CONFIG = """
[target]
id = "replica"
kind = "vendor"
path = "target.csv"
format = "csv"
"""


def write_input(path: Path, rows: str) -> None:
    path.write_text(
        "No.,Name,VAT Registration No.\n" + rows,
        encoding="utf-8",
    )


def run_job(
    tmp_path: Path,
    configuration: str,
    output_name: str = "report.json",
) -> dict[str, object]:
    config = tmp_path / "job.toml"
    config.write_text(configuration, encoding="utf-8")

    output = tmp_path / output_name

    assert main(["run", "--config", str(config), "--output", str(output)]) == 0

    return json.loads(output.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("strategy", "expected"),
    [
        ("exact", 1),
        ("exhaustive", 3),
        ("optimized", 3),
    ],
)
def test_matching_strategies(
    tmp_path: Path,
    strategy: str,
    expected: int,
) -> None:
    write_input(
        tmp_path / "source.csv",
        "001,Alpha Trading,\n002,Alpha Trading,\n003,Alpha Tradin,\n",
    )

    report = run_job(
        tmp_path,
        'operation = "deduplicate"\n' + SOURCE_CONFIG + f'\n[matching]\nstrategy = "{strategy}"\n',
    )

    assert report["schema_version"] == 1
    assert report["strategy"] == strategy
    assert report["summary"]["candidate_matches"] == expected
    assert report["summary"]["clusters"] == 1
    assert len(report["source"]["records"]) == 3


def test_optimized_and_exhaustive_report_equivalence(
    tmp_path: Path,
) -> None:
    write_input(
        tmp_path / "source.csv",
        "001,Alpha Trading,\n002,Beta Industries,\n",
    )

    write_input(
        tmp_path / "target.csv",
        "003,Alpha Tradin,\n004,Beta Industries,\n",
    )

    base = 'operation = "resolve"\n' + SOURCE_CONFIG + TARGET_CONFIG

    reference = run_job(
        tmp_path,
        base + '\n[matching]\nstrategy = "exhaustive"\n',
        "reference.json",
    )

    optimized = run_job(
        tmp_path,
        base + '\n[matching]\nstrategy = "optimized"\n',
        "optimized.json",
    )

    assert reference["matches"] == optimized["matches"]
    assert reference["cluster_review"] == optimized["cluster_review"]
    assert optimized["optimization_stats"] is not None


def test_conflicting_matches_are_preserved(tmp_path: Path) -> None:
    write_input(
        tmp_path / "source.csv",
        "001,Alpha,T01\n002,Alpha,T02\n",
    )

    report = run_job(
        tmp_path,
        'operation = "deduplicate"\n'
        + SOURCE_CONFIG
        + '\n[source.columns]\ndefault_namespace = "SYNTHETIC"\n'
        + '\n[matching]\nstrategy = "exact"\n',
    )

    assert report["summary"]["candidate_matches"] == 1
    assert report["summary"]["conflicting_matches"] == 1
    assert report["summary"]["clusters"] == 0
    assert report["matches"][0]["conflicting"] is True


def test_replication_report(tmp_path: Path) -> None:
    write_input(
        tmp_path / "source.csv",
        "001,Alpha,T01\n002,Beta,T02\n",
    )

    write_input(
        tmp_path / "target.csv",
        "001,Other,T01\nLOCAL-1,Local Entity,T03\n",
    )

    report = run_job(
        tmp_path,
        'operation = "replication"\n'
        + SOURCE_CONFIG
        + TARGET_CONFIG
        + '\n[replication]\nlocal_prefixes = ["LOCAL-"]\n',
    )

    assert report["summary"]["expected_mappings"] == 2
    assert report["summary"]["inconsistent"] == 2
    assert report["summary"]["local_records"] == 1

    checks = report["replication_review"]["checks"]

    assert checks[0]["issues"] == ["field_mismatch"]
    assert checks[1]["issues"] == ["missing_replica"]


def test_existing_output_is_not_overwritten(tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    output.write_text("original", encoding="utf-8")

    code = main(
        [
            "run",
            "--config",
            str(tmp_path / "missing.toml"),
            "--output",
            str(output),
        ]
    )

    assert code == 1
    assert output.read_text(encoding="utf-8") == "original"


def test_invalid_configuration_creates_no_report(tmp_path: Path) -> None:
    output = tmp_path / "report.json"

    code = main(
        [
            "run",
            "--config",
            str(tmp_path / "missing.toml"),
            "--output",
            str(output),
        ]
    )

    assert code == 1
    assert not output.exists()
