"""Availability of the repository's example books for integration tests."""

from tbook import config, paths, template


def example_shown(slug: str = "example-monograph") -> bool:
    """Hidden books may have neither declarations nor their original commit in the live lock."""
    try:
        return (paths.BOOKS / slug).is_dir() and not config.load_site().hidden_by(slug)
    except config.ConfigError:
        return False
    finally:
        config.load_site.cache_clear()


def example_fixture(slug: str = "example-monograph") -> bool:
    """The source repository tests its own fixtures even in the hidden-books smoke."""
    return (paths.BOOKS / slug / "book.toml").is_file() and (
        example_shown(slug) or template._origin_repo(paths.ROOT).lower() == template.DEFAULT_REPO
    )
