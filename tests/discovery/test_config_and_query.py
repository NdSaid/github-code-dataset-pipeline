"""Tests for discovery configuration and query construction."""

import pytest

from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.query import build_search_query


def test_builds_query_from_config() -> None:
    config = DiscoveryConfig(
        language="Python",
        min_stars=50,
        pushed_after="2025-01-01",
        topic="machine-learning",
    )

    assert build_search_query(config, "archived:false") == (
        "archived:false language:Python stars:>=50 pushed:>=2025-01-01 topic:machine-learning"
    )


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"min_stars": -1}, "min_stars"),
        ({"per_page": 101}, "per_page"),
        ({"max_pages": 0}, "max_pages"),
        ({"pushed_after": "2025/01/01"}, "YYYY-MM-DD"),
        ({"pushed_after": "20250101"}, "YYYY-MM-DD"),
        ({"pushed_after": "2025-02-30"}, "YYYY-MM-DD"),
        ({"per_page": 0}, "per_page"),
        ({"language": "  "}, "language"),
        ({"topic": ""}, "topic"),
    ],
)
def test_rejects_invalid_configuration(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        DiscoveryConfig(**kwargs)  # type: ignore[arg-type]


def test_rejects_empty_query() -> None:
    with pytest.raises(ValueError, match="At least one"):
        build_search_query(DiscoveryConfig())


def test_quotes_values_containing_spaces() -> None:
    config = DiscoveryConfig(language=" Jupyter Notebook ")

    assert build_search_query(config) == 'language:"Jupyter Notebook"'


@pytest.mark.parametrize("field", ["language", "topic"])
def test_rejects_double_quotes_in_values(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        DiscoveryConfig(**{field: 'a" stars:>1'})  # type: ignore[arg-type]
