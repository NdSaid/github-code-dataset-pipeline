"""Domain models stored in the repository registry."""

from dataclasses import dataclass
from enum import StrEnum

from code_dataset_pipeline.discovery.models import Repository


class RepositoryState(StrEnum):
    """Selection state of a repository. Processing states belong to revisions, not here."""

    DISCOVERED = "discovered"
    PENDING_REVIEW = "pending_review"
    ELIGIBLE = "eligible"
    REJECTED = "rejected"


class RunStatus(StrEnum):
    """Outcome of a discovery run."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class DiscoveryRun:
    """A recorded repository search. Timestamps are ISO 8601 in UTC."""

    run_id: int
    query: str
    config_json: str
    status: RunStatus
    started_at: str
    finished_at: str | None
    result_count: int | None
    incomplete_results: bool | None
    error: str | None


@dataclass(frozen=True, slots=True)
class RegisteredRepository:
    """Latest known metadata and selection state of a repository."""

    repository: Repository
    state: RepositoryState
    first_seen_at: str
    last_seen_at: str
