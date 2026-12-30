import json
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import pytest
from openpyxl import Workbook

from entity_reconciliation import cli
from entity_reconciliation.cli import main
from entity_reconciliation.configuration import JobConfig
from entity_reconciliation.execution import ExecutionResult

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


def test_provenance_matches_input_bytes(tmp_path: Path) -> None:
    source = tmp_path / "source.csv"
    write_input(source, "001,Alpha,T01\n")
    target = tmp_path / "target.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Vendors"
    sheet.append(["Code", "Company", "Tax"])
    sheet.append(["001", "Alpha", "T01"])
    workbook.save(target)
    workbook.close()
    config = (
        'operation = "replication"\n'
        + SOURCE_CONFIG
        + TARGET_CONFIG.replace("target.csv", "target.xlsx").replace('"csv"', '"xlsx"')
        + '\nsheet = "Vendors"\n[target.columns]\n'
        + 'business_code = "Code"\nname = "Company"\ntax_identifier = "Tax"\n'
    )
    report = run_job(tmp_path, config)
    provenance = report["provenance"]
    assert (
        provenance["configuration_sha256"]
        == sha256((tmp_path / "job.toml").read_bytes()).hexdigest()
    )
    assert provenance["engine_version"] == version("entity-reconciliation-engine")
    assert provenance["source"]["sha256"] == sha256(source.read_bytes()).hexdigest()
    assert provenance["target"]["sha256"] == sha256(target.read_bytes()).hexdigest()
    assert provenance["target"]["worksheet"] == "Vendors"
    assert provenance["target"]["columns"]["business_code"] == "Code"
    assert provenance["matching_limits"] is None
    assert "path" not in provenance["source"]
    assert "path" not in provenance["target"]


@pytest.mark.parametrize("filename", ["job.toml", "source.csv", "target.csv"])
def test_changed_input_creates_no_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    write_input(tmp_path / "source.csv", "001,Alpha,T01\n")
    write_input(tmp_path / "target.csv", "001,Alpha,T01\n")
    configuration = tmp_path / "job.toml"
    configuration.write_text(
        'operation = "replication"\n' + SOURCE_CONFIG + TARGET_CONFIG, encoding="utf-8"
    )
    output = tmp_path / "report.json"
    execute_original = cli.execute

    def mutate(
        config: JobConfig, *, max_pairs: int = 50_000_000, max_candidates: int = 100_000
    ) -> ExecutionResult:
        result = execute_original(config, max_pairs=max_pairs, max_candidates=max_candidates)
        changed = tmp_path / filename
        changed.write_bytes(changed.read_bytes() + b"\n")
        return result

    monkeypatch.setattr(cli, "execute", mutate)
    assert main(["run", "--config", str(configuration), "--output", str(output)]) == 1
    assert not output.exists()


@pytest.mark.parametrize("strategy", ["exact", "exhaustive", "optimized"])
@pytest.mark.parametrize(
    ("flag", "message"),
    [
        ("--max-pairs", "Possible pair limit exceeded"),
        ("--max-candidates", "Candidate limit exceeded"),
    ],
)
def test_matching_limits_reject_without_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], strategy: str, flag: str, message: str
) -> None:
    write_input(tmp_path / "source.csv", "001,Alpha,T01\n002,Alpha,T01\n003,Alpha,T01\n")
    configuration = tmp_path / "job.toml"
    configuration.write_text(
        'operation = "deduplicate"\n' + SOURCE_CONFIG + f'\n[matching]\nstrategy = "{strategy}"\n',
        encoding="utf-8",
    )
    output = tmp_path / "report.json"
    arguments = ["run", "--config", str(configuration), "--output", str(output)]
    assert main([*arguments, flag, "2"]) == 1
    assert message in capsys.readouterr().err
    assert not output.exists()
    assert main([*arguments, "--max-pairs", "3", "--max-candidates", "3"]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["summary"]["candidate_matches"] == 3
    assert report["provenance"]["matching_limits"] == {"max_pairs": 3, "max_candidates": 3}


def test_optimized_fuzzy_candidates_count_toward_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_input(
        tmp_path / "source.csv", "001,Alpha Trading,\n002,Alpha Tradin,\n003,Alph Trading,\n"
    )
    config = tmp_path / "job.toml"
    config.write_text(
        'operation = "deduplicate"\n' + SOURCE_CONFIG + '\n[matching]\nstrategy = "optimized"\n',
        encoding="utf-8",
    )
    output = tmp_path / "report.json"
    args = ["run", "--config", str(config), "--output", str(output)]
    assert main([*args, "--max-candidates", "1"]) == 1
    assert "Candidate limit exceeded" in capsys.readouterr().err
    assert not output.exists()
    assert main([*args, "--max-candidates", "3"]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["summary"]["candidate_matches"] >= 2


def test_cross_scope_pair_limit_and_replication_exemption(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_input(tmp_path / "source.csv", "001,Alpha,T01\n002,Beta,T02\n")
    write_input(tmp_path / "target.csv", "001,Alpha,T01\n002,Beta,T02\n")
    configuration = tmp_path / "job.toml"
    configuration.write_text(
        'operation = "resolve"\n' + SOURCE_CONFIG + TARGET_CONFIG, encoding="utf-8"
    )
    output = tmp_path / "report.json"
    args = ["run", "--config", str(configuration), "--output", str(output)]
    assert main([*args, "--max-pairs", "3"]) == 1
    assert "Possible pair limit exceeded (4 > 3)" in capsys.readouterr().err
    assert not output.exists()
    configuration.write_text(
        'operation = "replication"\n' + SOURCE_CONFIG + TARGET_CONFIG, encoding="utf-8"
    )
    assert main([*args, "--max-pairs", "1", "--max-candidates", "1"]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["summary"]["consistent"] == 2
    assert report["provenance"]["matching_limits"] is None


@pytest.mark.parametrize("flag", ["--max-pairs", "--max-candidates"])
def test_nonpositive_matching_limit_rejected(tmp_path: Path, flag: str) -> None:
    output = tmp_path / "report.json"
    with pytest.raises(SystemExit) as error:
        main(["run", "--config", str(tmp_path / "job.toml"), "--output", str(output), flag, "0"])
    assert error.value.code == 2
    assert not output.exists()
