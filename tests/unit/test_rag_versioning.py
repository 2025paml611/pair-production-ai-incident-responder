from pair.rag.versioning import is_exact_semver, is_older_valid_semver, parse_semver


def test_semver_2_0_0_ordering_and_validation() -> None:
    """Verify strict SemVer 2.0.0 ordering (1.10.0 > 1.2.0) and prerelease handling."""
    v_1_2 = parse_semver("1.2.0")
    v_1_10 = parse_semver("1.10.0")
    v_pre = parse_semver("1.10.0-alpha.1")
    assert v_1_2 is not None
    assert v_1_10 is not None
    assert v_pre is not None
    assert v_1_10 > v_1_2
    assert v_1_10 > v_pre

    assert is_exact_semver("1.10.0", "1.10.0") is True
    assert is_older_valid_semver("1.2.0", "1.10.0") is True
    assert is_older_valid_semver("1.10.0", "1.2.0") is False


def test_pep440_and_unversioned_strings_are_rejected_as_invalid_semver() -> None:
    """Verify PEP 440-only, unversioned, and malformed strings return None."""
    for raw in ["", "unversioned", "1.0.0.post1", "v1.0", "1.2", None]:
        assert parse_semver(raw) is None
        assert is_exact_semver(raw, "1.0.0") is False
        assert is_older_valid_semver(raw, "2.0.0") is False
