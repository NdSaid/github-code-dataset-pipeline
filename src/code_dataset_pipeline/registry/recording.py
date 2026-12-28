"""Run a repository search and record it in the registry."""

import logging
from collections import Counter
from datetime import UTC, datetime

from code_dataset_pipeline.discovery.client import GitHubSearchClient
from code_dataset_pipeline.discovery.config import DiscoveryConfig
from code_dataset_pipeline.discovery.query import build_search_query
from code_dataset_pipeline.registry.base import RepositoryRegistry
from code_dataset_pipeline.registry.eligibility import EligibilityPolicy, evaluate
from code_dataset_pipeline.registry.models import RepositoryState

logger = logging.getLogger(__name__)


def run_discovery(
    client: GitHubSearchClient,
    registry: RepositoryRegistry,
    config: DiscoveryConfig,
    *,
    extra_query: str | None = None,
) -> int:
    """Search GitHub, save the outcome, and return the run ID.

    If anything goes wrong, including an interruption, the run is marked failed and the
    original exception is raised again. If the failure cannot be recorded, that is logged and
    the run stays marked running.
    """
    run_id = registry.start_run(build_search_query(config, extra_query), config)
    try:
        registry.complete_run(run_id, client.search(config, extra_query=extra_query))
    except BaseException as exc:
        try:
            registry.fail_run(run_id, f"{type(exc).__name__}: {exc}")
        except Exception:
            logger.exception("Could not record the failure of discovery run %s", run_id)
        raise
    return run_id


def run_eligibility(
    registry: RepositoryRegistry,
    policy: EligibilityPolicy | None = None,
    *,
    now: datetime | None = None,
) -> Counter[RepositoryState]:
    """Evaluate every discovered repository and return how many went to each state.

    Each repository is recorded in its own transaction, so an interruption keeps the
    decisions already made and a later call continues with the rest.
    """
    policy = policy or EligibilityPolicy()
    now = now or datetime.now(UTC)
    counts: Counter[RepositoryState] = Counter()
    for registered in registry.list_repositories(RepositoryState.DISCOVERED):
        decision = evaluate(registered.repository, policy, now)
        if registry.record_eligibility(decision):
            counts[decision.state] += 1
    return counts
