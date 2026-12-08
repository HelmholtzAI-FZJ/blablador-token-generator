"""A published release is handed to the GitOps repository automatically."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/release.yml"
IMAGES = (
    "blablador-token-generator",
    "blablador-token-generator-postgresql",
    "blablador-token-generator-redis",
)


def test_promotion_runs_after_the_release_is_published():
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["promote"]
    assert {"verify", "publish", "github-release"} <= set(job["needs"])
    assert job["environment"] == "release", "the cross-repository token belongs to the release environment"
    assert job["env"]["GITOPS_REPOSITORY"] == "HelmholtzAI-FZJ/blablador-k8s"


def test_promotion_hands_the_published_digests_to_the_gitops_repository():
    text = WORKFLOW.read_text()
    for image in IMAGES:
        assert f"digest {image}" in text, f"{image} is not promoted"
    assert './scripts/promote.sh "$TAG"' in text
    assert "promote/$TAG" in text
    assert '--head "promote/$TAG"' in text
    assert "GITOPS_TOKEN is not set" in text, "a missing token must fail visibly"


def test_release_refuses_to_build_without_the_release_credentials():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    assert "preflight" in jobs["build"]["needs"], "a missing token would only surface after publishing"
    preflight = jobs["preflight"]
    assert preflight["environment"] == "release"
    assert {"GITOPS_TOKEN", "JSC_REGISTRY_USER", "JSC_REGISTRY_TOKEN"} <= set(preflight["env"])
    assert "is not set in the release environment" in preflight["steps"][-1]["run"]


def test_registry_logins_are_retried():
    text = WORKFLOW.read_text()
    assert text.count("registry login attempt") == 2, "docker and helm logins must both retry"


def test_promotion_does_not_invent_a_pull_request():
    text = WORKFLOW.read_text()
    assert ".[0] // empty" in text, "an empty pr list must not look like a pull request in an unknown state"


def test_re_running_a_release_accepts_its_own_artifacts():
    text = WORKFLOW.read_text()
    assert "already holds $digest; skipping the push" in text
    assert "is already published with these image digests; skipping the push" in text
