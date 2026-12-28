"""Persistent registry of discovered repositories."""

from code_dataset_pipeline.registry.base import RegistryError, RepositoryRegistry
from code_dataset_pipeline.registry.models import (
    DiscoveryRun,
    RegisteredRepository,
    RepositoryState,
    RunStatus,
)
from code_dataset_pipeline.registry.recording import run_discovery
from code_dataset_pipeline.registry.sqlite import SQLiteRegistry, registry_path_from_env

__all__ = [
    "DiscoveryRun",
    "RegisteredRepository",
    "RegistryError",
    "RepositoryRegistry",
    "RepositoryState",
    "RunStatus",
    "SQLiteRegistry",
    "registry_path_from_env",
    "run_discovery",
]
