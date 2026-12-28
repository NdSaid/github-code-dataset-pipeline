"""Tests for running a search and recording its outcome."""

import sqlite3
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from code_dataset_pipeline.discovery import (
    DiscoveryConfig,
    GitHubDiscoveryError,
    GitHubSearchClient,
)
from code_dataset_pipeline.registry import RunStatus, SQLiteRegistry, run_discovery

CONFIG = DiscoveryConfig(language="Python")


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> GitHubSearchClient:
    return GitHubSearchClient(transport=httpx.MockTransport(handler), max_retries=0)


def test_saves_search_results(tmp_path: Path) -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["q"])
        item = {"id": 1, "full_name": "org/one", "html_url": "https://github.com/org/one"}
        return httpx.Response(200, json={"incomplete_results": True, "items": [item]})

    with SQLiteRegistry(tmp_path / "r.sqlite3") as registry, client_for(handler) as client:
        run_id = run_discovery(client, registry, CONFIG, extra_query="archived:false")
        run = registry.get_run(run_id)
        names = [item.repository.full_name for item in registry.list_repositories()]

    assert run is not None
    assert run.status is RunStatus.COMPLETED
    assert run.incomplete_results is True
    assert [run.query] == queries == ["archived:false language:Python"]
    assert names == ["org/one"]


@pytest.mark.parametrize(
    ("raised", "expected"),
    [(None, GitHubDiscoveryError), (KeyboardInterrupt(), KeyboardInterrupt)],
)
def test_records_failure_and_reraises(
    tmp_path: Path, raised: BaseException | None, expected: type[BaseException]
) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        if raised is not None:
            raise raised
        return httpx.Response(401, json={"message": "Bad credentials"})

    with SQLiteRegistry(tmp_path / "r.sqlite3") as registry, client_for(handler) as client:
        with pytest.raises(expected):
            run_discovery(client, registry, CONFIG)
        run = registry.get_run(1)
        repositories = registry.list_repositories()

    assert run is not None
    assert run.status is RunStatus.FAILED
    assert run.error is not None
    assert run.error.startswith(expected.__name__)
    assert repositories == []


def test_invalid_query_records_no_run(tmp_path: Path) -> None:
    with (
        SQLiteRegistry(tmp_path / "r.sqlite3") as registry,
        client_for(lambda _: httpx.Response(200)) as client,
    ):
        with pytest.raises(ValueError, match="At least one"):
            run_discovery(client, registry, DiscoveryConfig())
        assert registry.get_run(1) is None


def test_original_error_survives_when_failure_cannot_be_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def locked(run_id: int, error: str) -> None:
        raise sqlite3.OperationalError("database is locked")

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    with SQLiteRegistry(tmp_path / "r.sqlite3") as registry, client_for(handler) as client:
        monkeypatch.setattr(registry, "fail_run", locked)
        with pytest.raises(GitHubDiscoveryError, match="Bad credentials"):
            run_discovery(client, registry, CONFIG)

    assert "Could not record the failure of discovery run 1" in caplog.text


def test_unstorable_values_do_not_discard_the_run(tmp_path: Path) -> None:
    body = (
        b'{"items": ['
        b'{"id": 1, "full_name": "org/one", "html_url": "u", "description": "bad \\ud83d"},'
        b'{"id": 2, "full_name": "org/two", "html_url": "u", "size": 99999999999999999999}]}'
    )

    with (
        SQLiteRegistry(tmp_path / "r.sqlite3") as registry,
        client_for(lambda _: httpx.Response(200, content=body)) as client,
    ):
        run_discovery(client, registry, CONFIG)
        stored = [item.repository for item in registry.list_repositories()]

    assert [item.full_name for item in stored] == ["org/one", "org/two"]
    assert stored[0].description is None
    assert stored[1].size_kb is None
