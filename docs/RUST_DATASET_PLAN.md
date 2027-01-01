# Rust Dataset Plan

**Status:** proposal, not yet agreed. Written on 2027-01-01 against `main` at `0ceeed0`, with PR #5 (eligibility rules) still open. The numbers are measurements from that day, taken from the GitHub and crates.io APIs, and they change over time.

## 1. Goal

The first dataset is **Rust**. After that come **ecosystem subsets**: Rust × Tokio, Rust × Trunk, Rust × backend, and more later.

A subset is defined by what a project depends on and how it is built, not by its language. So a subset is a **view over one shared collection**, not a separate pipeline:

- every repository revision is ingested once, parsed once, tagged once, and assigned to one split;
- exporting a subset filters those tagged samples.

Adding a subset then means adding a tag definition and running an export. Nothing is discovered or ingested again.

## 2. Principles this adds to the design

These add to the principles in [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md).

1. **Read manifests as data, never through Cargo.** Parse `Cargo.toml` and `Cargo.lock` with the standard library's `tomllib` (Python 3.11+, no new dependency). Never run `cargo`, not even `cargo metadata`: it resolves dependencies, can reach the network, and treats repository configuration (`.cargo/config.toml`) as trusted. `build.rs` files and proc-macro crates may become samples, but nothing in them is ever executed.
2. **Tags describe a revision, not a repository.** Dependencies change from one commit to the next. A tag is recorded against the pinned commit SHA it was computed from.
3. **Versions are part of the data.** APIs change across versions: Tokio 0.x vs 1.x, axum before 0.7 vs after, Leptos before 0.7 vs after. Each sample carries the resolved versions of the crates that define its subsets.
4. **One split for all subsets.** Each repository family (§7) is assigned to train, validation or test once. Every subset inherits that assignment, so the same code cannot be in one subset's training set and another subset's test set.
5. **License evidence comes from the manifest where it exists.** GitHub's single `license.spdx_id` cannot express the SPDX expressions most Rust crates declare (§4).

## 3. Finding repositories

### 3.1 Split GitHub searches into slices

GitHub search returns at most 1,000 results per query: asking for page 11 gives HTTP 422. `language:rust stars:>=50` matches 27,725 repositories, and the current client fetches 300 per run (3 pages of 100).

| Slice | Repositories |
|---|---|
| `stars:50..60` | 3,427 |
| `stars:60..100` | 7,240 |
| `stars:100..300` | 9,627 |
| `stars:300..1000` | 5,066 |
| `stars:>=1000` | 2,757 |
| `stars:50..52 pushed:2026-01-01..2026-12-31` | 555 |

These ranges are inclusive, so neighbouring ranges share their boundary value. That is why the rows add up to 28,117 rather than 27,725. Slices must not overlap: `50..59`, `60..99`, and so on.

**Proposal:**
- Split by star range, then by `pushed` date range, halving a slice until it holds fewer than 1,000 results. Then page through each slice.
- Record each slice as its own discovery run, so the runs together record coverage.
- Sort by something stable instead of `updated`, so that running the same slices again returns the same set.

Budget: authenticated search allows 30 requests per minute. Reading 27,725 results at 100 per page takes about 280 page requests, plus one count request per slice, which is roughly 10 to 15 minutes at the limit. The client's existing rate-limit handling already covers this.

### 3.2 crates.io as a second source

crates.io publishes a daily database dump (`https://static.crates.io/db-dump.tar.gz`, about 2.9 GB on 2027-01-01). It holds every crate and version, with the version's SPDX `license` expression, its dependencies, and the crate's `repository` URL. crates.io's data-access policy asks API clients to make at most 1 request per second and to send an identifying user agent, and it points to the dump for bulk use.

The dump answers "which crates depend on Tokio?" directly. For example, the reverse-dependency endpoint reports 95,149 for `tokio`, 12,791 for `axum`, 1,867 for `actix-web`, 723 for `leptos` and 339 for `yew`.

The dump only covers published crates, which are mostly libraries. Applications, backend services and Trunk frontends are usually not published, so GitHub search (§3.1, plus topic searches such as `topic:axum` and `topic:yew`) is still needed for them. The two sources meet in the registry through the repository URL, resolved to GitHub's numeric repository ID.

## 4. License evidence for Rust

GitHub reports one license where Rust crates usually declare an SPDX expression:

| Repository | GitHub `spdx_id` | `Cargo.toml` `license` |
|---|---|---|
| ripgrep, memchr, walkdir, aho-corasick, byteorder | `Unlicense` | `Unlicense OR MIT` |
| regex, serde | `Apache-2.0` | `MIT OR Apache-2.0` |
| rustls | `NOASSERTION` | `Apache-2.0 OR ISC OR MIT` |
| ring | `NOASSERTION` | `Apache-2.0 AND ISC` |
| meilisearch | `NOASSERTION` | `MIT` |

**Proposal:**
- Record license evidence from, in order of strength:
  1. the `license` field of `Cargo.toml` at the pinned commit;
  2. the license expression in the crates.io dump for the matching version;
  3. GitHub's `spdx_id`.
- For workspaces, resolve `license.workspace = true` against `[workspace.package]` in the root manifest. Record a crate that declares `license-file` instead of `license` as `needs_review`.
- Evaluate the expression instead of matching one identifier:
  - `A OR B` passes if either side is allowed;
  - `A AND B` passes only if both sides are;
  - a `WITH` exception goes to review unless it is explicitly listed.
- Store the expression, its source and the commit SHA in `license_assessment.evidence_json`.
- A workspace whose member crates have different licenses is decided member by member. Samples keep the license of the crate they come from.

Which licenses are allowed stays a maintainer decision (D1 in §10).

## 5. Subset tags

Subset definitions live in a **versioned tag policy**. It is data, in the same way as `EligibilityPolicy`, and changing it means a new version and re-tagging, not re-ingesting.

| Subset | Revision-level rule | File-level rule |
|---|---|---|
| Rust × Tokio | `tokio` in `[dependencies]` of any workspace member | the file uses `tokio::…` paths or `#[tokio::main]` / `#[tokio::test]` |
| Rust × Trunk | a `Trunk.toml`, or an `index.html` containing `data-trunk` links; usually together with a frontend crate (yew, leptos, dioxus, sycamore) | the file belongs to the crate Trunk builds |
| Rust × backend | any crate from a versioned list, such as axum, actix-web, rocket, warp, poem, salvo, tonic, or sqlx/diesel/sea-orm used together with one of them | the file uses one of those crates |

Trunk is a build tool, not a Cargo dependency, so it never appears in `Cargo.toml`. It can only be detected from its files.

**Versions:** take resolved versions from `Cargo.lock` when it is committed. Otherwise record the requirement from `Cargo.toml` and mark the version as unresolved. Tag the major version for crates at 1.0 or later, and the minor version for 0.x crates, because Cargo treats a 0.x minor change as breaking.

**File-level tags** need the import extraction of Phase 5 (Tree-sitter). Until then, a subset export can fall back to revision-level tags only, and must say so in its manifest.

## 6. Rust-specific extraction rules (Phase 5)

- **Language:** [tree-sitter-rust](https://github.com/tree-sitter/tree-sitter-rust) is Phase 5's first target language.
- **Excluded by default:**
  - `target/` and `vendor/`;
  - files marked `@generated` or "automatically generated";
  - code produced by bindgen or prost/tonic-build output that is checked in;
  - very large `include!` data files.
- **Classified, not dropped:**
  - `tests/` and inline `#[cfg(test)]` modules are *test* code;
  - `examples/` and `benches/` are kept and tagged, because examples are some of the most idiomatic code in the ecosystem;
  - doc comments with code blocks (`///` and `//!`) are kept as documentation that contains code.
- **Samples:** functions, `impl` blocks, traits and modules, each with its crate name, edition (`edition` in `Cargo.toml`) and feature context where it is known.

## 7. Splits and repository families

- **Families** group repositories that share code. A family contains:
  - forks of one another (GitHub's `parent`/`source`);
  - repositories that publish the same crate name;
  - repositories that near-duplicate detection links together (Phase 6). Vendored copies of popular crates are the main case.
- **Assignment:** a deterministic hash of the family's stable ID, computed once and stored. Every subset reuses it.
- **Consequence:** a subset's test set is the part of the shared test set that carries its tag. Subset sizes follow from the shared split; they are not balanced independently.

## 8. Registry changes

- **License eligibility stays one decision per repository (or crate) and policy version.** It is a legal property, so it is the same for every subset. If a subset ever needs a different license policy, add a decision table keyed by `(repository_id, policy_version)` at that point, not before.
- **Subset membership is a tag, not a state.** It goes in a new `revision_tag` table keyed by `(revision, tag_policy_version, tag)`, with the evidence (manifest path, dependency, version). `repository.state` stays as it is.
- **Evidence:** license evidence records its source, the expression and the commit (§4). This builds on the fixes requested in the PR #5 review: the policy fingerprint, the evaluation time, and the run ID.

## 9. Delivery order

Each step is one PR and leaves the repository testable, as [ROADMAP.md](ROADMAP.md) requires.

| # | Step | Roadmap phase | Depends on |
|---|---|---|---|
| R1 | Address the PR #5 review: the gate re-evaluates the stored repository, policy fingerprint, evidence fields | 3 | — |
| R2 | Split searches into slices, with coverage recorded (§3.1) | 2 | — |
| R3 | SPDX expression evaluation for `Cargo.toml` and crates.io license strings (§4) | 3 | R1 |
| R4 | Import the crates.io dump: crates, versions, licenses, repository URLs (§3.2) | 2 | — |
| R5 | Ingestion at a pinned SHA through the repository tarball endpoint, with safe extraction and size limits | 4 | R1 |
| R6 | Manifest parsing at the pinned SHA: workspace members, licenses, dependencies, lockfile versions; revision tags (§5) | 4 | R3, R5 |
| R7 | tree-sitter-rust extraction, classification (§6) and file-level imports | 5 | R5 |
| R8 | Families and split assignment (§7) | 7 | R4, R6 |
| R9 | First subset export: **Rust × Tokio**, the largest and clearest subset | 7 | R6, R7, R8 |

R2 and R4 can run in parallel with R1. Backend and Trunk follow R9 as new tag-policy versions, with no new stages.

## 10. Decisions for the maintainer

Each decision comes with a recommendation. None has been taken.

- **D1. License allowlist for Rust.**
  - *Recommendation:* keep the current list and evaluate SPDX expressions (§4). That alone admits ripgrep and the other `Unlicense OR MIT` crates.
  - Whether to allow `Unlicense`, `MPL-2.0`, `Zlib`, `CC0-1.0`, `0BSD` or `BSL-1.0` on their own is a legal call.
- **D2. An unlisted license: reject or review?**
  - *Recommendation:* reject, but re-evaluate every decision made by the rules (not by a reviewer) whenever the policy version changes, so that a rejection is not permanent.
- **D3. Archived and inactive repositories.** 1,765 Rust repositories are archived and 6,471 were last pushed more than 730 days ago, including `rust-lang/cfg-if`.
  - *Recommendation:* turn both into recorded signals instead of rejections, and cut at export time if needed. A finished crate is often good training data.
- **D4. Language.**
  - *Recommendation:* make `language` required in discovery, and add a language rule to eligibility, with unknown going to review. Topic searches bring in other languages (`topic:axum`: 4,215 repositories, 3,429 of them Rust).
- **D5. Where license evidence is checked.**
  - *Recommendation:* treat `eligible` after discovery as provisional, and confirm it against `Cargo.toml` at the pinned SHA during ingestion (R6). Search metadata describes HEAD on the day of the search.
- **D6. First subset.**
  - *Recommendation:* Rust × Tokio, because crates.io and `Cargo.toml` both identify it without ambiguity.
  - Rust × backend needs its crate list agreed first. Rust × Trunk has the smallest population (`topic:trunk`: 46 Rust repositories).

## 11. Risks

| Risk | Mitigation |
|---|---|
| The API budget for manifests and tarballs: 5,000 core requests per hour when authenticated | Ingest in batches, resumably. One tarball gives every manifest at a pinned SHA, with no extra requests per file. |
| The crates.io dump's size (about 2.9 GB) and format changes | Import only the tables that are needed. Record the dump's date and checksum as evidence. |
| Vendored and copied crates inflating subsets | Family grouping (§7) and near-duplicate detection (Phase 6). |
| Old APIs mixed with current ones | Version tags (§5). Exports can filter by version. |
| `Cargo.lock` missing, common in libraries | Versions are recorded as unresolved requirements, and the export states how many are unresolved. |
