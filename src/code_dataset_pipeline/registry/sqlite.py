"""SQLite implementation of the repository registry."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.models import Repository, SearchResult
from code_dataset_pipeline.registry.base import RegistryError
from code_dataset_pipeline.registry.eligibility import CheckOutcome, EligibilityDecision
from code_dataset_pipeline.registry.models import (
    DiscoveryRun,
    RegisteredRepository,
    RepositoryState,
    RunStatus,
)
from code_dataset_pipeline.registry.schema import (
    APPLICATION_ID,
    SCHEMA_STATEMENTS,
    SCHEMA_VERSION,
)

DEFAULT_REGISTRY_PATH = "./data/registry.sqlite3"

_LICENSE_DECISIONS = {
    CheckOutcome.PASS: "allowed",
    CheckOutcome.REJECT: "denied",
    CheckOutcome.REVIEW: "needs_review",
}

_UPSERT_REPOSITORY = """
    INSERT INTO repository (
        repository_id, full_name, html_url, description, language, stargazers_count,
        forks_count, updated_at, default_branch, license_spdx_id, size_kb, is_fork,
        is_archived, pushed_at, topics, state, first_seen_at, last_seen_at
    ) VALUES (
        :repository_id, :full_name, :html_url, :description, :language, :stargazers_count,
        :forks_count, :updated_at, :default_branch, :license_spdx_id, :size_kb, :is_fork,
        :is_archived, :pushed_at, :topics, 'discovered', :now, :now
    )
    ON CONFLICT (repository_id) DO UPDATE SET
        full_name = excluded.full_name,
        html_url = excluded.html_url,
        description = excluded.description,
        language = excluded.language,
        stargazers_count = excluded.stargazers_count,
        forks_count = excluded.forks_count,
        updated_at = excluded.updated_at,
        default_branch = excluded.default_branch,
        license_spdx_id = excluded.license_spdx_id,
        size_kb = excluded.size_kb,
        is_fork = excluded.is_fork,
        is_archived = excluded.is_archived,
        pushed_at = excluded.pushed_at,
        topics = excluded.topics,
        last_seen_at = excluded.last_seen_at
"""


def registry_path_from_env() -> Path:
    """Return the path in PIPELINE_REGISTRY_PATH, or the default local path."""
    return Path(os.environ.get("PIPELINE_REGISTRY_PATH") or DEFAULT_REGISTRY_PATH)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SQLiteRegistry:
    """Registry stored in a local SQLite file, created on first use."""

    def __init__(self, path: str | Path, *, clock: Callable[[], datetime] = _utc_now) -> None:
        self._clock = clock
        path = Path(path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Transactions are opened explicitly by _transaction.
            self._connection = sqlite3.connect(path, isolation_level=None)
        except (OSError, sqlite3.Error) as exc:
            raise RegistryError(f"Cannot open registry at {path}: {exc}") from exc
        self._connection.row_factory = sqlite3.Row
        try:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._initialize()
        except sqlite3.Error as exc:
            self.close()
            raise RegistryError(f"Cannot open registry at {path}: {exc}") from exc
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> SQLiteRegistry:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the database connection."""
        self._connection.close()

    def start_run(self, query: str, config: DiscoveryConfig) -> int:
        """Record the start of a search and return its run ID."""
        with self._transaction():
            cursor = self._connection.execute(
                "INSERT INTO discovery_run (query, config_json, status, started_at)"
                " VALUES (?, ?, ?, ?)",
                (query, _to_json(asdict(config)), RunStatus.RUNNING, self._now()),
            )
        run_id = cursor.lastrowid
        assert run_id is not None
        return run_id

    def complete_run(self, run_id: int, result: SearchResult) -> None:
        """Save a run's repositories and mark it completed, atomically."""
        now = self._now()
        with self._transaction():
            self._finish_run(
                run_id,
                RunStatus.COMPLETED,
                now,
                result_count=len(result.repositories),
                incomplete_results=result.incomplete_results,
            )
            for position, repository in enumerate(result.repositories, start=1):
                self._save_repository(repository, run_id, now)
                self._connection.execute(
                    "INSERT INTO discovery_result"
                    " (run_id, repository_id, position, metadata_json) VALUES (?, ?, ?, ?)",
                    (run_id, repository.repository_id, position, _to_json(asdict(repository))),
                )

    def fail_run(self, run_id: int, error: str) -> None:
        """Mark a running search as failed."""
        with self._transaction():
            self._finish_run(run_id, RunStatus.FAILED, self._now(), error=error)

    def record_eligibility(self, decision: EligibilityDecision) -> bool:
        """Apply an eligibility decision to a discovered repository, atomically.

        Records the license evidence and the state change. Returns False, changing nothing,
        if the repository has already left the discovered state. Raises RegistryError if the
        repository is unknown, its license changed since the decision was made, or the
        decision would make it eligible without an allowed license.
        """
        license_check = decision.license_check
        if decision.state is RepositoryState.DISCOVERED:
            raise RegistryError("An eligibility decision cannot keep a repository discovered")
        if decision.state is RepositoryState.ELIGIBLE and (
            license_check.outcome is not CheckOutcome.PASS
            or license_check.value != decision.license_spdx_id
        ):
            raise RegistryError(
                f"Repository {decision.repository_id} cannot become eligible"
                " without an allowed license"
            )
        now = self._now()
        with self._transaction():
            row = self._connection.execute(
                "SELECT state, license_spdx_id FROM repository WHERE repository_id = ?",
                (decision.repository_id,),
            ).fetchone()
            if row is None:
                raise RegistryError(f"Repository {decision.repository_id} is not registered")
            if row["state"] != RepositoryState.DISCOVERED:
                return False
            if row["license_spdx_id"] != decision.license_spdx_id:
                raise RegistryError(
                    f"Repository {decision.repository_id}'s license changed since the decision"
                )
            self._connection.execute(
                "INSERT INTO license_assessment (repository_id, detected_spdx_id, evidence_json,"
                " decision, policy_version, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    decision.repository_id,
                    decision.license_spdx_id,
                    _to_json(
                        {
                            "source": "github_search_metadata",
                            "reason_code": license_check.reason_code,
                        }
                    ),
                    _LICENSE_DECISIONS[license_check.outcome],
                    decision.policy_version,
                    now,
                ),
            )
            self._connection.execute(
                "UPDATE repository SET state = ? WHERE repository_id = ?",
                (decision.state, decision.repository_id),
            )
            self._add_state_event(
                decision.repository_id,
                RepositoryState.DISCOVERED,
                decision.state,
                decision.reason_code,
                {"checks": [asdict(check) for check in decision.checks]},
                now,
                actor="eligibility",
                rule_version=decision.policy_version,
            )
        return True

    def get_run(self, run_id: int) -> DiscoveryRun | None:
        """Return a run, or None if it does not exist."""
        row = self._connection.execute(
            "SELECT * FROM discovery_run WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        return DiscoveryRun(
            run_id=row["run_id"],
            query=row["query"],
            config_json=row["config_json"],
            status=RunStatus(row["status"]),
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            result_count=row["result_count"],
            incomplete_results=_to_bool(row["incomplete_results"]),
            error=row["error"],
        )

    def get_repository(self, repository_id: int) -> RegisteredRepository | None:
        """Return a repository, or None if it is not registered."""
        row = self._connection.execute(
            "SELECT * FROM repository WHERE repository_id = ?", (repository_id,)
        ).fetchone()
        return None if row is None else _to_registered_repository(row)

    def list_repositories(self, state: RepositoryState | None = None) -> list[RegisteredRepository]:
        """Return repositories ordered by ID, optionally limited to one state."""
        rows = self._connection.execute(
            "SELECT * FROM repository WHERE ?1 IS NULL OR state = ?1 ORDER BY repository_id",
            (state,),
        )
        return [_to_registered_repository(row) for row in rows]

    def _initialize(self) -> None:
        with self._transaction():
            application_id = self._connection.execute("PRAGMA application_id").fetchone()[0]
            version = self._connection.execute("PRAGMA user_version").fetchone()[0]
            if application_id == APPLICATION_ID:
                if version != SCHEMA_VERSION:
                    raise RegistryError(
                        f"Registry uses schema version {version}, expected {SCHEMA_VERSION}"
                    )
                return
            has_tables = self._connection.execute("SELECT 1 FROM sqlite_master").fetchone()
            if application_id != 0 or version != 0 or has_tables:
                raise RegistryError("Database belongs to something else and is not a registry")
            for statement in SCHEMA_STATEMENTS:
                self._connection.execute(statement)
            self._connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            self._connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._connection.execute("COMMIT")
        except BaseException:
            if self._connection.in_transaction:
                self._connection.execute("ROLLBACK")
            raise

    def _now(self) -> str:
        return self._clock().astimezone(UTC).isoformat(timespec="seconds")

    def _finish_run(
        self,
        run_id: int,
        status: RunStatus,
        now: str,
        *,
        result_count: int | None = None,
        incomplete_results: bool | None = None,
        error: str | None = None,
    ) -> None:
        cursor = self._connection.execute(
            "UPDATE discovery_run SET status = ?, finished_at = ?, result_count = ?,"
            " incomplete_results = ?, error = ? WHERE run_id = ? AND status = ?",
            (status, now, result_count, incomplete_results, error, run_id, RunStatus.RUNNING),
        )
        if cursor.rowcount != 1:
            raise RegistryError(f"Discovery run {run_id} does not exist or is already finished")

    def _save_repository(self, repository: Repository, run_id: int, now: str) -> None:
        """Insert or refresh a repository without letting a search undo a review.

        Run IDs follow start order, so a run that finishes late leaves newer metadata alone.
        """
        newer = self._connection.execute(
            "SELECT 1 FROM discovery_result WHERE repository_id = ? AND run_id > ?",
            (repository.repository_id, run_id),
        ).fetchone()
        if newer is not None:
            return

        previous = self._connection.execute(
            "SELECT state, license_spdx_id FROM repository WHERE repository_id = ?",
            (repository.repository_id,),
        ).fetchone()
        values = asdict(repository)
        self._connection.execute(
            _UPSERT_REPOSITORY, {**values, "topics": _to_json(repository.topics), "now": now}
        )

        if previous is None:
            self._add_state_event(
                repository.repository_id,
                None,
                RepositoryState.DISCOVERED,
                "first_discovered",
                {"run_id": run_id},
                now,
            )
        elif (
            previous["state"] == RepositoryState.ELIGIBLE
            and previous["license_spdx_id"] != repository.license_spdx_id
        ):
            # Eligibility was granted for the old license, so it has to be reviewed again.
            self._connection.execute(
                "UPDATE repository SET state = ? WHERE repository_id = ?",
                (RepositoryState.PENDING_REVIEW, repository.repository_id),
            )
            self._add_state_event(
                repository.repository_id,
                RepositoryState.ELIGIBLE,
                RepositoryState.PENDING_REVIEW,
                "license_changed",
                {
                    "run_id": run_id,
                    "from_license": previous["license_spdx_id"],
                    "to_license": repository.license_spdx_id,
                },
                now,
            )

    def _add_state_event(
        self,
        repository_id: int,
        from_state: RepositoryState | None,
        to_state: RepositoryState,
        reason_code: str,
        details: dict[str, object],
        now: str,
        *,
        actor: str = "discovery",
        rule_version: str | None = None,
    ) -> None:
        self._connection.execute(
            "INSERT INTO state_event (repository_id, from_state, to_state, reason_code,"
            " details_json, actor, rule_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                repository_id,
                from_state,
                to_state,
                reason_code,
                _to_json(details),
                actor,
                rule_version,
                now,
            ),
        )


def _to_json(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _to_bool(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def _to_registered_repository(row: sqlite3.Row) -> RegisteredRepository:
    return RegisteredRepository(
        repository=Repository(
            repository_id=row["repository_id"],
            full_name=row["full_name"],
            html_url=row["html_url"],
            description=row["description"],
            language=row["language"],
            stargazers_count=row["stargazers_count"],
            forks_count=row["forks_count"],
            updated_at=row["updated_at"],
            default_branch=row["default_branch"],
            license_spdx_id=row["license_spdx_id"],
            size_kb=row["size_kb"],
            is_fork=_to_bool(row["is_fork"]),
            is_archived=_to_bool(row["is_archived"]),
            pushed_at=row["pushed_at"],
            topics=tuple(json.loads(row["topics"])),
        ),
        state=RepositoryState(row["state"]),
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
    )
