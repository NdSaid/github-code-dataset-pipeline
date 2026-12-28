"""Tests for the SQLite repository registry."""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from code_dataset_pipeline.discovery import DiscoveryConfig, Repository, SearchResult
from code_dataset_pipeline.registry import (
    RegistryError,
    RepositoryState,
    RunStatus,
    SQLiteRegistry,
    registry_path_from_env,
)

CONFIG = DiscoveryConfig(language="Python", min_stars=10)
REPOSITORY = Repository(
    repository_id=1,
    full_name="org/one",
    html_url="https://github.com/org/one",
    description="Café ☕",
    language="Python",
    stargazers_count=10,
    forks_count=2,
    updated_at="2026-01-01T00:00:00Z",
    default_branch="main",
    license_spdx_id="MIT",
    size_kb=0,
    is_fork=False,
    is_archived=True,
    pushed_at="2026-01-01T00:00:00Z",
    topics=("data", "python"),
)
UNKNOWN = Repository.from_api_item(
    {"id": 2, "full_name": "org/two", "html_url": "https://github.com/org/two"}
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "nested" / "registry.sqlite3"


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def registry(path: Path, clock: Clock) -> Iterator[SQLiteRegistry]:
    with SQLiteRegistry(path, clock=clock) as opened:
        yield opened


def record(registry: SQLiteRegistry, *repositories: Repository, incomplete: bool = False) -> int:
    run_id = registry.start_run("language:Python", CONFIG)
    registry.complete_run(run_id, SearchResult("language:Python", repositories, incomplete))
    return run_id


def execute(path: Path, sql: str) -> list[tuple[object, ...]]:
    """Run SQL on a separate connection, so only committed data is visible."""
    connection = sqlite3.connect(path)
    try:
        with connection:
            return connection.execute(sql).fetchall()
    finally:
        connection.close()


def test_repository_round_trip_preserves_every_value(registry: SQLiteRegistry) -> None:
    record(registry, REPOSITORY, UNKNOWN)

    stored = registry.list_repositories()

    assert [item.repository for item in stored] == [REPOSITORY, UNKNOWN]
    assert {item.state for item in stored} == {RepositoryState.DISCOVERED}


def test_records_completed_run(registry: SQLiteRegistry, path: Path) -> None:
    run_id = record(registry, UNKNOWN, REPOSITORY, incomplete=True)

    run = registry.get_run(run_id)

    assert run is not None
    assert run.status is RunStatus.COMPLETED
    assert run.query == "language:Python"
    assert json.loads(run.config_json) == asdict(CONFIG)
    assert run.result_count == 2
    assert run.incomplete_results is True
    assert run.finished_at == "2026-01-01T00:00:00+00:00"
    assert execute(
        path, "SELECT repository_id, position FROM discovery_result ORDER BY position"
    ) == [(2, 1), (1, 2)]


def test_records_run_without_results(registry: SQLiteRegistry) -> None:
    run = registry.get_run(record(registry))

    assert run is not None
    assert run.result_count == 0
    assert run.incomplete_results is False


def test_records_failed_run(registry: SQLiteRegistry) -> None:
    run_id = registry.start_run("language:Python", CONFIG)
    registry.fail_run(run_id, "offline")

    run = registry.get_run(run_id)

    assert run is not None
    assert (run.status, run.error, run.result_count) == (RunStatus.FAILED, "offline", None)


def test_rediscovery_updates_metadata_without_duplicates(
    registry: SQLiteRegistry, clock: Clock, path: Path
) -> None:
    record(registry, REPOSITORY)
    clock.now += timedelta(days=1)
    renamed = replace(REPOSITORY, full_name="org/renamed", stargazers_count=99, size_kb=None)
    record(registry, renamed)

    (stored,) = registry.list_repositories()

    assert stored.repository == renamed
    assert stored.first_seen_at == "2026-01-01T00:00:00+00:00"
    assert stored.last_seen_at == "2026-01-02T00:00:00+00:00"
    history = execute(path, "SELECT metadata_json FROM discovery_result ORDER BY run_id")
    assert [json.loads(str(row[0]))["stargazers_count"] for row in history] == [10, 99]
    assert execute(path, "SELECT from_state, to_state, reason_code FROM state_event") == [
        (None, "discovered", "first_discovered")
    ]


def test_reused_name_is_a_different_repository(registry: SQLiteRegistry) -> None:
    record(registry, REPOSITORY)
    record(registry, replace(REPOSITORY, repository_id=3))

    assert [item.repository.repository_id for item in registry.list_repositories()] == [1, 3]


@pytest.mark.parametrize("state", ["pending_review", "eligible", "rejected"])
def test_rediscovery_keeps_review_state(registry: SQLiteRegistry, path: Path, state: str) -> None:
    record(registry, REPOSITORY)
    execute(path, f"UPDATE repository SET state = '{state}'")

    record(registry, replace(REPOSITORY, stargazers_count=99))

    stored = registry.get_repository(1)
    assert stored is not None
    assert stored.state == state


@pytest.mark.parametrize("new_license", ["GPL-3.0", None])
def test_license_change_sends_eligible_repository_to_review(
    registry: SQLiteRegistry, path: Path, new_license: str | None
) -> None:
    record(registry, REPOSITORY)
    execute(path, "UPDATE repository SET state = 'eligible'")

    run_id = record(registry, replace(REPOSITORY, license_spdx_id=new_license))

    stored = registry.get_repository(1)
    assert stored is not None
    assert stored.state is RepositoryState.PENDING_REVIEW
    ((from_state, to_state, reason, details),) = execute(
        path,
        "SELECT from_state, to_state, reason_code, details_json FROM state_event"
        " WHERE from_state IS NOT NULL",
    )
    assert (from_state, to_state, reason) == ("eligible", "pending_review", "license_changed")
    assert json.loads(str(details)) == {
        "run_id": run_id,
        "from_license": "MIT",
        "to_license": new_license,
    }


def test_license_change_does_not_reopen_rejected_repository(
    registry: SQLiteRegistry, path: Path
) -> None:
    record(registry, REPOSITORY)
    execute(path, "UPDATE repository SET state = 'rejected'")

    record(registry, replace(REPOSITORY, license_spdx_id=None))

    assert len(registry.list_repositories(RepositoryState.REJECTED)) == 1


def test_failed_save_leaves_nothing_behind(registry: SQLiteRegistry, path: Path) -> None:
    run_id = registry.start_run("language:Python", CONFIG)

    with pytest.raises(sqlite3.IntegrityError):
        registry.complete_run(run_id, SearchResult("q", (REPOSITORY, REPOSITORY), False))

    assert registry.list_repositories() == []
    assert execute(path, "SELECT * FROM state_event") == []
    run = registry.get_run(run_id)
    assert run is not None
    assert run.status is RunStatus.RUNNING
    registry.fail_run(run_id, "still usable")


def test_rejects_finishing_unknown_or_finished_run(registry: SQLiteRegistry) -> None:
    run_id = record(registry)

    for invalid in (run_id, 999):
        with pytest.raises(RegistryError, match=str(invalid)):
            registry.fail_run(invalid, "late")
        with pytest.raises(RegistryError, match=str(invalid)):
            registry.complete_run(invalid, SearchResult("q", (REPOSITORY,), False))
    assert registry.list_repositories() == []


def test_unknown_ids_return_none(registry: SQLiteRegistry) -> None:
    assert registry.get_run(999) is None
    assert registry.get_repository(999) is None


def test_filters_repositories_by_state(registry: SQLiteRegistry, path: Path) -> None:
    record(registry, REPOSITORY, UNKNOWN)
    execute(path, "UPDATE repository SET state = 'rejected' WHERE repository_id = 2")

    rejected = registry.list_repositories(RepositoryState.REJECTED)

    assert [item.repository for item in rejected] == [UNKNOWN]
    assert registry.list_repositories(RepositoryState.ELIGIBLE) == []


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE state_event SET reason_code = 'x'",
        "DELETE FROM state_event",
        "UPDATE license_assessment SET notes = 'x'",
        "DELETE FROM license_assessment",
    ],
)
def test_history_is_append_only(registry: SQLiteRegistry, path: Path, sql: str) -> None:
    record(registry, REPOSITORY)
    execute(
        path,
        "INSERT INTO license_assessment"
        " (repository_id, evidence_json, decision, policy_version, created_at)"
        " VALUES (1, '{}', 'needs_review', '1', '2026-01-01')",
    )

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        execute(path, sql)


def test_database_rejects_unknown_state(registry: SQLiteRegistry, path: Path) -> None:
    record(registry, REPOSITORY)

    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        execute(path, "UPDATE repository SET state = 'ingested'")


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT OR REPLACE INTO state_event VALUES"
        " (1, 1, NULL, 'eligible', 'forged', '{}', 'x', NULL, '2026-01-01')",
        "INSERT OR REPLACE INTO license_assessment VALUES"
        " (1, 1, NULL, '{}', 'allowed', '1', NULL, NULL, '2026-01-01')",
    ],
)
def test_history_cannot_be_replaced(registry: SQLiteRegistry, path: Path, sql: str) -> None:
    record(registry, REPOSITORY)
    execute(
        path,
        "INSERT INTO license_assessment"
        " (repository_id, evidence_json, decision, policy_version, created_at)"
        " VALUES (1, '{}', 'needs_review', '1', '2026-01-01')",
    )

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        execute(path, sql)

    assert execute(path, "SELECT reason_code FROM state_event") == [("first_discovered",)]
    assert execute(path, "SELECT decision FROM license_assessment") == [("needs_review",)]


def test_older_overlapping_run_does_not_overwrite_newer_metadata(
    registry: SQLiteRegistry, path: Path
) -> None:
    older = registry.start_run("language:Python", CONFIG)
    newer = registry.start_run("language:Python", CONFIG)
    latest = replace(REPOSITORY, stargazers_count=99, license_spdx_id="GPL-3.0")
    registry.complete_run(newer, SearchResult("q", (latest,), False))
    execute(path, "UPDATE repository SET state = 'eligible'")

    registry.complete_run(older, SearchResult("q", (REPOSITORY, UNKNOWN), False))

    stored = registry.get_repository(1)
    assert stored is not None
    assert stored.repository == latest
    assert stored.state is RepositoryState.ELIGIBLE
    assert registry.get_repository(2) is not None
    assert execute(
        path, "SELECT run_id FROM discovery_result WHERE repository_id = 1 ORDER BY run_id"
    ) == [(older,), (newer,)]


def test_data_survives_reopening(path: Path) -> None:
    with SQLiteRegistry(path) as first:
        record(first, REPOSITORY)
    with SQLiteRegistry(path) as second:
        assert [item.repository for item in second.list_repositories()] == [REPOSITORY]


def test_timestamps_are_converted_to_utc(registry: SQLiteRegistry, clock: Clock) -> None:
    clock.now = datetime(2026, 1, 1, 1, tzinfo=timezone(timedelta(hours=1)))

    run = registry.get_run(record(registry))

    assert run is not None
    assert run.started_at == "2026-01-01T00:00:00+00:00"


def test_rejects_other_schema_version(path: Path) -> None:
    SQLiteRegistry(path).close()
    execute(path, "PRAGMA user_version = 99")

    with pytest.raises(RegistryError, match="version 99"):
        SQLiteRegistry(path)


@pytest.mark.parametrize("pragma", ["user_version = 0", "user_version = 1", "application_id = 7"])
def test_rejects_unrelated_database(tmp_path: Path, pragma: str) -> None:
    path = tmp_path / "other.db"
    execute(path, "CREATE TABLE other (id INTEGER)")
    execute(path, f"PRAGMA {pragma}")

    with pytest.raises(RegistryError, match="not a registry"):
        SQLiteRegistry(path)
    assert execute(path, "SELECT name FROM sqlite_master") == [("other",)]


def test_rejects_unusable_files(tmp_path: Path) -> None:
    text = tmp_path / "notes.txt"
    text.write_text("This is not a database. " * 50)

    for path in (text, tmp_path, text / "child.sqlite3"):
        with pytest.raises(RegistryError, match="Cannot open registry"):
            SQLiteRegistry(path)


def test_registry_path_comes_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIPELINE_REGISTRY_PATH", "/tmp/custom.sqlite3")
    assert registry_path_from_env() == Path("/tmp/custom.sqlite3")

    for value in ("", None):
        if value is None:
            monkeypatch.delenv("PIPELINE_REGISTRY_PATH")
        else:
            monkeypatch.setenv("PIPELINE_REGISTRY_PATH", value)
        assert registry_path_from_env() == Path("data/registry.sqlite3")
