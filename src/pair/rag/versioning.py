from __future__ import annotations

import semantic_version


def parse_semver(raw_version: str | None) -> semantic_version.Version | None:
    """Parse a strict Semantic Versioning 2.0.0 string, or return None if invalid/unversioned."""
    if not raw_version:
        return None
    cleaned = raw_version.strip()
    if not cleaned or cleaned.lower() in {"unversioned", "none", "null", "unknown"}:
        return None
    try:
        return semantic_version.Version(cleaned)
    except ValueError:
        return None


def is_exact_semver(candidate: str | None, target: str | None) -> bool:
    """Return True iff both strings are valid SemVer 2.0.0 and equal."""
    c_ver = parse_semver(candidate)
    t_ver = parse_semver(target)
    if c_ver is None or t_ver is None:
        return False
    return bool(c_ver == t_ver)


def is_older_valid_semver(candidate: str | None, target: str | None) -> bool:
    """Return True iff both are valid SemVer 2.0.0 and candidate < target."""
    c_ver = parse_semver(candidate)
    t_ver = parse_semver(target)
    if c_ver is None or t_ver is None:
        return False
    return bool(c_ver < t_ver)
