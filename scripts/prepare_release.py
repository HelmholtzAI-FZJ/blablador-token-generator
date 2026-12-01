#!/usr/bin/env python3
"""Prepare the next release: bump every version and open the release pull request.

Run it from a checkout of `main` after describing the change under
`## [Unreleased]` in `CHANGELOG.md`:

    uv run python scripts/prepare_release.py 1.6.0

It renames that changelog section to `## [1.6.0] - <date>`, bumps
`pyproject.toml`, `app/__init__.py` and the chart's `version` and `appVersion`,
refreshes `uv.lock`, commits on `release/v1.6.0` and opens a pull request
titled `release: 1.6.0`. Merging it makes `auto-tag.yml` tag the merge commit
and start the release workflow.
"""

from __future__ import annotations

import argparse
import datetime
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PYPROJECT = Path("pyproject.toml")
APP_INIT = Path("app/__init__.py")
CHART = Path("helm/blablador-token-generator/Chart.yaml")
CHANGELOG = Path("CHANGELOG.md")
LOCKFILE = Path("uv.lock")

VERSION_RE = re.compile(r"\d+\.\d+\.\d+\Z")
UNRELEASED_RE = re.compile(
    r"^## \[Unreleased\][ \t]*\n(?P<body>.*?)(?=^## \[|\Z)",
    re.MULTILINE | re.DOTALL,
)


def parse_version(version: str) -> tuple[int, int, int]:
    if not VERSION_RE.match(version):
        raise SystemExit(f"Not a semantic version: {version!r} (expected X.Y.Z)")
    major, minor, patch = version.split(".")
    return int(major), int(minor), int(patch)


def replace_one(pattern: str, replacement: str, text: str, what: str) -> str:
    result, replaced = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if replaced != 1:
        raise SystemExit(f"Could not find {what} to update")
    return result


def current_version() -> str:
    text = (ROOT / PYPROJECT).read_text()
    match = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("pyproject.toml has no [project] version")
    return match.group(1)


def bump_pyproject(text: str, version: str) -> str:
    return replace_one(r'^version = "[^"]*"', f'version = "{version}"', text, "the project version")


def bump_app_init(text: str, version: str) -> str:
    return replace_one(
        r'^__version__ = "[^"]*"', f'__version__ = "{version}"', text, "__version__"
    )


def bump_chart(text: str, version: str) -> str:
    text = replace_one(r"^version: .*$", f"version: {version}", text, "the chart version")
    return replace_one(r"^appVersion: .*$", f'appVersion: "{version}"', text, "the chart appVersion")


def release_changelog(text: str, version: str, date: str) -> str:
    match = UNRELEASED_RE.search(text)
    if not match:
        raise SystemExit("CHANGELOG.md has no '## [Unreleased]' section")
    body = match.group("body").strip("\n")
    if not body.strip():
        raise SystemExit(
            "The '## [Unreleased]' section in CHANGELOG.md is empty; describe the "
            "release there before running this script"
        )
    section = f"## [Unreleased]\n\n## [{version}] - {date}\n\n{body}\n\n"
    return text[: match.start()] + section + text[match.end() :]


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=ROOT, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def run(*args: str) -> None:
    if subprocess.run(args, cwd=ROOT).returncode:
        raise SystemExit(f"{' '.join(args)} failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="new version, for example 1.6.0")
    parser.add_argument("--date", help="release date (default: today)")
    parser.add_argument("--dry-run", action="store_true", help="check and print, change nothing")
    parser.add_argument(
        "--no-push", action="store_true", help="commit on the branch without pushing or opening a PR"
    )
    args = parser.parse_args(argv)

    version = args.version.lstrip("v")
    date = args.date or datetime.date.today().isoformat()
    parse_version(version)
    previous = current_version()
    if parse_version(version) <= parse_version(previous):
        raise SystemExit(f"{version} is not newer than the current version {previous}")

    updates = {
        PYPROJECT: bump_pyproject((ROOT / PYPROJECT).read_text(), version),
        APP_INIT: bump_app_init((ROOT / APP_INIT).read_text(), version),
        CHART: bump_chart((ROOT / CHART).read_text(), version),
        CHANGELOG: release_changelog((ROOT / CHANGELOG).read_text(), version, date),
    }

    if args.dry_run:
        print(f"Would release {version} (current {previous}, dated {date}) and update:")
        for path in updates:
            print(f"  {path}")
        return 0

    if not shutil.which("uv"):
        raise SystemExit("uv is not installed")

    for path, text in updates.items():
        (ROOT / path).write_text(text)
    run("uv", "lock")
    run("uv", "lock", "--check")

    branch = f"release/v{version}"
    if git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main":
        if subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", branch], cwd=ROOT, capture_output=True
        ).returncode:
            git("switch", "-c", branch)
        else:
            git("switch", branch)

    git("add", *(str(path) for path in [*updates, LOCKFILE]))
    if not git("diff", "--cached", "--name-only").strip():
        raise SystemExit("Nothing to commit: the version is already prepared")
    git("commit", "-m", f"release: {version}")

    if args.no_push:
        print(f"Committed release: {version} on {git('rev-parse', '--abbrev-ref', 'HEAD').strip()}")
        return 0

    git("push", "--set-upstream", "origin", "HEAD")
    body = (
        f"Release {version}.\n\n"
        "- [ ] CI is green\n"
        "- [ ] The changelog section reads as intended\n\n"
        f"Merging tags `v{version}` and starts the release workflow."
    )
    run(
        "gh", "pr", "create", "--base", "main",
        "--title", f"release: {version}", "--body", body,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
