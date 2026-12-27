"""GitHub repository discovery components."""

from code_dataset_pipeline.discovery.client import GitHubDiscoveryError, GitHubSearchClient
from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.models import Repository
from code_dataset_pipeline.discovery.query import build_search_query

__all__ = [
    "DiscoveryConfig",
    "GitHubDiscoveryError",
    "GitHubSearchClient",
    "Repository",
    "build_search_query",
]
