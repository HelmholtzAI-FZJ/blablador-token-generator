"""Decide which images a release has to build.

The application image changes with every release. The hardened PostgreSQL and
Redis images only change when their Dockerfile does: rebuilding them anyway
publishes a new digest for the same image, and that digest alone restarts the
database on an application deploy. A re-run can still ask for a rebuild.

Usage (writes GitHub Actions outputs to OUTPUT):

    release_scope.py TAG [true|false] OUTPUT
"""
import json
import subprocess
import sys

DOCKERFILES = "helm/blablador-token-generator/files"

IMAGES = (
    ("image", "the application", {"name": "blablador-token-generator", "dockerfile": "Dockerfile"}),
    ("postgresql", "PostgreSQL", {"name": "blablador-token-generator-postgresql",
                                  "dockerfile": f"{DOCKERFILES}/Dockerfile.postgresql"}),
    ("redis", "Redis", {"name": "blablador-token-generator-redis",
                        "dockerfile": f"{DOCKERFILES}/Dockerfile.redis"}),
)


def previous_release(tag: str) -> str:
    """The release before TAG, or an empty string for the first one."""
    result = subprocess.run(
        ["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", f"{tag}^"],
        capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def changed(previous: str, tag: str, path: str) -> bool:
    if not previous:
        return True
    return subprocess.run(["git", "diff", "--quiet", previous, tag, "--", path]).returncode != 0


def plan(tag: str, force: bool = False, *, changed=changed, previous_release=previous_release) -> dict:
    previous = previous_release(tag)
    build, unchanged = [], []
    for section, label, image in IMAGES:
        if section == "image" or force or changed(previous, tag, image["dockerfile"]):
            build.append(image)
        else:
            unchanged.append(label)
    return {
        "build": {"include": build},
        "publish": {"name": [image["name"] for image in build]},
        "unchanged": " and ".join(unchanged),
    }


def write_outputs(result: dict, output: str) -> None:
    with open(output, "a") as handle:
        for key, value in result.items():
            handle.write(f"{key}={value if isinstance(value, str) else json.dumps(value)}\n")


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: release_scope.py TAG [true|false] OUTPUT", file=sys.stderr)
        return 2
    tag, force, output = argv[1:]
    write_outputs(plan(tag, force.strip().lower() == "true"), output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
