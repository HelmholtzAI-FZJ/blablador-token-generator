"""A release rebuilds a datastore image only when its inputs changed."""
import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "helm/blablador-token-generator/tests/release_scope.py"

_spec = importlib.util.spec_from_file_location("release_scope", SCRIPT)
scope = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scope)


def test_the_application_is_built_by_every_release():
    result = scope.plan("v1.1.0", previous_release=lambda tag: "v1.0.0", changed=lambda *args: False)
    assert [image["name"] for image in result["build"]["include"]] == ["blablador-token-generator"]
    assert result["unchanged"] == "PostgreSQL and Redis"


def test_only_the_datastore_whose_dockerfile_changed_is_rebuilt():
    def changed(previous, tag, path):
        return path.endswith("Dockerfile.redis")

    result = scope.plan("v1.1.0", previous_release=lambda tag: "v1.0.0", changed=changed)
    assert [image["name"] for image in result["build"]["include"]] == [
        "blablador-token-generator", "blablador-token-generator-redis"]
    assert result["publish"] == {"name": ["blablador-token-generator", "blablador-token-generator-redis"]}
    assert result["unchanged"] == "PostgreSQL"


def test_a_forced_rebuild_builds_the_datastores_too():
    result = scope.plan("v1.1.0", True, previous_release=lambda tag: "v1.0.0", changed=lambda *args: False)
    assert len(result["build"]["include"]) == 3
    assert result["unchanged"] == ""


def test_the_first_release_builds_everything():
    result = scope.plan("v1.0.0", previous_release=lambda tag: "")
    assert len(result["build"]["include"]) == 3


def test_outputs_match_the_github_actions_format(tmp_path):
    output = tmp_path / "out"
    scope.write_outputs(
        scope.plan("v1.1.0", previous_release=lambda tag: "v1.0.0", changed=lambda *args: False), str(output))
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert set(values) == {"build", "publish", "unchanged"}
    assert json.loads(values["build"]) == {"include": [{"name": "blablador-token-generator", "dockerfile": "Dockerfile"}]}
    assert values["unchanged"] == "PostgreSQL and Redis"


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _release_repo(tmp_path, redis_change):
    files = tmp_path / "helm/blablador-token-generator/files"
    files.mkdir(parents=True)
    (files / "Dockerfile.postgresql").write_text("FROM postgres:16-alpine\n")
    (files / "Dockerfile.redis").write_text("FROM redis:8-alpine\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "test")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "v1.0.0")
    _git(tmp_path, "tag", "v1.0.0")
    if redis_change:
        (files / "Dockerfile.redis").write_text("FROM redis:8.1-alpine\n")
    else:
        (tmp_path / "app.py").write_text("print('release')\n")
        _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qam", "v1.1.0")
    _git(tmp_path, "tag", "v1.1.0")
    return tmp_path


def test_an_application_release_without_datastore_changes_rebuilds_nothing_else(tmp_path, monkeypatch):
    _release_repo(tmp_path, redis_change=False)
    monkeypatch.chdir(tmp_path)
    result = scope.plan("v1.1.0")
    assert [image["name"] for image in result["build"]["include"]] == ["blablador-token-generator"]
    assert result["unchanged"] == "PostgreSQL and Redis"


def test_a_datastore_dockerfile_change_is_detected_against_the_previous_tag(tmp_path, monkeypatch):
    _release_repo(tmp_path, redis_change=True)
    monkeypatch.chdir(tmp_path)
    result = scope.plan("v1.1.0")
    assert [image["name"] for image in result["build"]["include"]] == [
        "blablador-token-generator", "blablador-token-generator-redis"]
    assert result["unchanged"] == "PostgreSQL"
