"""Typed configuration for GitHub repository discovery."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DiscoveryConfig:
    """Constraints and limits for a repository discovery run."""

    language: str | None = None
    min_stars: int | None = None
    pushed_after: str | None = None
    topic: str | None = None
    per_page: int = 100
    max_pages: int = 3

    def __post_init__(self) -> None:
        if self.min_stars is not None and self.min_stars < 0:
            raise ValueError("min_stars must be greater than or equal to zero")
        if not 1 <= self.per_page <= 100:
            raise ValueError("per_page must be between 1 and 100")
        if self.max_pages < 1:
            raise ValueError("max_pages must be greater than or equal to one")
        if self.pushed_after is not None:
            parts = self.pushed_after.split("-")
            if len(parts) != 3 or not all(part.isdigit() for part in parts):
                raise ValueError("pushed_after must use YYYY-MM-DD format")
            if len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
                raise ValueError("pushed_after must use YYYY-MM-DD format")
        if self.language is not None and not self.language.strip():
            raise ValueError("language must not be empty")
        if self.topic is not None and not self.topic.strip():
            raise ValueError("topic must not be empty")
