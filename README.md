# GitHub Code Dataset Pipeline

A modular, reproducible pipeline for discovering GitHub repositories and transforming source code into high-quality, validated datasets.

> **Project status:** Phase 1 — Project Foundation is complete. Pipeline capabilities will be delivered incrementally.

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

The pipeline follows a staged architecture: repository metadata is discovered and reviewed first; only eligible, pinned revisions are ingested; extracted code then passes through parsing, normalization, quality checks, and deterministic dataset export.

```mermaid
flowchart TD
    A["GitHub REST API"] --> B["Repository Discovery"]
    B --> D[("Repository Registry")]
    D --> C["Selection & License Review"]
    C -->|Rejected / Review| X["Decision Record"]
    C -->|Eligible| E["Revision Pinning<br/>Commit SHA"]
    E --> F["Safe Repository Ingestion"]
    F --> G["File Extraction & Classification"]
    G --> H["Tree-sitter Parsing"]
    H --> I["Cleaning & Normalization"]
    I --> J["Quality Assessment"]
    J -->|Pass| K["Dataset Transformation"]
    J -->|Fail| Q["Rejected Samples & Report"]
    K --> L["JSONL Serialization"]
    L --> M["Repository-level Splitting"]
    M --> N["Validation & Manifest"]
    N --> O[("Versioned Dataset Release")]
```

See [Technical Design](docs/TECHNICAL_DESIGN.md) for component boundaries, data flow, storage zones, and processing details, and the [Roadmap](docs/ROADMAP.md) for delivery phases.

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
├── LICENSE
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

The project code is licensed under the [Apache License 2.0](LICENSE). This license applies to this project's code, not to source code collected from GitHub; dataset content remains subject to each source repository's license and the project's eligibility policy.
