# Roadmap

The project is delivered incrementally. Each phase should leave the repository in a testable state.

## Phase 1 — Project Foundation
- [x] Establish repository documentation and development conventions.
- [x] Define the target architecture and governance principles.
- [x] Add the minimal Python package and test configuration.
- [x] Add continuous integration and baseline quality checks.
- [x] Confirm the project's license and contribution policy.

## Phase 2 — Repository Discovery
- [x] Define typed discovery configuration.
- [x] Implement GitHub Search API query construction.
- [x] Add pagination, rate-limit handling, and retry behavior.
- [x] Normalize repository metadata.
- [x] Add mocked API tests for the discovery client.

## Phase 3 — Repository Selection and Registry
- [x] Extend repository metadata with selection signals.
- [ ] Define eligibility rules and explainable quality signals.
- [x] Implement SQLite persistence and record discovery runs.
- [ ] Implement lifecycle state transitions with a license gate.
- [ ] Record license evidence and review decisions.
- [ ] Support manual review of candidate repositories.

## Phase 4 — Repository Ingestion
- [ ] Resolve immutable commit SHAs.
- [ ] Implement safe, bounded repository retrieval.
- [ ] Add idempotency, retries, and ingestion metadata.
- [ ] Test untrusted-content and filesystem boundaries.

## Phase 5 — Extraction and Parsing
- [ ] Implement file enumeration and classification.
- [ ] Add Tree-sitter integration for the first target language.
- [ ] Extract syntax-aware samples and structural metadata.
- [ ] Track parser coverage and failures.

## Phase 6 — Cleaning and Quality
- [ ] Implement normalization and generated-file filtering.
- [ ] Add secret detection and duplicate detection.
- [ ] Define quality metrics and configurable thresholds.
- [ ] Produce quality assessment reports.

## Phase 7 — Dataset Transformation and Export
- [ ] Finalize versioned JSONL schemas.
- [ ] Implement deterministic serialization.
- [ ] Add repository-level split assignment.
- [ ] Generate dataset manifests and checksums.
- [ ] Validate release invariants.

## Phase 8 — Operational Hardening
- [ ] Add resumable orchestration and structured observability.
- [ ] Evaluate PostgreSQL and object storage when justified.
- [ ] Add performance benchmarks and resource limits.
- [ ] Document operational procedures and release workflow.

## Scope boundary

Model training, fine-tuning, and model evaluation are not included in this roadmap.
