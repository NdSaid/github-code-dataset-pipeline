"""Tests for the eligibility rules and how the registry records their decisions."""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from code_dataset_pipeline.discovery import DiscoveryConfig, Repository, SearchResult
from code_dataset_pipeline.registry import (
    Check,
    CheckOutcome,
    EligibilityPolicy,
    RegistryError,
    RepositoryState,
    SQLiteRegistry,
    evaluate,
    run_eligibility,
)

NOW = datetime(2026, 6, 1, tzinfo=UTC)
POLICY = EligibilityPolicy()
GOOD = Repository(
    repository_id=1,
    full_name="org/good",
    html_url="https://github.com/org/good",
    description=None,
    language="Python",
    stargazers_count=100,
    forks_count=1,
    updated_at="2026-05-01T00:00:00Z",
    default_branch="main",
    license_spdx_id="MIT",
    size_kb=5_000_000,
    is_fork=False,
    is_archived=False,
    pushed_at="2026-05-01T00:00:00Z",
    topics=(),
)


def outcomes(repository: Repository) -> dict[str, tuple[CheckOutcome, str]]:
    decision = evaluate(repository, POLICY, NOW)
    return {check.name: (check.outcome, check.reason_code) for check in decision.checks}


def test_repository_passing_every_rule_is_eligible() -> None:
    decision = evaluate(GOOD, POLICY, NOW)

    assert (decision.state, decision.reason_code) == (RepositoryState.ELIGIBLE, "rules_passed")
    assert {check.outcome for check in decision.checks} == {CheckOutcome.PASS}
    assert decision.policy_version == "1"


def test_size_does_not_affect_eligibility() -> None:
    assert evaluate(replace(GOOD, size_kb=None), POLICY, NOW).state is RepositoryState.ELIGIBLE


@pytest.mark.parametrize(
    ("license_id", "expected"),
    [
        ("Apache-2.0", (CheckOutcome.PASS, "license_allowed")),
        ("GPL-3.0", (CheckOutcome.REJECT, "license_not_allowed")),
        ("NOASSERTION", (CheckOutcome.REVIEW, "license_unidentified")),
        (None, (CheckOutcome.REVIEW, "license_missing")),
    ],
)
def test_license_rule(license_id: str | None, expected: tuple[CheckOutcome, str]) -> None:
    assert outcomes(replace(GOOD, license_spdx_id=license_id))["license"] == expected


@pytest.mark.parametrize(
    ("changes", "name", "expected"),
    [
        ({"is_fork": True}, "fork", (CheckOutcome.REJECT, "is_fork")),
        ({"is_fork": None}, "fork", (CheckOutcome.REVIEW, "fork_status_unknown")),
        ({"is_archived": True}, "archived", (CheckOutcome.REJECT, "is_archived")),
        ({"is_archived": None}, "archived", (CheckOutcome.REVIEW, "archived_status_unknown")),
        ({"pushed_at": None}, "activity", (CheckOutcome.REVIEW, "last_push_unknown")),
        ({"pushed_at": "2024-06-01T00:00:00Z"}, "activity", (CheckOutcome.PASS, "recently_active")),
        ({"pushed_at": "2024-05-31T23:59:59Z"}, "activity", (CheckOutcome.REJECT, "inactive")),
        ({"pushed_at": "2026-05-01T00:00:00"}, "activity", (CheckOutcome.PASS, "recently_active")),
    ],
)
def test_metadata_rules(
    changes: dict[str, object], name: str, expected: tuple[CheckOutcome, str]
) -> None:
    assert outcomes(replace(GOOD, **changes))[name] == expected  # type: ignore[arg-type]


def test_rejection_wins_over_review_and_keeps_every_reason() -> None:
    repository = replace(GOOD, license_spdx_id=None, is_fork=True, is_archived=True)

    decision = evaluate(repository, POLICY, NOW)

    assert (decision.state, decision.reason_code) == (RepositoryState.REJECTED, "is_fork")
    assert [check.reason_code for check in decision.checks if check.outcome != "pass"] == [
        "license_missing",
        "is_fork",
        "is_archived",
    ]


def test_unknown_metadata_needs_review() -> None:
    decision = evaluate(replace(GOOD, license_spdx_id="NOASSERTION"), POLICY, NOW)

    assert (decision.state, decision.reason_code) == (
        RepositoryState.PENDING_REVIEW,
        "license_unidentified",
    )


def test_policy_settings_change_the_outcome() -> None:
    policy = EligibilityPolicy(version="2", allowed_licenses=frozenset({"GPL-3.0"}))

    decision = evaluate(replace(GOOD, license_spdx_id="GPL-3.0"), policy, NOW)

    assert (decision.state, decision.policy_version) == (RepositoryState.ELIGIBLE, "2")


@pytest.mark.parametrize(
    "settings",
    [
        {"version": " "},
        {"allowed_licenses": frozenset()},
        {"allowed_licenses": frozenset({"NOASSERTION"})},
        {"max_inactive_days": 0},
    ],
)
def test_rejects_invalid_policy(settings: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        EligibilityPolicy(**settings)  # type: ignore[arg-type]


def test_requires_timezone_aware_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(GOOD, POLICY, NOW.replace(tzinfo=None))


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "registry.sqlite3"


@pytest.fixture
def registry(path: Path) -> Iterator[SQLiteRegistry]:
    with SQLiteRegistry(path, clock=lambda: NOW) as opened:
        yield opened


def register(registry: SQLiteRegistry, *repositories: Repository) -> None:
    run_id = registry.start_run("q", DiscoveryConfig())
    registry.complete_run(run_id, SearchResult("q", repositories, False))


def execute(path: Path, sql: str) -> list[tuple[object, ...]]:
    connection = sqlite3.connect(path)
    try:
        with connection:
            return connection.execute(sql).fetchall()
    finally:
        connection.close()


def test_run_eligibility_moves_each_repository_and_explains_why(
    registry: SQLiteRegistry, path: Path
) -> None:
    register(
        registry,
        GOOD,
        replace(GOOD, repository_id=2, is_fork=True),
        replace(GOOD, repository_id=3, license_spdx_id="NOASSERTION"),
    )

    counts = run_eligibility(registry, now=NOW)

    assert counts == {
        RepositoryState.ELIGIBLE: 1,
        RepositoryState.REJECTED: 1,
        RepositoryState.PENDING_REVIEW: 1,
    }
    states = {item.repository.repository_id: item.state for item in registry.list_repositories()}
    assert states == {1: "eligible", 2: "rejected", 3: "pending_review"}
    events = execute(
        path,
        "SELECT repository_id, from_state, to_state, reason_code, actor, rule_version,"
        " details_json FROM state_event WHERE actor = 'eligibility' ORDER BY repository_id",
    )
    assert [event[:6] for event in events] == [
        (1, "discovered", "eligible", "rules_passed", "eligibility", "1"),
        (2, "discovered", "rejected", "is_fork", "eligibility", "1"),
        (3, "discovered", "pending_review", "license_unidentified", "eligibility", "1"),
    ]
    checks = json.loads(str(events[1][6]))["checks"]
    assert checks[1] == {
        "name": "fork",
        "outcome": "reject",
        "reason_code": "is_fork",
        "value": True,
    }


def test_records_license_evidence(registry: SQLiteRegistry, path: Path) -> None:
    register(
        registry,
        GOOD,
        replace(GOOD, repository_id=2, license_spdx_id="GPL-3.0"),
        replace(GOOD, repository_id=3, license_spdx_id=None),
    )

    run_eligibility(registry, now=NOW)

    rows = execute(
        path,
        "SELECT repository_id, detected_spdx_id, decision, policy_version, evidence_json,"
        " created_at FROM license_assessment ORDER BY repository_id",
    )
    assert [row[:4] for row in rows] == [
        (1, "MIT", "allowed", "1"),
        (2, "GPL-3.0", "denied", "1"),
        (3, None, "needs_review", "1"),
    ]
    assert json.loads(str(rows[0][4])) == {
        "reason_code": "license_allowed",
        "source": "github_search_metadata",
    }
    assert rows[0][5] == "2026-06-01T00:00:00+00:00"


def test_run_eligibility_only_evaluates_discovered_repositories(
    registry: SQLiteRegistry, path: Path
) -> None:
    register(registry, GOOD)
    run_eligibility(registry, now=NOW)
    register(registry, replace(GOOD, repository_id=2))

    counts = run_eligibility(registry, now=NOW)

    assert counts == {RepositoryState.ELIGIBLE: 1}
    assert execute(path, "SELECT count(*) FROM license_assessment") == [(2,)]


def test_decision_for_reviewed_repository_changes_nothing(
    registry: SQLiteRegistry, path: Path
) -> None:
    register(registry, GOOD)
    decision = evaluate(GOOD, POLICY, NOW)
    assert registry.record_eligibility(decision) is True

    assert registry.record_eligibility(decision) is False
    assert execute(path, "SELECT count(*) FROM license_assessment") == [(1,)]


def test_rejects_decision_made_for_an_older_license(registry: SQLiteRegistry, path: Path) -> None:
    register(registry, GOOD)
    decision = evaluate(GOOD, POLICY, NOW)
    register(registry, replace(GOOD, license_spdx_id="GPL-3.0"))

    with pytest.raises(RegistryError, match="license changed"):
        registry.record_eligibility(decision)
    assert registry.list_repositories(RepositoryState.DISCOVERED) != []
    assert execute(path, "SELECT count(*) FROM license_assessment") == [(0,)]


@pytest.mark.parametrize(
    "license_check",
    [
        Check("license", CheckOutcome.REVIEW, "license_missing", None),
        Check("license", CheckOutcome.PASS, "license_allowed", "Apache-2.0"),
    ],
)
def test_license_gate_blocks_eligibility_without_allowed_license(
    registry: SQLiteRegistry, license_check: Check
) -> None:
    register(registry, GOOD)
    decision = evaluate(GOOD, POLICY, NOW)
    forged = replace(decision, checks=(license_check, *decision.checks[1:]))

    with pytest.raises(RegistryError, match="without an allowed license"):
        registry.record_eligibility(forged)
    assert registry.list_repositories(RepositoryState.ELIGIBLE) == []


def test_rejects_unknown_repository_and_discovered_target(registry: SQLiteRegistry) -> None:
    decision = evaluate(GOOD, POLICY, NOW)

    with pytest.raises(RegistryError, match="not registered"):
        registry.record_eligibility(decision)
    with pytest.raises(RegistryError, match="keep a repository discovered"):
        registry.record_eligibility(replace(decision, state=RepositoryState.DISCOVERED))


def test_license_change_after_eligibility_returns_to_review(registry: SQLiteRegistry) -> None:
    register(registry, GOOD)
    run_eligibility(registry, now=NOW - timedelta(days=1))

    register(registry, replace(GOOD, license_spdx_id="GPL-3.0"))

    stored = registry.get_repository(1)
    assert stored is not None
    assert stored.state is RepositoryState.PENDING_REVIEW
