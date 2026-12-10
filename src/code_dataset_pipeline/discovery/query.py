"""GitHub repository search query construction."""

from code_dataset_pipeline.discovery.config import DiscoveryConfig


def build_search_query(config: DiscoveryConfig, extra_query: str | None = None) -> str:
    """Build a deterministic GitHub Search API query from explicit constraints."""
    terms: list[str] = []

    if extra_query is not None and extra_query.strip():
        terms.append(extra_query.strip())
    if config.language:
        terms.append(f"language:{config.language.strip()}")
    if config.min_stars is not None:
        terms.append(f"stars:>={config.min_stars}")
    if config.pushed_after:
        terms.append(f"pushed:>={config.pushed_after}")
    if config.topic:
        terms.append(f"topic:{config.topic.strip()}")

    if not terms:
        raise ValueError("At least one search term or discovery constraint is required")

    return " ".join(terms)
