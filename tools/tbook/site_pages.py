"""Parse the page inputs read by the site assembler and the CI planner."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import config


@dataclass(frozen=True)
class SitePages:
    homepage: str = ""
    stylesheet: str = ""
    mounts: dict[str, str] = field(default_factory=dict)

    def sources(self) -> set[str]:
        """Repository paths read by the assembler, with a trailing slash for directory scopes."""
        return {source + "/" for source in self.mounts.values()} | ({self.homepage} if self.homepage else set())


def parse(options: dict) -> SitePages:
    """Read the portable path declarations shared by site assembly and the CI planner."""
    if not isinstance(options, dict):
        raise config.ConfigError("site.toml: site must be a table ([site])")

    def relative(value: Any, key: str, suffixes: tuple[str, ...] = ()) -> str:
        if (not isinstance(value, str) or any(not part or part.startswith(".") for part in value.split("/"))
                or any(char in "\\:?#%" or ord(char) < 32 or ord(char) == 127 for char in value)):
            raise config.ConfigError(f"site.toml: {key} must be a visible relative path, got {value!r}")
        if suffixes and not value.lower().endswith(suffixes):
            raise config.ConfigError(f"site.toml: {key} must end in {' or '.join(suffixes)}, got {value!r}")
        return value

    homepage = relative(options["homepage"], "site.homepage", (".html", ".htm")) if "homepage" in options else ""
    stylesheet = relative(options["stylesheet"], "site.stylesheet", (".css",)) if "stylesheet" in options else ""
    mounts = options.get("mounts", {})
    if not isinstance(mounts, dict):
        raise config.ConfigError("site.toml: site.mounts must be a table ([site.mounts])")
    return SitePages(homepage, stylesheet, {
        relative(route, "site.mounts route"): relative(source, f"site.mounts.{route}")
        for route, source in mounts.items()
    })
