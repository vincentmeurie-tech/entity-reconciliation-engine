# Entity Reconciliation Engine

An offline Python engine for duplicate detection, cross-dataset entity
resolution and replication consistency auditing.

## Motivation

Identifying the same business entity across several datasets is not
equivalent to finding equal strings. Names change, identifiers are
missing, legal suffixes differ and business codes may be duplicated.
Even an apparently convincing similarity score may coexist with
contradictory fiscal information.

The problem becomes more consequential when several companies maintain
related supplier or customer reference datasets in an ERP system.

This project separates candidate generation, evidence assessment,
graph-based review and replication auditing. It reports uncertainty
rather than automatically merging records.

The operational workflow is inspired by multi-company Business Central
reference-data management. It does not require an ERP instance.

## Quick start

Python 3.13 is required.

Create and activate a virtual environment, then install the project:

    python -m pip install .

Run the complete synthetic demonstration:

    entity-reconcile-demo --output-directory demo

The demonstration creates three fictional company datasets, seven
TOML configurations and twenty-one review reports.

The output directory must not already exist.

## Run an individual audit

    entity-reconcile run --config demo/jobs/replication-a.toml --output audit.json

Export the existing report without recalculating the analysis:

    entity-reconcile-export --report audit.json --output audit.xlsx

    entity-reconcile-export --report audit.json --output audit.csv

Run the commands with --help for the available options.

Matching jobs apply configurable scope and candidate limits. Use
`--max-pairs` and `--max-candidates` to authorize larger jobs explicitly.
CLI reports record input and configuration SHA256 digests and engine
version; see the operational documentation for the guarantees and limits.

## Test with your own Business Central export

Save an authorized vendor list export as `data/raw/vendors.xlsx` and
create `data/raw/bc-vendors.toml` with the following content:

```toml
operation = "deduplicate"

[source]
id = "bc-vendors"
kind = "vendor"
path = "vendors.xlsx"
format = "xlsx"

[matching]
strategy = "optimized"
```

Run the audit from the repository root and export it for review:

```sh
entity-reconcile run --config data/raw/bc-vendors.toml --output data/output/bc-vendors.json
entity-reconcile-export --report data/output/bc-vendors.json --output data/output/bc-vendors.xlsx
```

The default column labels are `No.`, `Name` and `VAT Registration No.`.
For localized or customized exports, map the actual headers under
`[source.columns]` using `business_code`, `name` and `tax_identifier`.
Set `sheet` under `[source]` if the workbook contains multiple sheets.
Identifiers must be stored as text, not formatted numbers or formulas.
For customer exports, select `kind = "customer"`. CSV input is also supported.

The files are processed locally without modifying the source or connecting
to Business Central. Both `data/raw/` and `data/output/` are excluded from Git
by default. Use only data you are authorized to process and protect the
reports as you would the original exports. The output files must not
already exist.

## Architecture

The engine has independent components for:

- Typed entity and dataset contracts.
- Configurable Unicode and tax identifier normalization.
- Exact indexing and exhaustive reference matching.
- Conservative candidate selection using mathematical similarity bounds.
- Graph-based clustering and contradiction detection.
- Explicit replication mappings and field-level consistency auditing.
- Synthetic data generation and ground-truth evaluation.
- Read-only CSV and XLSX import.
- Typed TOML configuration and versioned JSON reporting.
- Spreadsheet-oriented review exports.

The exhaustive matching implementation serves as the reference against
which optimized candidate selection is evaluated.

Connected components represent groups of candidates requiring review,
not confirmed legal entities. A conflicting fiscal relationship is
retained as evidence rather than silently discarded.

## Experimental results

The experimental campaigns use synthetic datasets with independently
retained ground truth.

The reference matching campaign includes 42 measurements over
intra-dataset and cross-dataset matching scopes.

The optimization campaign includes 16 configurations. Complete
candidate-output equivalence with the exhaustive implementation was
observed in every measured configuration. On standard synthetic
distributions, similarity comparisons were reduced by more than 99%,
but runtime improvements were substantially smaller.

Under adverse homonym and Unicode distributions, the optimized
implementation could be slower than the exhaustive reference.
Optimization does not remove the need to examine data distribution.

The replication campaign includes ten configurations and validates
reported outcomes against generation truth, including ambiguous
business keys and missing replicas.

Detailed methodology, results and limitations:

- [Reference matching evaluation](docs/reference-evaluation.md)
- [Optimization evaluation](docs/optimization-evaluation.md)
- [Replication audit](docs/replication-audit.md)

Original experimental snapshots are retained in
[benchmarks/results](benchmarks/results).

## Operational demonstration

The fixed demonstration models one reference company and two
affiliates. It deliberately introduces ambiguous keys, missing
replicas, fiscal contradictions and field differences.

| Dataset | Observed records |
|---|---:|
| Reference | 7 |
| Affiliate A | 6 |
| Affiliate B | 7 |

| Replication scope | Expected | Consistent | Inconsistent |
|---|---:|---:|---:|
| Affiliate A | 5 | 1 | 4 |
| Affiliate B | 5 | 2 | 3 |

Affiliate B uses a separate business code convention.

All expected replication outcomes are verified automatically.
SHA256 checks confirm that input files remain unchanged during
processing.

The JSON output is the authoritative report. CSV and XLSX provide
review projections suitable for spreadsheet-based workflows.

See the [operational interface documentation](docs/operational-interface.md)
for configuration, input requirements and review conventions.

## Development and validation

Install development dependencies:

    python -m pip install -e ".[dev]"

Run the quality gates:

    python -m pip check
    python -m ruff check .
    python -m ruff format --check .
    python -m mypy src benchmarks
    python -m pytest -q
    python -m build

The test suite includes unit tests, property-based tests and
end-to-end operational integration tests. Continuous integration
runs on Windows and Ubuntu with Python 3.13.

The package has also been installed from a built wheel into a fresh
Python environment using a local dependency wheelhouse. All seven JSON
reports, seven CSV tables and seven XLSX workbooks were compared with
the development demonstration and found equivalent by content.

## Limitations

This is a research and engineering project, not a certified ERP
integration or automated master-data governance system.

No production Business Central exports have been used for its
validation. All demonstration data is fictional.

Synthetic precision and recall should not be interpreted as measured
accuracy on operational supplier or customer populations.

Matching thresholds, fiscal namespaces, business key conventions and
replication policies require validation against the intended dataset.

Exhaustive matching has quadratic pair growth. Conservative
optimization can reduce the number of similarity computations, but
dense candidate populations may still require substantial computation
and memory.

Spreadsheet import and export are intended for trusted local files.
The application is not a sandbox for arbitrary untrusted documents.
Generated reports may contain confidential data and must be handled
accordingly.

No source records are merged, updated or transmitted by the engine.


## License

This project is distributed under the [MIT License](LICENSE).
