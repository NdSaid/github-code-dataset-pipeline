"""Eligibility rules that decide where a discovered repository goes next.

Each rule looks at one piece of repository metadata and returns a check with a reason code,
so every decision can be explained. A repository becomes eligible only when every check
passes. Any failed check rejects it. Otherwise, a check that cannot decide because the
metadata is unknown sends it to manual review. Unknown metadata is never read as permission.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from code_dataset_pipeline.discovery.models import Repository
from code_dataset_pipeline.registry.models import RepositoryState

DEFAULT_ALLOWED_LICENSES = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"})

# GitHub reports this when a repository has a license it cannot identify.
UNIDENTIFIED_LICENSE = "NOASSERTION"


class CheckOutcome(StrEnum):
    """Result of one eligibility check."""

    PASS = "pass"
    REVIEW = "review"
    REJECT = "reject"


@dataclass(frozen=True, slots=True)
class EligibilityPolicy:
    """Versioned settings for the eligibility rules.

    Change version whenever a rule or a setting changes, so recorded decisions stay
    traceable to the rules that produced them.
    """

    version: str = "1"
    allowed_licenses: frozenset[str] = DEFAULT_ALLOWED_LICENSES
    max_inactive_days: int = 730

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("version must not be empty")
        if not self.allowed_licenses:
            raise ValueError("allowed_licenses must not be empty")
        if UNIDENTIFIED_LICENSE in self.allowed_licenses:
            raise ValueError(f"{UNIDENTIFIED_LICENSE} is not a license and cannot be allowed")
        if self.max_inactive_days < 1:
            raise ValueError("max_inactive_days must be greater than or equal to one")


@dataclass(frozen=True, slots=True)
class Check:
    """Outcome of one rule, with a reason code and the value it looked at."""

    name: str
    outcome: CheckOutcome
    reason_code: str
    value: str | bool | None


@dataclass(frozen=True, slots=True)
class EligibilityDecision:
    """Decision for one repository, with every check that led to it."""

    repository_id: int
    license_spdx_id: str | None
    state: RepositoryState
    reason_code: str
    checks: tuple[Check, ...]
    policy_version: str

    @property
    def license_check(self) -> Check:
        """The license check, which every decision contains."""
        return next(check for check in self.checks if check.name == "license")


def _check_license(repository: Repository, policy: EligibilityPolicy, _: datetime) -> Check:
    license_id = repository.license_spdx_id
    if license_id is None:
        return Check("license", CheckOutcome.REVIEW, "license_missing", None)
    if license_id == UNIDENTIFIED_LICENSE:
        return Check("license", CheckOutcome.REVIEW, "license_unidentified", license_id)
    if license_id in policy.allowed_licenses:
        return Check("license", CheckOutcome.PASS, "license_allowed", license_id)
    return Check("license", CheckOutcome.REJECT, "license_not_allowed", license_id)


def _check_fork(repository: Repository, _: EligibilityPolicy, __: datetime) -> Check:
    if repository.is_fork is None:
        return Check("fork", CheckOutcome.REVIEW, "fork_status_unknown", None)
    if repository.is_fork:
        return Check("fork", CheckOutcome.REJECT, "is_fork", True)
    return Check("fork", CheckOutcome.PASS, "not_fork", False)


def _check_archived(repository: Repository, _: EligibilityPolicy, __: datetime) -> Check:
    if repository.is_archived is None:
        return Check("archived", CheckOutcome.REVIEW, "archived_status_unknown", None)
    if repository.is_archived:
        return Check("archived", CheckOutcome.REJECT, "is_archived", True)
    return Check("archived", CheckOutcome.PASS, "not_archived", False)


def _check_activity(repository: Repository, policy: EligibilityPolicy, now: datetime) -> Check:
    if repository.pushed_at is None:
        return Check("activity", CheckOutcome.REVIEW, "last_push_unknown", None)
    pushed_at = datetime.fromisoformat(repository.pushed_at)
    if pushed_at.tzinfo is None:
        pushed_at = pushed_at.replace(tzinfo=UTC)
    if now - pushed_at > timedelta(days=policy.max_inactive_days):
        return Check("activity", CheckOutcome.REJECT, "inactive", repository.pushed_at)
    return Check("activity", CheckOutcome.PASS, "recently_active", repository.pushed_at)


_RULES: tuple[Callable[[Repository, EligibilityPolicy, datetime], Check], ...] = (
    _check_license,
    _check_fork,
    _check_archived,
    _check_activity,
)


def evaluate(
    repository: Repository, policy: EligibilityPolicy, now: datetime
) -> EligibilityDecision:
    """Apply every rule to a repository and combine the results into one decision.

    The decision's reason code is the first rejecting check's, else the first check that
    needs review, else "rules_passed".
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    checks = tuple(rule(repository, policy, now) for rule in _RULES)
    rejected = [check for check in checks if check.outcome is CheckOutcome.REJECT]
    review = [check for check in checks if check.outcome is CheckOutcome.REVIEW]
    if rejected:
        state, reason_code = RepositoryState.REJECTED, rejected[0].reason_code
    elif review:
        state, reason_code = RepositoryState.PENDING_REVIEW, review[0].reason_code
    else:
        state, reason_code = RepositoryState.ELIGIBLE, "rules_passed"
    return EligibilityDecision(
        repository_id=repository.repository_id,
        license_spdx_id=repository.license_spdx_id,
        state=state,
        reason_code=reason_code,
        checks=checks,
        policy_version=policy.version,
    )
