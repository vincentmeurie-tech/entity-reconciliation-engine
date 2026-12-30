"""Command-line entry point for local, read-only reconciliation."""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import asdict
from hashlib import file_digest
from importlib.metadata import version
from pathlib import Path

from entity_reconciliation.adapters import DatasetImportError
from entity_reconciliation.configuration import (
    ConfigurationError,
    DatasetConfig,
    InputFormat,
    Operation,
    load_config,
)
from entity_reconciliation.execution import DEFAULT_MAX_CANDIDATES, DEFAULT_MAX_PAIRS, execute
from entity_reconciliation.reporting import build_report, write_json


def _positive_integer(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer.")
    return number


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _input_provenance(config: DatasetConfig, digest: str) -> dict[str, object]:
    return {
        "sha256": digest,
        "format": config.format.value,
        "columns": asdict(config.columns),
        "worksheet": config.sheet if config.format is InputFormat.XLSX else None,
        "delimiter": config.delimiter if config.format is InputFormat.CSV else None,
        "encoding": config.encoding if config.format is InputFormat.CSV else None,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="entity-reconcile",
        description="Offline entity reconciliation and replication auditing.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=version("entity-reconciliation-engine"),
    )

    subcommands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    run = subcommands.add_parser(
        "run",
        help="Execute a validated TOML job.",
    )

    run.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to the TOML job configuration.",
    )

    run.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Path to a new JSON review report.",
    )

    run.add_argument(
        "--max-pairs",
        type=_positive_integer,
        default=DEFAULT_MAX_PAIRS,
        help="Maximum possible pairs for matching jobs (default: %(default)s).",
    )
    run.add_argument(
        "--max-candidates",
        type=_positive_integer,
        default=DEFAULT_MAX_CANDIDATES,
        help="Maximum retained candidates for matching jobs (default: %(default)s).",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    try:
        config_path: Path = args.config
        output_path: Path = args.output

        if output_path.suffix.lower() != ".json":
            raise ValueError("The output path must use the .json extension.")

        if output_path.exists():
            raise FileExistsError("Output report already exists.")

        config_digest = _sha256(config_path)
        config = load_config(config_path)
        source_digest = _sha256(config.source.path)
        target = config.target
        target_digest = _sha256(target.path) if target is not None else None

        result = execute(
            config,
            max_pairs=args.max_pairs,
            max_candidates=args.max_candidates,
        )
        document = build_report(result)

        if (
            _sha256(config_path) != config_digest
            or _sha256(config.source.path) != source_digest
            or (target is not None and _sha256(target.path) != target_digest)
        ):
            raise ValueError("Configuration or input changed during execution; no report written.")

        document["provenance"] = {
            "engine_version": version("entity-reconciliation-engine"),
            "rapidfuzz_version": version("rapidfuzz"),
            "openpyxl_version": version("openpyxl"),
            "configuration_sha256": config_digest,
            "source": _input_provenance(config.source, source_digest),
            "target": (
                _input_provenance(target, target_digest)
                if target is not None and target_digest is not None
                else None
            ),
            "matching_limits": (
                {"max_pairs": args.max_pairs, "max_candidates": args.max_candidates}
                if config.operation is not Operation.REPLICATION
                else None
            ),
        }

        write_json(output_path, document)

    except (ConfigurationError, DatasetImportError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Operation: {config.operation.value}")
    print(f"Report written: {output_path}")
    print("Review required. No records have been merged or updated.")

    return 0
