from pathlib import Path

import pytest

from entity_reconciliation.configuration import (
    ConfigurationError,
    InputFormat,
    MatchingStrategy,
    Operation,
    load_config,
)
from entity_reconciliation.replication import ComparisonMode, KeyMapping

BASE = """
operation = "deduplicate"

[source]
id = "reference"
kind = "vendor"
path = "data/reference.csv"
format = "csv"
"""


TARGET = """
[target]
id = "affiliate"
kind = "vendor"
path = "data/affiliate.xlsx"
format = "xlsx"
sheet = "Vendors"
"""


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "job.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_default_configuration(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, BASE))

    assert config.operation is Operation.DEDUPLICATE
    assert config.source.path == tmp_path / "data" / "reference.csv"
    assert config.source.format is InputFormat.CSV
    assert config.strategy is MatchingStrategy.EXHAUSTIVE
    assert config.target is None
    assert config.matching.threshold == 85.0


def test_cross_dataset_configuration(tmp_path: Path) -> None:
    text = (
        BASE.replace("deduplicate", "resolve")
        + TARGET
        + """
[matching]
strategy = "optimized"
threshold = 91.0
include_unscoped_tax_matches = false

[normalization.name]
legal_suffixes = ["Ltd", "GmbH"]
"""
    )

    config = load_config(write_config(tmp_path, text))

    assert config.target is not None
    assert config.target.format is InputFormat.XLSX
    assert config.target.sheet == "Vendors"
    assert config.strategy is MatchingStrategy.OPTIMIZED
    assert config.matching.threshold == 91.0
    assert not config.matching.include_unscoped_tax_matches
    assert config.matching.name_policy.legal_suffixes == ("Ltd", "GmbH")


def test_replication_configuration(tmp_path: Path) -> None:
    text = (
        BASE.replace("deduplicate", "replication")
        + TARGET
        + """
[replication]
mode = "normalized"
fields = ["name"]
local_prefixes = ["LOCAL-"]

[[replication.mappings]]
reference_code = "A"
replica_code = "B"
"""
    )

    config = load_config(write_config(tmp_path, text))

    assert config.operation is Operation.REPLICATION
    assert config.replication.mode is ComparisonMode.NORMALIZED
    assert config.replication.mappings == (KeyMapping("A", "B"),)
    assert config.replication.local_prefixes == ("LOCAL-",)


def test_empty_replication_plan(tmp_path: Path) -> None:
    text = (
        BASE.replace("deduplicate", "replication")
        + TARGET
        + """
[replication]
mappings = []
"""
    )

    config = load_config(write_config(tmp_path, text))

    assert config.replication.mappings == ()


def test_optional_columns_can_be_disabled(tmp_path: Path) -> None:
    text = (
        BASE
        + """
[source.columns]
business_code = "Vendor Number"
name = "Company Name"
tax_identifier = false
"""
    )

    config = load_config(write_config(tmp_path, text))

    assert config.source.columns.business_code == "Vendor Number"
    assert config.source.columns.name == "Company Name"
    assert config.source.columns.tax_identifier is None


@pytest.mark.parametrize(
    "text",
    [
        "unexpected = true\n" + BASE,
        BASE + "\n[matching]\nthreshold = true\n",
        BASE + "\n[matching]\nthreshold = 101\n",
        BASE + "\n[matching]\nstrategy = 'unknown'\n",
        BASE + TARGET,
        BASE.replace("deduplicate", "resolve"),
        BASE.replace("deduplicate", "resolve")
        + TARGET.replace('id = "affiliate"', 'id = "reference"'),
        BASE + "\n[source.columns]\nmisspelled = 'Name'\n",
    ],
)
def test_invalid_configuration(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigurationError):
        load_config(write_config(tmp_path, text))
