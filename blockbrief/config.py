"""Environment config: load ``.env`` from the project root (dependency-free)."""
from __future__ import annotations

import os
import pathlib

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env(path: str | os.PathLike | None = None) -> dict:
    """Load ``path`` (default: project-root ``.env``) into ``os.environ``.

    Returns the mapping of variables this call actually set; existing
    environment variables always win over file values.
    """
    env_file = pathlib.Path(path) if path else PROJECT_ROOT / ".env"
    loaded: dict[str, str] = {}
    if not env_file.exists():
        return loaded
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip().strip('"').strip("'")
        if value and key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def require_env(key: str) -> str:
    """Return ``os.environ[key]`` or raise a clear, actionable error."""
    value = os.environ.get(key, "")
    if not value:
        raise RuntimeError(
            f"Missing required environment variable {key} — set it in .env "
            "(see .env.example) or export it before running."
        )
    return value


def env_or(key: str, default: str) -> str:
    """Return the env value for ``key`` or ``default`` when unset/empty."""
    return os.environ.get(key) or default
