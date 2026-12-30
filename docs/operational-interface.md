# Operational interface

The engine operates on local tabular exports. It does not connect to an
ERP instance, modify a source spreadsheet, or merge business records.
Its outputs describe candidates and replication discrepancies requiring
human review.

## Installation

Python 3.13 is required.

From a source checkout, install the package with:

    python -m pip install .

For development and testing:

    python -m pip install -e ".[dev]"

The installed distribution exposes three console commands.

## Reproducible demonstration

    entity-reconcile-demo --output-directory demo

The output directory must not already exist. The command creates three
fictional company datasets, seven TOML job configurations, and twenty-one
reports. All names, business identifiers and tax values in the
demonstration are synthetic.

The reference dataset contains seven records. Affiliate A contains six,
and affiliate B contains seven. Affiliate B uses a separate business
code convention, connected to the reference through explicit mappings.

The expected replication outcomes are:

| Scope | Expected mappings | Consistent | Inconsistent |
|---|---:|---:|---:|
| Affiliate A | 5 | 1 | 4 |
| Affiliate B | 5 | 2 | 3 |

The demonstration also contains duplicated reference keys, missing
replicas, ambiguous target keys, field divergences, local records,
an unexpected replica and conflicting tax evidence.

The replication outcomes are checked against the scenario definition.
Input SHA256 values are calculated before processing and verified again
after report generation.

## Running an audit

    entity-reconcile run --config demo/jobs/replication-a.toml --output audit.json

The configuration specifies the operation, dataset identifiers, entity
category, input paths, column mappings and applicable policies.

Relative input paths are resolved relative to the configuration file.

Supported operations are:

- deduplicate: candidate detection within one dataset;
- resolve: candidate detection between two datasets;
- replication: audit of explicitly expected or inferred business keys.

The matching strategies are exact, exhaustive and optimized. The
exhaustive strategy is the reference implementation. The optimized
strategy is designed to preserve its candidate output. Its performance
depends on the data distribution.

An exit status of zero means that the job executed successfully. It does
not mean that the audited dataset is free of anomalies.

## Operational safeguards and provenance

Matching jobs refuse scopes above 50,000,000 possible pairs by default,
regardless of matching strategy. A separate limit of 100,000 retained
candidates applies during candidate construction, including exact seed
pairs produced by the optimized strategy. These are conservative operational
limits, not memory or runtime guarantees. Replication audits do not use
pairwise matching and are not subject to these two limits.

To authorize a larger scope explicitly, set `--max-pairs` and/or
`--max-candidates` on the run command. Values must be positive integers.
A limit breach fails the job without writing a report; no candidates are
silently dropped. Inspect the dataset and available resources before
increasing either threshold.

CLI-generated JSON reports include an additive `provenance` object in
schema version 1. It records SHA256 digests of the job configuration and
input files, the installed engine and dependency versions, the input
format, column mapping, configured worksheet (null means automatic
single-sheet selection), CSV settings where applicable, and matching
limits. Files are hashed before and after the analysis; a detected
change aborts the report. Keep inputs stable while executing the job.
This check is not a filesystem snapshot or cryptographic authentication,
and it cannot detect a change that is reverted before the second hash.
Absolute local file paths are not included in the provenance object.

## Input requirements

CSV and XLSX inputs are supported. Column names and worksheet selection
are configurable. The default column names are No., Name and
VAT Registration No.

Business and tax identifiers should be exported as text. Numeric,
formula and error cells in mapped Excel columns are rejected rather than
silently converted. Duplicate technical identifiers are rejected.
Business codes may be duplicated and are retained for audit.

Tax namespaces are explicit configuration or input values. The engine
does not infer jurisdiction from identifier spelling.

## Review exports

    entity-reconcile-export --report audit.json --output audit.xlsx

    entity-reconcile-export --report audit.json --output audit.csv

The JSON report is the versioned, authoritative representation of the
execution result. CSV provides the principal candidate or replication
review table. XLSX provides separate worksheets for records, matches,
clusters, conflicts or replication checks, depending on the operation.

CSV values with potentially dangerous spreadsheet formula prefixes are
escaped. XLSX text cells are written explicitly as text. Existing output
files are not overwritten.

CSV opened directly in spreadsheet software may still undergo
automatic type inference. Use XLSX when preserving text identifiers
with leading zeroes is important.

The XLSX writer enforces worksheet row and cell text limits.
Large review datasets may require substantial memory. The JSON
report should be retained when tabular export is impractical.

## Distribution verification

The project is distributed as a Python wheel and source archive.
The release workflow verifies installation into a fresh environment
using a local wheelhouse, without a package index during installation.

The installed demonstration is compared against the development
demonstration by JSON semantics, CSV cell content and XLSX cell
content and type. XLSX archive bytes are not asserted to be identical
between independent executions. The historical pre-provenance comparison
used business content; subsequent comparisons must verify each input hash
against its own generated file, rather than expecting independently
created XLSX archives to have the same digest.

## Limitations and confidentiality

The operational demonstration represents a multi-company ERP workflow,
not a certified Business Central integration. No production Business
Central export or live ERP connection was used for validation.

Column mappings, key conventions, tax namespaces, replication rules
and similarity thresholds must be reviewed against the intended
operational environment.

Matching candidates are not confirmed legal-entity identities. Neither
tax equality nor name similarity is sufficient in every context.
The engine does not make automatic merging or accounting decisions.

Input exports and generated reports may contain confidential business
data. They must be kept in an authorized local directory, subject to
the organization's data-handling requirements. Real exports and reports
must not be committed to this repository.


## Report validation and trust boundary

The tabular exporter rejects duplicate JSON object keys, non-standard
numeric constants and floating-point values outside the finite range.

It validates the supported report schema version and the structures
required for its review projections. It does not authenticate report
provenance or establish that a manually edited report corresponds to
a genuine engine execution.

Spreadsheet processing is intended for trusted local inputs. The
application does not enforce general document decompression or memory
budgets and is not designed to safely process arbitrary untrusted
workbooks as a network service.
