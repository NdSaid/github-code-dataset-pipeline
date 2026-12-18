"""Tests for the GitHub Search API client."""

import httpx
import pytest

from code_dataset_pipeline.discovery.client import GitHubDiscoveryError, GitHubSearchClient
from code_dataset_pipeline.discovery.config import DiscoveryConfig


def repository_payload(repository_id: int, name: str) -> dict[str, object]:
    return {
        "id": repository_id,
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": None,
        "language": "Python",
        "stargazers_count": 10,
        "forks_count": 2,
        "updated_at": "2026-01-01T00:00:00Z",
        "default_branch": "main",
        "license": {"spdx_id": "MIT"},
    }


def test_search_follows_next_page_link() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "page=1" in str(request.url):
            return httpx.Response(
                200,
                json={"items": [repository_payload(1, "org/one")]},
                headers={
                    "Link": (
                        "<https://api.github.com/search/repositories?q=language%3APython&page=2>; "
                        'rel="next"'
                    )
                },
            )
        return httpx.Response(200, json={"items": [repository_payload(2, "org/two")]})

    with GitHubSearchClient(transport=httpx.MockTransport(handler)) as client:
        results = client.search(DiscoveryConfig(language="Python", per_page=1, max_pages=2))

    assert [item.full_name for item in results] == ["org/one", "org/two"]
    assert len(calls) == 2


def test_search_rejects_unauthorized_response() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    with GitHubSearchClient(
        transport=httpx.MockTransport(handler),
        max_retries=0,
    ) as client:
        with pytest.raises(GitHubDiscoveryError, match="Bad credentials"):
            client.search(DiscoveryConfig(language="Python"))


def test_search_retries_rate_limit() -> None:
    attempts = 0
    delays: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                403,
                headers={"X-RateLimit-Remaining": "0", "Retry-After": "2"},
                json={"message": "rate limit exceeded"},
            )
        return httpx.Response(200, json={"items": [repository_payload(3, "org/three")]})

    with GitHubSearchClient(
        transport=httpx.MockTransport(handler),
        sleep=delays.append,
        max_retries=1,
    ) as client:
        results = client.search(DiscoveryConfig(language="Python"))

    assert len(results) == 1
    assert attempts == 2
    assert delays == [2.0]
