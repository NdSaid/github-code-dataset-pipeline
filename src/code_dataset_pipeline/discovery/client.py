"""HTTP client for GitHub repository search."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.models import Repository, SearchResult
from code_dataset_pipeline.discovery.query import build_search_query

logger = logging.getLogger(__name__)


class GitHubDiscoveryError(RuntimeError):
    """Raised when GitHub discovery cannot complete successfully."""


class GitHubSearchClient:
    """Search GitHub repositories with bounded pagination and retry handling."""

    API_URL = "https://api.github.com/search/repositories"
    # GitHub asks clients to wait at least a minute when no usable timing header is sent.
    RATE_LIMIT_FALLBACK_SECONDS = 60.0

    def __init__(
        self,
        token: str | None = None,
        *,
        timeout: float = 20.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        max_retry_wait: float = 300.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if max_retries < 0:
            raise ValueError("max_retries must be greater than or equal to zero")
        if backoff_seconds < 0:
            raise ValueError("backoff_seconds must be greater than or equal to zero")
        if max_retry_wait < 0:
            raise ValueError("max_retry_wait must be greater than or equal to zero")

        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-code-dataset-pipeline",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        self._client = httpx.Client(
            headers=headers,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        )
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._max_retry_wait = max_retry_wait
        self._sleep = sleep

    def __enter__(self) -> GitHubSearchClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._client.close()

    def search(
        self,
        config: DiscoveryConfig,
        *,
        extra_query: str | None = None,
    ) -> SearchResult:
        """Return unique repositories matching a query, up to the configured page limit.

        A warning is logged when GitHub reports that a page of results is incomplete, and the
        result is marked as incomplete.
        """
        query = build_search_query(config, extra_query)
        params: dict[str, str | int] = {
            "q": query,
            "per_page": config.per_page,
            "page": 1,
            "sort": "updated",
            "order": "desc",
        }
        url: str | None = self.API_URL
        # Keyed by ID because results can shift between pages while paginating.
        repositories: dict[int, Repository] = {}
        incomplete_results = False

        for _ in range(config.max_pages):
            if url is None:
                break
            response = self._request(url, params=params if url == self.API_URL else None)
            try:
                payload: Any = response.json()
            except ValueError as exc:
                raise GitHubDiscoveryError("GitHub returned a response that is not JSON") from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise GitHubDiscoveryError("GitHub returned an unexpected search response")
            if payload.get("incomplete_results") is True:
                incomplete_results = True
                logger.warning("GitHub search timed out; results may be incomplete")

            for item in payload["items"]:
                if isinstance(item, dict):
                    try:
                        repository = Repository.from_api_item(item)
                    except ValueError as exc:
                        raise GitHubDiscoveryError(
                            "GitHub returned a repository with invalid metadata"
                        ) from exc
                    repositories.setdefault(repository.repository_id, repository)

            next_link = response.links.get("next")
            url = next_link.get("url") if next_link else None

        return SearchResult(
            query=query,
            repositories=tuple(repositories.values()),
            incomplete_results=incomplete_results,
        )

    def _request(
        self,
        url: str,
        *,
        params: dict[str, str | int] | None = None,
    ) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise GitHubDiscoveryError("GitHub request failed after retries") from exc
                self._sleep(self._backoff_delay(attempt))
                continue

            if self._is_rate_limited(response):
                if attempt >= self._max_retries:
                    raise GitHubDiscoveryError("GitHub rate limit remained exhausted")
                delay = self._rate_limit_delay(response, attempt)
                if delay > self._max_retry_wait:
                    raise GitHubDiscoveryError(
                        f"GitHub rate limit requires waiting {delay:.0f}s, "
                        f"above the {self._max_retry_wait:.0f}s limit"
                    )
                self._sleep(delay)
                continue

            if response.status_code >= 500:
                if attempt >= self._max_retries:
                    raise GitHubDiscoveryError(
                        f"GitHub server error after retries: HTTP {response.status_code}"
                    )
                self._sleep(self._backoff_delay(attempt))
                continue

            if not response.is_success:
                message = self._error_message(response)
                detail = f": {message}" if message else ""
                raise GitHubDiscoveryError(
                    f"GitHub request failed with HTTP {response.status_code}{detail}"
                )

            return response

        raise GitHubDiscoveryError("GitHub request could not be completed")

    @staticmethod
    def _error_message(response: httpx.Response) -> str | None:
        try:
            body: Any = response.json()
        except ValueError:
            return None
        message = body.get("message") if isinstance(body, dict) else None
        return message if isinstance(message, str) else None

    def _is_rate_limited(self, response: httpx.Response) -> bool:
        if response.status_code == 429:
            return True
        if response.status_code != 403:
            return False
        if "Retry-After" in response.headers:
            return True
        if response.headers.get("X-RateLimit-Remaining") == "0":
            return True
        # Secondary rate limits may only be identifiable from the error message.
        return "rate limit" in (self._error_message(response) or "").lower()

    def _backoff_delay(self, attempt: int) -> float:
        return min(self._backoff_seconds * (2.0**attempt), self._max_retry_wait)

    def _rate_limit_delay(self, response: httpx.Response, attempt: int) -> float:
        """Return the wait GitHub asks for, or a capped exponential fallback."""
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass

        # The reset time describes the primary limit, so it only applies once that is used up.
        reset_at = response.headers.get("X-RateLimit-Reset")
        if reset_at is not None and response.headers.get("X-RateLimit-Remaining") == "0":
            try:
                return max(0.0, float(reset_at) - time.time())
            except ValueError:
                pass

        return min(self.RATE_LIMIT_FALLBACK_SECONDS * (2.0**attempt), self._max_retry_wait)
