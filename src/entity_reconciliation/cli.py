"""Command-line entry point for local, read-only reconciliation."""

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from entity_reconciliation.adapters import DatasetImportError
from entity_reconciliation.configuration import ConfigurationError, load_config
from entity_reconciliation.execution import execute
from entity_reconciliation.reporting import build_report, write_json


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

        config = load_config(config_path)
        result = execute(config)
        document = build_report(result)

        write_json(output_path, document)

    except (ConfigurationError, DatasetImportError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Operation: {config.operation.value}")
    print(f"Report written: {output_path}")
    print("Review required. No records have been merged or updated.")

    return 0
