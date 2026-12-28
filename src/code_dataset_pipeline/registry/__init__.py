"""Persistent registry of discovered repositories."""

from code_dataset_pipeline.registry.base import RegistryError, RepositoryRegistry
from code_dataset_pipeline.registry.eligibility import (
    Check,
    CheckOutcome,
    EligibilityDecision,
    EligibilityPolicy,
    evaluate,
)
from code_dataset_pipeline.registry.models import (
    DiscoveryRun,
    RegisteredRepository,
    RepositoryState,
    RunStatus,
)
from code_dataset_pipeline.registry.recording import run_discovery, run_eligibility
from code_dataset_pipeline.registry.sqlite import SQLiteRegistry, registry_path_from_env

__all__ = [
    "Check",
    "CheckOutcome",
    "EligibilityDecision",
    "EligibilityPolicy",
    "DiscoveryRun",
    "RegisteredRepository",
    "RegistryError",
    "RepositoryRegistry",
    "RepositoryState",
    "RunStatus",
    "SQLiteRegistry",
    "registry_path_from_env",
    "evaluate",
    "run_discovery",
    "run_eligibility",
]
