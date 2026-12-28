"""Domain models returned by repository discovery."""

from dataclasses import dataclass
from datetime import datetime

# Largest integer that common databases, including SQLite, can store.
_MAX_INTEGER = 2**63 - 1


def _text(value: object) -> str | None:
    """Return non-blank text that can be encoded as UTF-8, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        # JSON escapes can produce lone surrogates, which cannot be stored.
        value.encode()
    except UnicodeEncodeError:
        return None
    return value


def _count(value: object) -> int | None:
    """Return a storable non-negative integer, or None.

    Booleans are integers in Python, so exclude them.
    """
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= _MAX_INTEGER:
        return value
    return None


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _timestamp(value: object) -> str | None:
    """Return the original text when it is a valid ISO 8601 timestamp, or None."""
    text = _text(value)
    if text is None:
        return None
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return None
    return text


@dataclass(frozen=True, slots=True)
class Repository:
    """Normalized metadata for a GitHub repository search result.

    Optional fields are None when GitHub does not provide a usable value, so that later
    selection rules can tell "unknown" apart from a real value such as False or zero.
    """

    repository_id: int
    full_name: str
    html_url: str
    description: str | None
    language: str | None
    stargazers_count: int
    forks_count: int
    updated_at: str | None
    default_branch: str | None
    license_spdx_id: str | None
    size_kb: int | None
    is_fork: bool | None
    is_archived: bool | None
    pushed_at: str | None
    topics: tuple[str, ...]

    @classmethod
    def from_api_item(cls, item: dict[str, object]) -> "Repository":
        """Normalize a GitHub Search API repository object."""
        repository_id = _count(item.get("id"))
        full_name = _text(item.get("full_name"))
        html_url = _text(item.get("html_url"))
        if not repository_id:
            raise ValueError("GitHub repository result is missing a valid numeric id")
        if full_name is None or html_url is None:
            raise ValueError("GitHub repository result is missing its name or URL")

        license_data = item.get("license")
        topics = item.get("topics")

        return cls(
            repository_id=repository_id,
            full_name=full_name,
            html_url=html_url,
            description=_text(item.get("description")),
            language=_text(item.get("language")),
            stargazers_count=_count(item.get("stargazers_count")) or 0,
            forks_count=_count(item.get("forks_count")) or 0,
            updated_at=_timestamp(item.get("updated_at")),
            default_branch=_text(item.get("default_branch")),
            license_spdx_id=(
                _text(license_data.get("spdx_id")) if isinstance(license_data, dict) else None
            ),
            size_kb=_count(item.get("size")),
            is_fork=_flag(item.get("fork")),
            is_archived=_flag(item.get("archived")),
            pushed_at=_timestamp(item.get("pushed_at")),
            topics=(
                tuple(topic for topic in map(_text, topics) if topic is not None)
                if isinstance(topics, list)
                else ()
            ),
        )


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Repositories returned by a search, and whether GitHub reported them as incomplete."""

    query: str
    repositories: tuple[Repository, ...]
    incomplete_results: bool
