"""HTTP client for GitHub repository search."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.models import Repository
from code_dataset_pipeline.discovery.query import build_search_query


class GitHubDiscoveryError(RuntimeError):
    """Raised when GitHub discovery cannot complete successfully."""


class GitHubSearchClient:
    """Search GitHub repositories with bounded pagination and retry handling."""

    API_URL = "https://api.github.com/search/repositories"

    def __init__(
        self,
        token: str | None = None,
        *,
        timeout: float = 20.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if max_retries < 0:
            raise ValueError("max_retries must be greater than or equal to zero")
        if backoff_seconds < 0:
            raise ValueError("backoff_seconds must be greater than or equal to zero")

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
        self._sleep = sleep

    def __enter__(self) -> "GitHubSearchClient":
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
    ) -> list[Repository]:
        """Return repositories matching a query, up to the configured page limit."""
        query = build_search_query(config, extra_query)
        params: dict[str, str | int] = {
            "q": query,
            "per_page": config.per_page,
            "page": 1,
            "sort": "updated",
            "order": "desc",
        }
        url: str | None = self.API_URL
        repositories: list[Repository] = []

        for _ in range(config.max_pages):
            if url is None:
                break
            response = self._request(url, params=params if url == self.API_URL else None)
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise GitHubDiscoveryError("GitHub returned an unexpected search response")

            for item in payload["items"]:
                if isinstance(item, dict):
                    try:
                        repositories.append(Repository.from_api_item(item))
                    except ValueError as exc:
                        raise GitHubDiscoveryError(
                            "GitHub returned a repository with invalid metadata"
                        ) from exc

            next_link = response.links.get("next")
            url = next_link.get("url") if next_link else None

        return repositories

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
                self._sleep(self._backoff_seconds * (2**attempt))
                continue

            if response.status_code in (403, 429):
                remaining = response.headers.get("X-RateLimit-Remaining")
                retry_after = response.headers.get("Retry-After")
                rate_limited = (
                    response.status_code == 429
                    or remaining == "0"
                    or retry_after is not None
                )
                if rate_limited:
                    if attempt >= self._max_retries:
                        raise GitHubDiscoveryError("GitHub rate limit remained exhausted")
                    delay = self._retry_delay(response, retry_after, attempt)
                    self._sleep(delay)
                    continue

            if response.status_code >= 500:
                if attempt >= self._max_retries:
                    raise GitHubDiscoveryError(
                        f"GitHub server error after retries: HTTP {response.status_code}"
                    )
                self._sleep(self._backoff_seconds * (2**attempt))
                continue

            if response.is_error:
                message: str | None = None
                try:
                    body: Any = response.json()
                    if isinstance(body, dict) and isinstance(body.get("message"), str):
                        message = body["message"]
                except ValueError:
                    message = None
                detail = f": {message}" if message else ""
                raise GitHubDiscoveryError(
                    f"GitHub request failed with HTTP {response.status_code}{detail}"
                )

            return response

        raise GitHubDiscoveryError("GitHub request could not be completed")

    def _retry_delay(
        self,
        response: httpx.Response,
        retry_after: str | None,
        attempt: int,
    ) -> float:
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass

        reset_at = response.headers.get("X-RateLimit-Reset")
        if reset_at is not None:
            try:
                return max(0.0, float(reset_at) - time.time())
            except ValueError:
                pass

        return self._backoff_seconds * (2**attempt)
