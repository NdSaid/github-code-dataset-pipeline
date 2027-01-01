# Rust Dataset Plan

**Status:** proposal, not yet agreed. Written on 2027-01-01 against `main` at `0ceeed0`, with PR #5 (eligibility rules) still open. The numbers are measurements from that day, taken from the GitHub and crates.io APIs, and they change over time. Revised after a fact-check review on 2027-01-01.

## 1. Goal

The first dataset is **Rust**. After that come **ecosystem subsets**: Rust × Tokio, Rust × Trunk, Rust × backend, and more later.

A subset is defined by what a project depends on and how it is built, not by its language. So a subset is a **view over one shared collection**, not a separate pipeline:

- every repository revision is ingested once, parsed once, tagged once per tag-policy version, and assigned to one split;
- exporting a subset filters those tagged samples.

Adding a subset then means adding a tag definition and running an export. Nothing is discovered or ingested again.

## 2. Principles this adds to the design

These add to the principles in [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md).

1. **Read manifests as data, never through Cargo.** Parse `Cargo.toml` and `Cargo.lock` with the standard library's `tomllib` (Python 3.11+, no new dependency). Never run `cargo`, not even `cargo metadata`: it resolves dependencies, can reach the network, and executes programs named in repository configuration (`build.rustc-wrapper` in `.cargo/config.toml`, tested with cargo 1.100; through rustup, a `rust-toolchain.toml` with an absolute `path`). It does not run build scripts. `build.rs` files and proc-macro crates may become samples, but nothing in them is ever executed.
   - Cargo 1.94 and later accepts TOML 1.1 in manifests, and `tomllib` in Python 3.11–3.14 does not (a multi-line inline table with a trailing comma fails), so some valid manifests will not parse.
   - A manifest that fails to parse is recorded as `manifest_unparsed`, never as "no dependency".
   - Size limits apply before parsing, and `RecursionError` is caught.
2. **Tags describe a revision, not a repository.** Dependencies change from one commit to the next. A tag is recorded against the pinned commit SHA it was computed from.
3. **Versions are part of the data.** APIs change across versions: Tokio 0.x vs 1.x, axum before 0.7 vs after, Leptos before 0.7 vs after. Each sample carries the resolved versions of the crates that define its subsets.
4. **One split for all subsets.** Each repository family (§7) is assigned to train, validation or test, and every subset inherits that assignment. So, within a release, the same sample cannot be in two splits. Code in families that were never linked can still leak until near-duplicate detection exists and removes it (§7).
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

These ranges are inclusive, so neighbouring ranges share their boundary value. That is why the five star-range rows add up to 28,117 rather than 27,725. Slices must not overlap: `50..59`, `60..99`, and so on.

**Proposal:**
- Split by star range, then by `pushed` date range, halving a slice until it holds fewer than 1,000 results. Then page through each slice.
- Record each slice as its own discovery run. `build_search_query` only emits `>=`, so the slicing step must add range qualifiers, and a crawl ID in `config_json` that groups one crawl's runs. The runs together record coverage.
- A crawl is complete within a run only if every slice holds under 1,000 results and is read to the end, with results deduplicated by repository ID.
- Use `sort=stars`. The search API sorts only by `stars`, `forks`, `help-wanted-issues` or `updated` (best match is the default), and none of these is stable. Stars move least between pages. The current `sort=updated` (in `client.py`) is the worst choice: a repository pushed during the crawl jumps to page 1 and is skipped.
- Reproducibility comes from the recorded `discovery_result` rows. A re-run is a new snapshot.

Budget: authenticated search allows 30 requests per minute. Reading 27,725 results at 100 per page takes about 280 page requests, plus one count request per slice, which is roughly 10 to 15 minutes at the limit. The client's existing rate-limit handling already covers this.

### 3.2 crates.io as a second source

crates.io publishes a daily database dump (`https://static.crates.io/db-dump.tar.gz`, about 2.9 GB on 2027-01-01). It holds every crate and version, with the version's SPDX `license` expression, its dependencies, and the crate's `repository` URL. crates.io's data-access policy asks API clients to make at most 1 request per second and to send an identifying user agent, and it points to the dump for bulk use.

`db-dump.zip` has the same contents as the tarball and supports HTTP range requests for single files. The needed tables are still most of the size (compressed: `versions.csv` about 1.39 GB, `crates.csv` 0.64 GB, `dependencies.csv` 0.53 GB, about 2.56 of 2.89 GB), so importing only those tables saves little. The personal-data tables (`users`, `oauth_github`, `crate_owners`) are not imported ([TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md) §5.10).

The dump helps answer "which crates depend on Tokio?". The reverse-dependency endpoint reports 95,149 for `tokio`, 12,791 for `axum`, 1,867 for `actix-web`, 723 for `leptos` and 339 for `yew`. These totals count dependent crates, by each dependent's current default version, including dev-, build- and optional dependencies and any version requirement. For example, `tokio`'s top dependent, `futures-util`, has only a dev-dependency on `^0.1.11`. The dump's cache table for these counts is private, so rebuild them by joining `dependencies` to `default_versions`. A crates.io dependency is therefore a candidate signal, not a subset tag.

The dump only covers published crates, which are mostly libraries. Applications, backend services and Trunk frontends are usually not published, so GitHub search (§3.1, plus topic searches such as `topic:axum` and `topic:yew`) is still needed for them. The two sources meet in the registry through the repository URL, resolved to GitHub's numeric repository ID:

- `repository` fields are publisher-supplied and unverified. Prefer `versions.repository` over `crates.repository`.
- Resolving URLs to IDs costs one core request per distinct URL, unless GraphQL batching is used.
- The dump has no commit SHA. The `.crate` file's `.cargo_vcs_info.json` carries `git.sha1`, and static.crates.io downloads are not rate-limited the way the API is.

## 4. License evidence for Rust

GitHub reports one license where Rust crates usually declare an SPDX expression:

| Repository | GitHub `spdx_id` | The member crate's `Cargo.toml` `license` |
|---|---|---|
| ripgrep, memchr, walkdir, aho-corasick, byteorder | `Unlicense` | `Unlicense OR MIT` |
| regex, serde | `Apache-2.0` | `MIT OR Apache-2.0` |
| rustls | `NOASSERTION` | `Apache-2.0 OR ISC OR MIT` |
| ring | `NOASSERTION` | `Apache-2.0 AND ISC` |
| meilisearch | `NOASSERTION` | `MIT` |

rustls and serde have virtual workspace roots, so the license is the member crate's. meilisearch's comes through `[workspace.package]`.

**Proposal:**
- Read license evidence before the eligibility decision (step R4 in §9).
- Record every source: the `license` field of `Cargo.toml` at the pinned commit, the license expression in the crates.io dump for the matching version, and GitHub's `spdx_id`. A disagreement goes to `needs_review`, except when GitHub reports `NOASSERTION` or picks one side of an `OR`.
- The dump's license is the same publisher declaration as `Cargo.toml` at publish time, so it is not independent evidence. `Cargo.toml` is a declaration; the LICENSE file is the grant. Per-file headers and `third_party/` directories (ring has one) can differ.
- For workspaces, resolve `license.workspace = true` against `[workspace.package]` in the root manifest. Record a crate that declares `license-file` instead of `license` as `needs_review`.
- Evaluate the expression instead of matching one identifier:
  - `A OR B` passes if either side is allowed;
  - `A AND B` passes only if both sides are;
  - a `WITH` exception goes to review unless it is explicitly listed;
  - the deprecated `/` separator is handled, and `AND` binds before `OR`.
- Store the expression, its source and the commit SHA in `license_assessment.evidence_json`.
- A workspace whose member crates have different licenses is decided member by member. Samples keep the license of the crate they come from.

Which licenses are allowed stays a maintainer decision (D1 in §10).

## 5. Subset tags

Subset definitions live in a **versioned tag policy**. It is data, in the same way as `EligibilityPolicy`, and changing it means a new version and re-tagging, not re-ingesting.

| Subset | Revision-level rule | File-level rule |
|---|---|---|
| Rust × Tokio | any workspace member depends on `tokio` (see below) | the file uses `tokio::…` paths or `#[tokio::main]` / `#[tokio::test]` |
| Rust × Trunk | strong signals: any Trunk config file (`Trunk.toml`, `.trunk.toml`, `Trunk.yaml`, `.trunk.yaml`, `Trunk.json`, `.trunk.json`), `[package.metadata.trunk]` in `Cargo.toml`, or `data-trunk` in an `index.html`. Weak signal: `trunk build` / `trunk serve` in CI or in the README. Usually together with a frontend crate (yew, leptos, dioxus, sycamore) | the file belongs to the crate Trunk builds: the one named by `href` in the `data-trunk rel="rust"` link, else the one whose `Cargo.toml` is next to `index.html` |
| Rust × backend | any crate from a versioned list, such as axum, actix-web, rocket, warp, poem, salvo, tonic, or sqlx/diesel/sea-orm used together with one of them | the file uses one of those crates |

Trunk is a build tool, not a Cargo dependency, so it is detected mainly from its files. It can appear in `Cargo.toml` through `[package.metadata.trunk]`.

**Tokio revision rule.** It covers:
- `[dependencies]`, `[dev-dependencies]` and `[build-dependencies]`;
- `[target.'cfg(..)'.dependencies]`;
- `tokio.workspace = true`, through `[workspace.dependencies]`;
- renamed dependencies (`package = "tokio"`), where the file-level rule uses the local name;
- `optional = true` dependencies behind a feature.

The tag evidence records the dependency kind, so an export can exclude dev-only use. By default, samples that use Tokio only through dev-dependencies are excluded from the runtime code of Rust × Tokio, but kept as test code.

**Features and `cfg` gates.** Record the Cargo features and `cfg` gates that enable a crate, such as `cfg(feature = "tokio")` for Tokio and `cfg(target_arch = "wasm32")` for Trunk.

**Versions:** take resolved versions from `Cargo.lock` when it is committed. A lockfile can hold several `tokio` versions, so take the version from the member's own lock entry. Otherwise record the requirement from `Cargo.toml` and mark the version as unresolved. The version tag is the left-most non-zero component, which is Cargo's compatibility rule, so `0.0.3` is its own line.

**File-level tags** need the import extraction of Phase 5 (Tree-sitter). Until then, a subset export can fall back to revision-level tags only, and must say so in its manifest. File-level tags are stored with the sample records (Phases 5 and 7), not in the registry.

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
- **Samples:** functions, `impl` blocks, traits and modules, each with its crate name, edition (`edition` in `Cargo.toml`, where `edition.workspace = true` is resolved like `license`) and feature context where it is known.

## 7. Splits and repository families

- **Families** group repositories that share code. A family contains:
  - forks of one another (GitHub's `parent`/`source`). Search results carry only `is_fork`, and search excludes forks by default, so getting fork links costs a call per repository;
  - repositories that publish the same crate name. This means a crates.io crate whose repository URL matches, never a manifest `name` such as `app`.
- **Assignment:** a deterministic hash of the family's stable ID, computed once and stored. Every subset reuses it.
- **Families grow**, so family membership is versioned and each release pins its split assignment. When families merge, the assignment of the merged family and the list of moved repositories are recorded in the next release manifest. The merge rule is a maintainer decision (D7).
- **Near-duplicates:** near-duplicate files found across families, such as vendored copies of popular crates, are removed instead of merging the families. The first release's split step ships without near-duplicate links; the removal is its own step (R9).
- **Consequence:** a subset's test set is the part of the shared test set that carries its tag. Subset sizes follow from the shared split; they are not balanced independently.

## 8. Registry changes

- **License eligibility is a legal property**, so it is the same for every subset.
- **License evidence gets its own table.** R4 adds an append-only `license_evidence` table with `repository_id`, `source` (`cargo_toml`, `crates_io_dump` or `github`), `commit_sha` (null for the dump and GitHub), `crate_name` (nullable), `expression`, `fetched_at` and `details_json`. It has no decision column: decisions stay in `license_assessment`. Eligibility reads the latest evidence per source and crate, so every member of a workspace keeps its own license (see the mixed-workspace rule below).
- **Per-crate decisions need a new table.** Today `license_assessment` is keyed only by `repository_id`, and there is one `repository.state` column. Per-crate decisions and per-SHA confirmation need a table keyed by `(revision, crate, policy_version)`. That means a new `SCHEMA_VERSION` (2 or later; it is 1 today) and a migration.
- **Mixed-license workspaces:** `repository.state` is `eligible` if at least one member crate is allowed. Samples are then filtered by their crate's license.
- **Subset membership is a tag, not a state.** It goes in a new `revision_tag` table keyed by `(revision, tag_policy_version, tag)`, with the evidence (manifest path, dependency, dependency kind, version). Several members can supply evidence for one tag, so the evidence is stored as a list.
- **Evidence:** license evidence records its source, the expression and the commit (§4). This builds on the fixes requested in the PR #5 review: the policy fingerprint, the evaluation time, and the run ID.

## 9. Delivery order

Each step is one PR and leaves the repository testable, as [ROADMAP.md](ROADMAP.md) requires.

| # | Step | Roadmap phase | Depends on |
|---|---|---|---|
| R1 | Address the PR #5 review: the gate re-evaluates the stored repository, policy fingerprint, evidence fields | 3 | — |
| R2 | Split searches into slices, with coverage recorded (§3.1) | 2 | — |
| R3 | Import the crates.io dump: crates, versions, default versions, dependencies, licenses, repository URLs (§3.2) | 2 | — |
| R4 | License evidence before eligibility: root and member `Cargo.toml` at a pinned SHA, and dump licenses; adds `license_evidence` (§4, §8) | 3 | R3 |
| R5 | SPDX expression evaluation for `Cargo.toml` and crates.io license strings (§4) | 3 | R1, R3, R4 |
| R6 | Ingestion at a pinned SHA through the repository tarball endpoint, with safe extraction and size limits; creates `repository_revision` | 4 | R1 |
| R7 | Manifest parsing at the pinned SHA: workspace members, per-crate license decisions (§8), dependencies, lockfile versions; revision tags (§5) | 4 | R5, R6 |
| R8 | tree-sitter-rust extraction, classification (§6) and file-level imports | 5 | R6 |
| R9 | Secret scan, and exact and near-duplicate removal | 6 | R8 |
| R10 | Families and split assignment, without near-duplicate links (§7) | 7 | R3, R7 |
| R11 | First subset export: **Rust × Tokio**, the largest and clearest subset | 7 | R7, R8, R9, R10 |

R2 can run in parallel with R1. Several steps bump the schema (the dump import, license evidence, ingestion and manifest parsing), so their migrations are done in sequence, not in parallel. Backend and Trunk follow R11 as new tag-policy versions, with no new stages.

**License evidence before eligibility (R4).** The PR #5 rules reject `Unlicense` at discovery and send `NOASSERTION` to `pending_review`. Only `eligible` repositories are ingested, so `Cargo.toml` evidence read at ingestion would never reach them. R4 fetches the root and member `Cargo.toml` files through the contents API at a pinned SHA (about 1–3 core requests per repository), and/or takes the dump's `versions.license` where the repository URL matches. meilisearch's crates.io entry is a `0.0.0` placeholder with `repository = null`, so only its manifest helps.

**SPDX evaluation (R5).** It depends on R1, which introduces the policy fingerprint: R5 changes the license rule, so it must change the fingerprint, and the D2 re-evaluation below compares fingerprints. If D2 is accepted, R5 also re-evaluates repositories whose latest state event has actor `eligibility` and a policy fingerprint different from the current one. Reviewer decisions are never re-evaluated.

**Ingestion (R6).**
- GitHub's tarballs come from `git archive`, so `export-ignore` files are missing and submodule contents are not included. This is documented behaviour, not tested here.
- The archive's bytes may change, and only the extracted contents are stable, so record checksums of the files, not of the `.tar.gz`.
- Extract with `tarfile`'s `filter="data"`. It needs Python 3.11.4 or later and the project's floor is 3.11, so require 3.11.4 or guard it.

**Secret scan and duplicate removal (R9).** It runs before the first subset export. [SECURITY.md](../SECURITY.md) requires it: "Scan candidate content for secrets and exclude findings from dataset output."

## 10. Decisions for the maintainer

Each decision comes with a recommendation. None has been taken.

- **D1. License allowlist for Rust.**
  - *Recommendation:* keep the current list and evaluate SPDX expressions (§4). Evaluating expressions admits `Unlicense OR MIT` crates, such as ripgrep, only once manifest or dump evidence is read before the decision (R4), and once decisions made by the rules are re-evaluated (D2). So D1 depends on D2.
  - Whether to allow `Unlicense`, `MPL-2.0`, `Zlib`, `CC0-1.0`, `0BSD` or `BSL-1.0` on their own is a legal call.
- **D2. An unlisted license: reject or review?**
  - *Recommendation:* reject, but re-evaluate every decision made by the rules (not by a reviewer) whenever the policy version changes, so that a rejection is not permanent.
- **D3. Archived and inactive repositories.** Among the 27,725 Rust repositories with 50 or more stars, 1,765 are archived (for example `rust-lang/cfg-if`) and 6,471 were last pushed more than 730 days ago; 7,134 are in at least one group.
  - *Recommendation:* turn both into recorded signals instead of rejections, and cut at export time if needed. A finished crate is often good training data.
- **D4. Language.**
  - *Recommendation:* make `language` required in discovery, and add a language rule to eligibility, with unknown going to review. Topic searches bring in other languages (`topic:axum`: 4,215 repositories, 3,429 of them Rust).
- **D5. Where license evidence is checked.**
  - *Recommendation:* treat `eligible` after discovery as provisional, and confirm it against `Cargo.toml` at the pinned SHA after ingestion, during manifest parsing (R7). Search metadata describes HEAD on the day of the search.
- **D6. First subset.**
  - *Recommendation:* Rust × Tokio, because a `Cargo.toml` dependency identifies it without ambiguity, and crates.io dependencies supply candidates (§3.2).
  - Rust × backend needs its crate list agreed first. Rust × Trunk's population is unmeasured. Topic tags undercount it (`topic:trunk` with `language:rust`: 46, including false positives such as trunk-based development), and code search finds about 5,200 `Trunk.toml` files and 9,800 `index.html` files with `data-trunk`, counted with no star filter.
- **D7. Merge rule for families.** When two families that hold different splits merge, which split does the merged family get (§7)?
  - *Recommendation:* when a test or validation family merges with a training family, the merged family takes the held-out split (test, then validation), so a published held-out set never loses repositories to training. The training repositories that move are listed in the release manifest.
- **D8. Republishing dump data.** The dump states no license of its own, so whether dump-derived fields may be republished in release manifests is undecided.
  - *Recommendation:* until the terms are clear, release manifests republish only crate names, versions and license expressions (the same facts visible on crates.io), plus the dump's date and checksum. They do not redistribute dump tables.

## 11. Risks

| Risk | Mitigation |
|---|---|
| The API budget: 5,000 core requests per hour when authenticated. Ingestion takes about 2 core requests per repository, roughly 11 hours for about 27.7k repositories | Ingest in batches, resumably. One tarball gives the manifests at a pinned SHA with no extra requests per file (but see R6 on what it omits). |
| Extra core requests: license evidence (R4, about 1–3 per repository) and resolving crate repository URLs to IDs (one per distinct URL) | Batch URL resolution through GraphQL. |
| The crates.io dump's size (about 2.9 GB, and the needed tables are most of it) and format changes | Record the dump's date and checksum as evidence. |
| Vendored and copied crates inflating subsets | Family grouping (§7) and near-duplicate removal (R9). |
| Old APIs mixed with current ones | Version tags (§5). Exports can filter by version. |
| `Cargo.lock` missing, common in libraries | Versions are recorded as unresolved requirements, and the export states how many are unresolved. |
