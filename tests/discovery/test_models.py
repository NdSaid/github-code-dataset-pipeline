"""Tests for repository metadata normalization."""

import pytest

from code_dataset_pipeline.discovery.models import Repository


def test_normalizes_github_repository_payload() -> None:
    repository = Repository.from_api_item(
        {
            "id": 42,
            "full_name": "example/project",
            "html_url": "https://github.com/example/project",
            "description": "A sample project",
            "language": "Python",
            "stargazers_count": 120,
            "forks_count": 15,
            "updated_at": "2026-01-01T00:00:00Z",
            "default_branch": "main",
            "license": {"spdx_id": "MIT"},
            "size": 2048,
            "fork": False,
            "archived": True,
            "pushed_at": "2025-12-31T00:00:00Z",
            "topics": ["python", "data"],
        }
    )

    assert repository.repository_id == 42
    assert repository.full_name == "example/project"
    assert repository.language == "Python"
    assert repository.stargazers_count == 120
    assert repository.license_spdx_id == "MIT"
    assert repository.size_kb == 2048
    assert repository.is_fork is False
    assert repository.is_archived is True
    assert repository.pushed_at == "2025-12-31T00:00:00Z"
    assert repository.topics == ("python", "data")


def test_missing_license_is_kept_unknown() -> None:
    repository = Repository.from_api_item(
        {
            "id": 7,
            "full_name": "example/unlicensed",
            "html_url": "https://github.com/example/unlicensed",
        }
    )

    assert repository.license_spdx_id is None


REQUIRED: dict[str, object] = {
    "id": 7,
    "full_name": "example/partial",
    "html_url": "https://github.com/example/partial",
}


def test_missing_optional_metadata_is_kept_unknown() -> None:
    assert Repository.from_api_item(REQUIRED) == Repository(
        repository_id=7,
        full_name="example/partial",
        html_url="https://github.com/example/partial",
        description=None,
        language=None,
        stargazers_count=0,
        forks_count=0,
        updated_at=None,
        default_branch=None,
        license_spdx_id=None,
        size_kb=None,
        is_fork=None,
        is_archived=None,
        pushed_at=None,
        topics=(),
    )


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("description", [None, 1, "", "  ", "broken \ud83d"]),
        ("language", [None, 1, "", "  "]),
        ("default_branch", [None, 1, "", "  "]),
        ("stargazers_count", [None, True, -1, 1.5, "10"]),
        ("forks_count", [None, True, -1, 1.5, "10"]),
        ("size", [None, True, -1, 1.5, "10", 2**63]),
        ("fork", [None, 0, 1, "false"]),
        ("archived", [None, 0, 1, "false"]),
        ("updated_at", [None, 5, "", "yesterday", "2025-13-01T00:00:00Z"]),
        ("pushed_at", [None, 5, "", "yesterday", "2025-13-01T00:00:00Z"]),
        ("topics", [None, "python", {}, [], [None, 1, "", "\ud83d"]]),
        ("license", [None, "MIT", {}, {"spdx_id": None}, {"spdx_id": 1}, {"spdx_id": ""}]),
    ],
)
def test_malformed_optional_metadata_is_treated_as_missing(key: str, values: list[object]) -> None:
    missing = Repository.from_api_item(REQUIRED)

    for value in values:
        assert Repository.from_api_item({**REQUIRED, key: value}) == missing, repr(value)


def test_real_zero_and_false_values_are_not_unknown() -> None:
    repository = Repository.from_api_item({**REQUIRED, "size": 0, "fork": True, "archived": False})

    assert repository.size_kb == 0
    assert repository.is_fork is True
    assert repository.is_archived is False


def test_valid_topics_survive_malformed_entries() -> None:
    repository = Repository.from_api_item({**REQUIRED, "topics": ["python", None, "", 3, "data"]})

    assert repository.topics == ("python", "data")


def test_unidentified_license_is_preserved_for_review() -> None:
    repository = Repository.from_api_item({**REQUIRED, "license": {"spdx_id": "NOASSERTION"}})

    assert repository.license_spdx_id == "NOASSERTION"


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("id", [None, True, 0, -1, 1.5, "7"]),
        ("full_name", [None, 1, "", "  "]),
        ("html_url", [None, 1, "", "  "]),
    ],
)
def test_rejects_invalid_required_metadata(key: str, values: list[object]) -> None:
    for value in values:
        with pytest.raises(ValueError, match="GitHub repository result is missing"):
            Repository.from_api_item({**REQUIRED, key: value})
