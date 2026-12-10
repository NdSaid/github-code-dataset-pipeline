"""Tests for repository metadata normalization."""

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
        }
    )

    assert repository.repository_id == 42
    assert repository.full_name == "example/project"
    assert repository.language == "Python"
    assert repository.stargazers_count == 120
    assert repository.license_spdx_id == "MIT"


def test_missing_license_is_kept_unknown() -> None:
    repository = Repository.from_api_item(
        {
            "id": 7,
            "full_name": "example/unlicensed",
            "html_url": "https://github.com/example/unlicensed",
        }
    )

    assert repository.license_spdx_id is None
