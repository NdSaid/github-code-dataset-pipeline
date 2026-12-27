"""Domain models returned by repository discovery."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Repository:
    """Normalized metadata for a GitHub repository search result."""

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

    @classmethod
    def from_api_item(cls, item: dict[str, object]) -> "Repository":
        """Normalize a GitHub Search API repository object."""
        license_data = item.get("license")
        license_spdx_id: str | None = None
        if isinstance(license_data, dict):
            spdx = license_data.get("spdx_id")
            if isinstance(spdx, str):
                license_spdx_id = spdx

        repository_id = item.get("id")
        full_name = item.get("full_name")
        html_url = item.get("html_url")
        if not isinstance(repository_id, int):
            raise ValueError("GitHub repository result is missing a valid numeric id")
        if not isinstance(full_name, str) or not isinstance(html_url, str):
            raise ValueError("GitHub repository result is missing its name or URL")

        description = item.get("description")
        language = item.get("language")
        updated_at = item.get("updated_at")
        default_branch = item.get("default_branch")
        stargazers_count = item.get("stargazers_count", 0)
        forks_count = item.get("forks_count", 0)

        return cls(
            repository_id=repository_id,
            full_name=full_name,
            html_url=html_url,
            description=description if isinstance(description, str) else None,
            language=language if isinstance(language, str) else None,
            stargazers_count=stargazers_count if isinstance(stargazers_count, int) else 0,
            forks_count=forks_count if isinstance(forks_count, int) else 0,
            updated_at=updated_at if isinstance(updated_at, str) else None,
            default_branch=default_branch if isinstance(default_branch, str) else None,
            license_spdx_id=license_spdx_id,
        )
