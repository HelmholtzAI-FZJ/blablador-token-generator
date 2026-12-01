import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "prepare_release", ROOT / "scripts" / "prepare_release.py"
)
prepare_release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare_release)


def test_versions_agree_after_bump():
    version = "9.9.9"
    pyproject = prepare_release.bump_pyproject((ROOT / "pyproject.toml").read_text(), version)
    app_init = prepare_release.bump_app_init((ROOT / "app/__init__.py").read_text(), version)
    chart = prepare_release.bump_chart(
        (ROOT / "helm/blablador-token-generator/Chart.yaml").read_text(), version
    )

    assert 'version = "9.9.9"' in pyproject
    assert '__version__ = "9.9.9"' in app_init
    assert "version: 9.9.9\n" in chart
    assert 'appVersion: "9.9.9"' in chart


def test_chart_bump_leaves_the_rest_alone():
    original = (ROOT / "helm/blablador-token-generator/Chart.yaml").read_text()
    bumped = prepare_release.bump_chart(original, "9.9.9")

    changed = [
        (before, after)
        for before, after in zip(original.splitlines(), bumped.splitlines())
        if before != after
    ]
    assert [before.split(":")[0] for before, _ in changed] == ["version", "appVersion"]


def test_unreleased_section_becomes_the_release():
    changelog = (
        "# Changelog\n\n"
        "## [Unreleased]\n\n"
        "### Added\n\n- Courses.\n\n"
        "## [1.5.0] - 2026-11-30\n\n- Older.\n"
    )

    released = prepare_release.release_changelog(changelog, "1.6.0", "2026-12-01")

    assert released.index("## [Unreleased]") < released.index("## [1.6.0] - 2026-12-01")
    assert released.index("## [1.6.0] - 2026-12-01") < released.index("## [1.5.0] - 2026-11-30")
    assert "### Added\n\n- Courses." in released
    assert "- Older." in released


def test_empty_unreleased_section_is_refused():
    changelog = "# Changelog\n\n## [Unreleased]\n\n## [1.5.0] - 2026-11-30\n\n- Older.\n"

    with pytest.raises(SystemExit):
        prepare_release.release_changelog(changelog, "1.6.0", "2026-12-01")


def test_missing_unreleased_section_is_refused():
    with pytest.raises(SystemExit):
        prepare_release.release_changelog("# Changelog\n", "1.6.0", "2026-12-01")


@pytest.mark.parametrize("version", ["1.6", "v1.6.0", "1.6.0-rc1", "1.6.0 "])
def test_invalid_versions_are_refused(version):
    with pytest.raises(SystemExit):
        prepare_release.parse_version(version)
