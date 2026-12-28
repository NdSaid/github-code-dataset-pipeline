"""Storage-independent registry interface."""

from typing import Protocol

from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.models import SearchResult
from code_dataset_pipeline.registry.eligibility import EligibilityDecision
from code_dataset_pipeline.registry.models import (
    DiscoveryRun,
    RegisteredRepository,
    RepositoryState,
)


class RegistryError(RuntimeError):
    """Raised when the registry cannot be opened or an operation is not valid."""


class RepositoryRegistry(Protocol):
    """Operations the pipeline needs from a registry backend."""

    def start_run(self, query: str, config: DiscoveryConfig) -> int:
        """Record the start of a search and return its run ID."""
        ...

    def complete_run(self, run_id: int, result: SearchResult) -> None:
        """Save a run's repositories and mark it completed, atomically."""
        ...

    def fail_run(self, run_id: int, error: str) -> None:
        """Mark a running search as failed."""
        ...

    def record_eligibility(self, decision: EligibilityDecision) -> bool:
        """Apply an eligibility decision to a discovered repository, atomically.

        Returns False, changing nothing, if the repository is no longer discovered.
        """
        ...

    def get_run(self, run_id: int) -> DiscoveryRun | None:
        """Return a run, or None if it does not exist."""
        ...

    def get_repository(self, repository_id: int) -> RegisteredRepository | None:
        """Return a repository, or None if it is not registered."""
        ...

    def list_repositories(self, state: RepositoryState | None = None) -> list[RegisteredRepository]:
        """Return repositories ordered by ID, optionally limited to one state."""
        ...
