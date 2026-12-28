# Technical Design — GitHub Code Dataset Pipeline

## 1. Purpose

This document defines the target architecture for a modular data engineering pipeline that discovers public GitHub repositories, ingests source code, processes files, and exports validated datasets in JSONL format.

The pipeline is intended to create reproducible, traceable, quality-controlled datasets. Model training and fine-tuning are not part of this project's current scope.

## 2. Objectives

- Discover repositories matching configurable language and project criteria.
- Track repository metadata, eligibility, and processing state.
- Ingest a precise repository revision.
- Extract and classify relevant files without executing repository code.
- Parse supported languages using syntax-aware tooling.
- Normalize content and remove unsuitable or duplicate samples.
- Assess data quality and preserve provenance.
- Generate versioned JSONL datasets and validation manifests.
- Support leakage-resistant dataset splits.

## 3. Non-goals

- Training, fine-tuning, or evaluating language models.
- Executing untrusted repository code, tests, scripts, or build systems.
- Automatically assuming that publicly accessible code is licensed for reuse.
- Treating raw source files as instruction/response examples without an explicit transformation and quality policy.

## 4. High-level architecture

The pipeline is organized as a sequence of independently testable stages:

1. **Discovery:** search GitHub and collect repository metadata.
2. **Registry:** persist every discovered repository's identity, metadata, revisions, and lifecycle state.
3. **Selection:** filter registered candidates and calculate quality/eligibility signals.
4. **Ingestion:** retrieve repository content at an exact commit SHA.
5. **Extraction:** enumerate files and classify source, test, documentation, configuration, generated, and binary content.
6. **Parsing:** use language-aware parsers to extract syntax and structural context.
7. **Normalization:** decode text, normalize line endings, remove unwanted artifacts, and detect secrets.
8. **Quality assessment:** calculate measurable quality indicators and apply configurable rules.
9. **Transformation:** produce explicitly defined sample types from eligible content.
10. **Serialization:** write deterministic JSONL records.
11. **Splitting:** create train/validation/test partitions at repository or repository-family level.
12. **Validation and reporting:** verify schemas, counts, provenance, duplicates, and output manifests.

Each stage should expose clear inputs, outputs, errors, and metrics. Stages should be restartable and should not silently mutate upstream artifacts.

### 4.1 End-to-end data flow

This diagram shows the main processing path, including the license/eligibility gate and the quality-control branch. Rejected repositories or samples remain traceable through decision records and reports rather than silently disappearing.

```mermaid
flowchart TD
    GH["GitHub REST Search API"] --> DISC["1. Discovery"]
    DISC --> META["Repository metadata"]
    META --> REG[("2. Repository Registry")]
    REG --> REVIEW{"3. Selection &<br/>license eligibility"}
    REVIEW -->|Needs review / rejected| DEC["Decision and evidence"]
    REVIEW -->|Eligible| SHA["Pin exact commit SHA"]
    SHA --> ING["4. Safe ingestion"]
    ING --> RAW[("Bronze: immutable source snapshot")]
    RAW --> EXT["5. File extraction & classification"]
    EXT --> PARSE["6. Tree-sitter parsing"]
    PARSE --> CLEAN["7. Cleaning & normalization"]
    CLEAN --> SILVER[("Silver: normalized structured records")]
    SILVER --> QA["8. Data quality assessment"]
    QA -->|Pass| TRANSFORM["9. Dataset transformation"]
    QA -->|Fail| REJECT["Quality report / rejected records"]
    TRANSFORM --> JSONL["10. JSONL generation"]
    JSONL --> SPLIT["11. Repository-level split"]
    SPLIT --> VALIDATE["12. Schema & release validation"]
    VALIDATE --> GOLD[("Gold: versioned dataset release")]
    GOLD --> MANIFEST["Manifest, checksums & metrics"]
```

### 4.2 Logical component architecture

The logical view separates external services, orchestration, domain components, persistence, and generated artifacts. The registry stores metadata and state; it does not replace the source snapshots or dataset files.

```mermaid
flowchart TB
    subgraph External["External systems"]
        API["GitHub REST API"]
        REPOS["Git repositories"]
    end

    subgraph Runtime["Pipeline runtime"]
        CLI["CLI / run entry point"]
        ORCH["Pipeline coordinator"]
        DISC["Discovery client"]
        SELECT["Selection & policy engine"]
        INGEST["Ingestion service"]
        EXTRACT["Extraction & parser"]
        CLEAN["Normalization & quality"]
        EXPORT["Dataset exporter"]
    end

    subgraph Persistence["Persistence and artifacts"]
        DB[("SQLite registry")]
        BRONZE[("Bronze snapshots")]
        SILVER[("Silver records")]
        GOLD[("Gold JSONL releases")]
        REPORTS["Logs, metrics & manifests"]
    end

    CLI --> ORCH
    ORCH --> DISC
    DISC <--> API
    DISC --> DB
    SELECT <--> DB
    SELECT --> INGEST
    INGEST <--> REPOS
    INGEST --> DB
    INGEST --> BRONZE
    BRONZE --> EXTRACT
    EXTRACT --> CLEAN
    CLEAN --> SILVER
    CLEAN --> DB
    SILVER --> EXPORT
    EXPORT --> GOLD
    EXPORT --> REPORTS
    ORCH --> REPORTS
```

### 4.3 Repository processing sequence

The sequence below illustrates how a repository moves through selection and ingestion. The exact commit SHA is resolved and recorded before source files are processed. Repository contents are never executed.

```mermaid
sequenceDiagram
    autonumber
    participant U as Pipeline Coordinator
    participant G as GitHub API
    participant P as Policy Engine
    participant R as Registry
    participant I as Ingestion Worker
    participant S as Snapshot Storage

    U->>G: Search repositories
    G-->>U: Repository metadata
    U->>R: Record run and register candidates
    U->>P: Evaluate metadata and license evidence
    P-->>U: Eligibility decision
    U->>R: Store decision and evidence
    alt Eligible
        U->>G: Resolve default/ref commit
        G-->>U: Exact commit SHA
        U->>R: Persist revision and status
        U->>I: Ingest repository at SHA
        I->>S: Store immutable snapshot
        S-->>I: Snapshot location and checksum
        I->>R: Mark revision as ingested
    else Rejected or manual review
        Note over U,R: Stop until a review changes the state
    end
```

## 5. Component design

### 5.1 Repository discovery

**Input:** search configuration (language, topics, stars, update window, license filters, pagination limits).

**Source:** GitHub REST Search API.

**Responsibilities:**
- Build explicit and reproducible search queries.
- Handle pagination, rate limits, retries, and transient failures.
- Collect repository identifiers and metadata, including owner, name, URL, primary language, stars, forks, creation/update timestamps, and license metadata when available.
- Persist the search configuration and retrieval timestamp.

Discovery results are candidates only. Search metadata is not proof of license compatibility or code quality.


#### Discovery request flow

```mermaid
flowchart TD
    CFG["DiscoveryConfig"] --> QB["Query builder"]
    QB --> CLIENT["GitHubSearchClient"]
    CLIENT --> API["GitHub Search API"]
    API --> PAGE["Paginated search results"]
    PAGE --> NORMALIZE["Repository metadata normalization"]
    NORMALIZE --> CANDIDATES["Candidate repositories"]
    CLIENT -. "bounded retries / rate-limit backoff" .-> API
```

#### Discovery implementation boundary

The first discovery increment is implemented as a small Python package under `src/code_dataset_pipeline/discovery/`:

- `DiscoveryConfig` validates query constraints and pagination limits.
- `build_search_query` builds a deterministic GitHub Search syntax string.
- `GitHubSearchClient` calls the repository search endpoint, follows the API's pagination links, removes duplicates, and applies bounded retries for transport errors, server errors, and primary or secondary rate limits. If GitHub asks for a wait longer than `max_retry_wait` (300 seconds by default), it raises `GitHubDiscoveryError` instead of blocking. It logs a warning when GitHub marks results as incomplete.
- `Repository` normalizes search-result metadata into an immutable domain model. It includes selection signals (size in KB, fork and archived status, last push date, and topics). Missing signals stay unknown (`None`) rather than defaulting to a value; missing topics become an empty tuple.

The client only retrieves repository metadata. It does not clone repositories, assess license compatibility, or make eligibility decisions. A missing SPDX license value remains unknown and must not be interpreted as permission to reuse code.

The client accepts an optional token and an injectable HTTP transport and sleep function. This supports authenticated use, deterministic tests, and avoiding real network calls in the test suite. Search results are candidates; later selection and license-review stages remain separate responsibilities.

### 5.2 Repository selection

Apply configurable filters and scoring signals, such as:
- Language match and language distribution.
- Repository activity and maintenance signals.
- File and directory composition.
- Test and documentation presence.
- Repository size and extraction cost.
- License identification and reuse policy.
- Duplicate or fork relationships.

Selection should support both automated decisions and a human-review state. Scores must be explainable; do not collapse legal eligibility into a generic quality score.

### 5.3 Repository registry

Start with SQLite for local development. Keep persistence behind a repository interface so PostgreSQL can be introduced later without changing pipeline business logic.

Suggested entities:
- `repository`: stable GitHub identity and metadata.
- `repository_revision`: commit SHA and ingestion target.
- `discovery_run`: query configuration and retrieval metadata.
- `processing_run`: stage status, timestamps, errors, and metrics.
- `license_assessment`: detected license, evidence, policy decision, and reviewer notes.
- `dataset_release`: output version, manifest, and split metadata.

Repositories use the selection states `discovered`, `pending_review`, `eligible`, and `rejected`. Processing states such as queued, ingested, processed, exported, and failed describe one commit, so they belong to `repository_revision`. A failed download must not overwrite an eligibility decision.

#### Registry implementation boundary

The first registry increment is implemented under `src/code_dataset_pipeline/registry/`:

- `RepositoryRegistry` is the storage-independent interface; `SQLiteRegistry` implements it with the standard library.
- `run_discovery` runs a search and records it as completed or failed. A process that is killed outright leaves its run marked `running`.
- All candidates are registered at discovery, so rejected repositories stay traceable.
- `registry_path_from_env` reads `PIPELINE_REGISTRY_PATH`, defaulting to `./data/registry.sqlite3`.

| Table | Contents |
|---|---|
| `repository` | Latest metadata and selection state, keyed by GitHub's repository ID. Names are not unique because repositories can be renamed. |
| `discovery_run` | Query, configuration, status, and outcome of each search. |
| `discovery_result` | Repositories found by each run, with their metadata at that moment. |
| `license_assessment` | Append-only license evidence and decisions, one row per eligibility decision. |
| `state_event` | Append-only history of state changes. |

Finding a repository again refreshes its metadata but keeps its state. The exception is an eligible repository whose license changes: it returns to `pending_review`. When runs overlap, metadata from the run that started last is kept. The database's `application_id` marks it as a registry and its `user_version` identifies the schema; files with any other values are refused.

#### Eligibility rules and license gate

`evaluate` in `registry/eligibility.py` applies versioned rules from `EligibilityPolicy` to a discovered repository. Each rule returns a check with an outcome (`pass`, `review` or `reject`), a reason code, and the value it looked at:

| Check | Pass | Review | Reject |
|---|---|---|---|
| `license` | SPDX ID in `allowed_licenses` (default MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC) | missing, or `NOASSERTION` | any other license |
| `fork` | not a fork | unknown | fork |
| `archived` | not archived | unknown | archived |
| `activity` | pushed within `max_inactive_days` (default 730) | unknown | older |

Any rejecting check rejects the repository; otherwise any check needing review sends it to `pending_review`; otherwise it is `eligible`. Unknown metadata always needs review: it is never read as permission. The decision's reason code is the first rejecting check's, else the first one needing review, else `rules_passed`. Repository size is not a selection rule: GitHub's `size` includes git history, so it says little about the code that would be extracted. Size limits are enforced during ingestion instead.

`run_eligibility` evaluates every `discovered` repository and calls `record_eligibility`, which in one transaction writes a `license_assessment` row, moves the repository to its new state, and adds a `state_event` with actor `eligibility`, the policy version as `rule_version`, and every check in `details_json`. Each repository has its own transaction, so an interrupted run keeps the decisions already made.

`record_eligibility` enforces the license gate: it refuses to make a repository eligible unless the decision's license check passed for its current license, and refuses any decision made for a license that has since changed. It only moves repositories out of `discovered`, so decisions from reviewers are never overwritten by the rules.

Allowed transitions so far:

| From | To | By |
|---|---|---|
| (new) | `discovered` | discovery |
| `discovered` | `eligible`, `pending_review`, `rejected` | eligibility rules |
| `eligible` | `pending_review` | discovery, when the license changes |

Manual review, which will move repositories out of `pending_review`, is not implemented yet.

### 5.4 Repository ingestion

- Resolve and record the exact commit SHA before processing.
- Retrieve source into an isolated working directory.
- Make ingestion idempotent for a repository revision.
- Support retries with bounded backoff.
- Record clone/download duration, bytes, and outcome.
- Enforce repository size, file count, and time limits.

**Security boundary:** repository contents are untrusted data. Never execute scripts, tests, build tools, package hooks, or binaries from ingested repositories. Avoid loading repository configuration into trusted application processes.

### 5.5 File extraction and classification

Enumerate files without following unsafe links outside the repository boundary. Classify files into categories such as:
- source code
- tests
- documentation
- configuration
- generated or vendored code
- binary or unsupported content

Use extension, path, size, and content heuristics. Keep classification decisions observable and configurable. Exclude generated/vendor content by default, with explicit overrides where justified.

### 5.6 Syntax-aware parsing

Use Tree-sitter for supported languages. Parsing should produce structured metadata rather than only text fragments:
- language and parser version
- node or construct type
- source range
- enclosing symbol or scope when available
- imports and references when available
- parse status and error indicators

Preserve the original file and revision provenance. A parse failure should be recorded, not silently treated as valid structured output.

### 5.7 Cleaning and normalization

- Decode text with explicit encoding fallback rules.
- Normalize line endings and apply a documented whitespace policy.
- Remove binary, oversized, generated, and irrelevant files.
- Detect and exclude secrets and credentials.
- Apply configurable minimum/maximum sample lengths.
- Detect exact duplicates and near-duplicates where appropriate.
- Preserve enough context for samples to remain meaningful.

Do not remove comments or documentation indiscriminately: they can contain useful semantic context. Cleaning rules must be versioned and testable.

### 5.8 Data quality assessment

Potential metrics:
- parse success rate
- empty/whitespace sample rate
- duplicate rate
- file and sample size distribution
- language distribution
- comment/documentation coverage
- test/source ratio
- secret scan findings
- provenance completeness
- license-policy eligibility coverage

Quality thresholds should be configurable by language and sample type. Keep metric values and rejection reasons in processing reports.

### 5.9 Dataset transformation

Define sample schemas explicitly before implementation. Initial candidate sample types:
- raw file or bounded source segment
- syntax-aware function/class sample
- contextual sample containing a symbol and selected surrounding context

Instruction-style examples, if ever introduced, require a separate transformation strategy and quality controls. Raw repository content does not inherently contain instruction/response pairs.

### 5.10 JSONL generation

Each output line must be one valid JSON object encoded as UTF-8. Serialization should be deterministic for the same inputs and configuration.

A conceptual record may include:
- `sample_id`
- `content`
- `language`
- `sample_type`
- `source.repository`
- `source.commit_sha`
- `source.path`
- `source.license`
- `processing.parser_version`
- `processing.pipeline_version`

The final schema will be versioned and validated. Do not include secrets or unnecessary personal data in records.

### 5.11 Dataset splitting

Split by repository, or by repository family when forks and closely related repositories are identified. Do not randomly split individual samples from the same repository across train/validation/test: this can cause substantial data leakage.

Persist split assignments and random seed/configuration in the release manifest.

### 5.12 Validation and manifests

A dataset release should include:
- schema version
- pipeline version
- creation timestamp
- source repository/revision inventory
- license-policy summary
- language and sample-type counts
- split configuration
- quality metrics
- validation results
- checksums for output files

Validation should fail the release when mandatory invariants are violated.

## 6. Storage layout

A logical Bronze/Silver/Gold layout is recommended:

- **Bronze:** immutable repository snapshots and raw extraction metadata.
- **Silver:** classified, parsed, normalized, and quality-assessed intermediate records.
- **Gold:** validated, versioned JSONL dataset releases and manifests.

Local filesystem storage is sufficient initially. Storage interfaces should allow future object-storage integration. Large source datasets and cloned repositories should not be committed to this Git repository.

### 6.1 Data zones and artifact lifecycle

```mermaid
flowchart LR
    subgraph Bronze["Bronze — immutable inputs"]
        B1["Repository snapshot"]
        B2["Commit SHA & source metadata"]
        B3["Raw extraction inventory"]
    end
    subgraph Silver["Silver — processed records"]
        S1["Classified files"]
        S2["Parsed syntax records"]
        S3["Normalized samples"]
        S4["Quality annotations"]
    end
    subgraph Gold["Gold — published dataset"]
        G1["Versioned JSONL"]
        G2["Repository-level splits"]
        G3["Manifest & checksums"]
    end
    Bronze --> Silver --> Gold
```

The zones are logical boundaries, not necessarily separate storage products. Each transition should produce versioned outputs and retain links to the originating repository revision.

## 7. Orchestration and observability

Start with explicit Python stage functions and a simple command-line interface. Introduce a workflow orchestrator only when scheduling, concurrency, and recovery complexity justify it.

Record structured logs and per-stage metrics:
- run and repository identifiers
- stage and status
- elapsed time
- processed/rejected counts
- retry count
- failure category
- output artifact references

Errors should be actionable and distinguish permanent validation failures from transient infrastructure failures.

## 8. Configuration and secrets

Use typed, validated configuration with environment-variable support. Keep safe defaults in configuration files and secrets outside version control. GitHub tokens must be provided through environment variables or a secret manager.

The pipeline should respect GitHub API rate limits and avoid unnecessarily broad permissions.

## 9. Testing strategy

- Unit tests for query construction, filters, classification, normalization, schemas, and deterministic serialization.
- Contract tests for stage inputs and outputs.
- Integration tests using small, controlled fixtures.
- API tests with mocked GitHub responses.
- Security tests for path traversal, symlinks, secret detection, and untrusted content handling.
- End-to-end tests over a tiny fixture dataset.

Tests must not depend on executing code from arbitrary repositories.

## 10. Initial technology choices

| Concern | Initial direction |
|---|---|
| Language | Python 3.11+ |
| GitHub metadata | GitHub REST API |
| Registry | SQLite, behind an abstraction |
| Parsing | Tree-sitter |
| Serialization | JSONL |
| Validation | Typed schemas and automated checks |
| Testing | pytest |
| Local artifacts | Filesystem with Bronze/Silver/Gold conventions |

These are initial architectural choices and may be refined as implementation requirements become concrete.

## 11. Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Unclear or incompatible licenses | Explicit license assessment and eligibility gate |
| Malicious repository content | Never execute ingested code; isolate file processing |
| API rate limits | Rate-limit awareness, bounded retries, caching |
| Dataset leakage | Split by repository/repository family |
| Duplicate or low-quality samples | Deduplication and measurable quality gates |
| Lost provenance | Immutable commit SHA and source metadata on every sample |
| Unreproducible outputs | Versioned configuration, schemas, and manifests |
| Excessive storage/compute | Size limits, incremental processing, retention policies |

## 12. Delivery strategy

Implementation proceeds in phases, beginning with project foundation and then adding one independently testable pipeline capability at a time. See [ROADMAP.md](ROADMAP.md).
