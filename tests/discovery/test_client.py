"""Tests for the GitHub Search API client."""

import logging
from collections.abc import Callable

import httpx
import pytest

from code_dataset_pipeline.discovery import (
    DiscoveryConfig,
    GitHubDiscoveryError,
    GitHubSearchClient,
    SearchResult,
)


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

    assert [item.full_name for item in results.repositories] == ["org/one", "org/two"]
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

    assert len(results.repositories) == 1
    assert attempts == 2
    assert delays == [2.0]


def search_with(
    outcomes: list[httpx.Response | Exception],
    *,
    sleep: Callable[[float], None] = lambda _: None,
    max_retries: int = 3,
    max_retry_wait: float = 300.0,
) -> SearchResult:
    """Run a search in which each request consumes the next outcome."""
    remaining = iter(outcomes)

    def handler(_: httpx.Request) -> httpx.Response:
        outcome = next(remaining)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with GitHubSearchClient(
        transport=httpx.MockTransport(handler),
        sleep=sleep,
        max_retries=max_retries,
        max_retry_wait=max_retry_wait,
    ) as client:
        return client.search(DiscoveryConfig(language="Python"))


def success(*items: dict[str, object], **headers: str) -> httpx.Response:
    return httpx.Response(200, json={"items": list(items)}, headers=headers)


def test_search_retries_secondary_limit_identified_by_message() -> None:
    delays: list[float] = []
    limited = [
        httpx.Response(
            403,
            json={"message": "You have exceeded a secondary rate limit."},
            headers={"X-RateLimit-Remaining": "5", "X-RateLimit-Reset": "0"},
        )
        for _ in range(3)
    ]

    results = search_with(
        [*limited, success(repository_payload(1, "org/one"))],
        sleep=delays.append,
        max_retry_wait=200,
    )

    assert len(results.repositories) == 1
    assert delays == [60.0, 120.0, 200.0]


def test_search_does_not_retry_other_forbidden_responses() -> None:
    delays: list[float] = []

    with pytest.raises(GitHubDiscoveryError, match="HTTP 403: Forbidden"):
        search_with([httpx.Response(403, json={"message": "Forbidden"})], sleep=delays.append)

    assert delays == []


def test_search_waits_until_rate_limit_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("code_dataset_pipeline.discovery.client.time.time", lambda: 1000.0)
    delays: list[float] = []
    limited = httpx.Response(
        403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1030"}
    )

    search_with([limited, success()], sleep=delays.append)

    assert delays == [30.0]


def test_search_refuses_excessive_rate_limit_wait() -> None:
    delays: list[float] = []

    with pytest.raises(GitHubDiscoveryError, match="3600s"):
        search_with([httpx.Response(429, headers={"Retry-After": "3600"})], sleep=delays.append)

    assert delays == []


def test_search_fails_when_rate_limit_persists() -> None:
    limited = [httpx.Response(429, headers={"Retry-After": "1"}) for _ in range(2)]

    with pytest.raises(GitHubDiscoveryError, match="remained exhausted"):
        search_with(limited, max_retries=1)


def test_search_backs_off_on_server_and_transport_errors() -> None:
    delays: list[float] = []

    search_with(
        [httpx.Response(502), httpx.ConnectError("offline"), success()],
        sleep=delays.append,
    )

    assert delays == [1.0, 2.0]


@pytest.mark.parametrize(
    ("outcomes", "message"),
    [
        ([httpx.Response(503), httpx.Response(503)], "HTTP 503"),
        ([httpx.ConnectError("offline"), httpx.ConnectError("offline")], "after retries"),
    ],
)
def test_search_fails_after_exhausting_retries(
    outcomes: list[httpx.Response | Exception], message: str
) -> None:
    with pytest.raises(GitHubDiscoveryError, match=message):
        search_with(outcomes, max_retries=1)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(200, text="<html>"), "not JSON"),
        (httpx.Response(301, headers={"Location": "https://example.test"}), "HTTP 301"),
    ],
)
def test_search_wraps_unusable_responses(response: httpx.Response, message: str) -> None:
    with pytest.raises(GitHubDiscoveryError, match=message):
        search_with([response])


def test_search_warns_about_incomplete_results(caplog: pytest.LogCaptureFixture) -> None:
    response = httpx.Response(200, json={"incomplete_results": True, "items": []})

    with caplog.at_level(logging.WARNING):
        result = search_with([response])

    assert "incomplete" in caplog.text
    assert result.incomplete_results is True
    assert search_with([success()]).incomplete_results is False


def test_search_removes_duplicates_across_pages() -> None:
    first = success(
        repository_payload(1, "org/one"),
        repository_payload(2, "org/two"),
        Link='<https://api.github.com/search/repositories?q=x&page=2>; rel="next"',
    )
    second = success(repository_payload(2, "org/two"), repository_payload(3, "org/three"))

    results = search_with([first, second])

    assert [item.repository_id for item in results.repositories] == [1, 2, 3]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"timeout": 0}, "timeout"),
        ({"max_retries": -1}, "max_retries"),
        ({"backoff_seconds": -1}, "backoff_seconds"),
        ({"max_retry_wait": -1}, "max_retry_wait"),
    ],
)
def test_rejects_invalid_client_settings(kwargs: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        GitHubSearchClient(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(("token", "expected"), [("test-token", "Bearer test-token"), (None, None)])
def test_sends_authorization_only_with_token(token: str | None, expected: str | None) -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("Authorization"))
        return success()

    with GitHubSearchClient(token, transport=httpx.MockTransport(handler)) as client:
        client.search(DiscoveryConfig(language="Python"))

    assert seen == [expected]


def test_search_stops_at_max_pages() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        link = f'<https://api.github.com/search/repositories?q=x&page={calls + 1}>; rel="next"'
        return success(repository_payload(calls, "org/repo"), Link=link)

    with GitHubSearchClient(transport=httpx.MockTransport(handler)) as client:
        results = client.search(DiscoveryConfig(language="Python", max_pages=2))

    assert calls == 2
    assert len(results.repositories) == 2


@pytest.mark.parametrize("payload", [[], {}, {"items": None}])
def test_search_rejects_unexpected_payloads(payload: object) -> None:
    with pytest.raises(GitHubDiscoveryError, match="unexpected search response"):
        search_with([httpx.Response(200, json=payload)])


def test_search_rejects_invalid_repository_metadata() -> None:
    with pytest.raises(GitHubDiscoveryError, match="invalid metadata"):
        search_with([success({"id": 1})])


def test_search_skips_items_that_are_not_objects() -> None:
    response = httpx.Response(200, json={"items": [None, repository_payload(1, "org/one")]})

    assert [item.full_name for item in search_with([response]).repositories] == ["org/one"]


def test_search_falls_back_when_rate_limit_headers_are_malformed() -> None:
    delays: list[float] = []
    headers = {"Retry-After": "soon", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "later"}

    search_with([httpx.Response(429, headers=headers), success()], sleep=delays.append)

    assert delays == [60.0]
