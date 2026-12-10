# GitHub Code Dataset Pipeline

A modular, reproducible pipeline for discovering GitHub repositories and transforming source code into high-quality, validated datasets.

> **Project status:** Phase 1 — Project Foundation. The repository currently contains the project specification and initial development conventions. Pipeline implementation will be delivered incrementally.

## Goals

- Discover candidate repositories through the GitHub REST API.
- Evaluate repository metadata and maintain a traceable repository registry.
- Ingest repositories at immutable commit SHAs.
- Extract, classify, parse, clean, and assess source files.
- Produce versioned JSONL datasets with provenance and validation reports.
- Support reproducible processing and repository-level dataset splitting.

## Scope

The current project focuses on the data engineering pipeline and dataset quality. Model training and fine-tuning are explicitly outside this repository's initial scope.

## Design principles

- **Reproducibility:** every ingestion is tied to a repository URL and exact commit SHA.
- **Traceability:** retain source provenance and processing metadata throughout the pipeline.
- **Safety:** never execute code, scripts, or build steps from ingested repositories.
- **License awareness:** a missing or unclear license must not be treated as permission to reuse source code.
- **Quality first:** validate, deduplicate, and document datasets before export.
- **Modularity:** keep discovery, ingestion, extraction, transformation, and validation independently testable.

## Planned architecture

1. Repository discovery
2. Repository selection and quality scoring
3. Repository registry
4. Repository ingestion
5. File extraction and classification
6. Syntax-aware parsing
7. Cleaning and normalization
8. Data quality assessment
9. Dataset transformation
10. JSONL generation
11. Repository-level dataset splitting
12. Validation, manifests, and reporting

See [Technical Design](docs/TECHNICAL_DESIGN.md) and the [Roadmap](docs/ROADMAP.md).

## Technology direction

The initial implementation is planned in Python. The design anticipates the GitHub REST API, SQLite for a local registry, Tree-sitter for syntax-aware parsing, and JSONL for dataset interchange. Specific dependencies will be introduced when their corresponding implementation phase begins.

## Development setup

The project targets Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest
```

## Repository layout

```text
.
├── .github/
│   └── pull_request_template.md
├── docs/
│   ├── ROADMAP.md
│   └── TECHNICAL_DESIGN.md
├── src/
│   └── code_dataset_pipeline/
├── tests/
├── .env.example
├── .gitignore
├── CONTRIBUTING.md
├── pyproject.toml
└── SECURITY.md
```

## Configuration

Copy `.env.example` to `.env` for local configuration. Never commit credentials or personal access tokens. GitHub API authentication should use a token supplied through the environment.

## Data and licensing notice

Repository visibility does not determine whether source code may be redistributed or used for dataset creation. The pipeline must record license information and apply an explicit eligibility policy. Repositories without a clearly identified license should be excluded from redistribution-oriented dataset outputs unless their reuse terms have been independently established.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development conventions and the expected contribution workflow.

## License

No license has been selected for this project yet. Until a license is added, all rights are reserved by default.
