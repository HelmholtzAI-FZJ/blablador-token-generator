# Development

## Layout

```text
app/
  main.py            routes for pages, sign-in, logout; middleware setup
  auth.py            OAuth, sessions, passwords, token hashing
  api/               token management, validation and administration APIs
  config.py          configuration model and production checks
  database.py        engine, locking helpers, startup
  migrate.py         schema migration runner and CLI
  migrations/        Alembic environment and revisions
  manage.py          operator commands
  admission.py, body_limit.py, error_safety.py,
  security_headers.py, access_log.py   ASGI middleware
  templates/, static/  pages and their scripts (no inline JavaScript)
tests/               pytest suite
helm/                Helm chart, hardened datastore images, chart tests
docs/                this documentation (MkDocs)
security_audit/      October 2026 audit record
```

## Tests and checks

```bash
uv sync --frozen --all-extras
uv run pytest                                   # SQLite
uv run --only-group lint ruff check .           # lint
uv run python helm/blablador-token-generator/tests/security_render.py
uv run python helm/blablador-token-generator/tests/container_risk_gate.py --self-test
```

The tests use their own configuration (`tests/config.test.yaml`), synthetic
keys and a throwaway SQLite database. To run them against PostgreSQL, point
`TEST_DATABASE_URL` at a **disposable** database (tests create and drop
tables):

```bash
docker run -d --rm --name tg-test-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=tokens \
    -p 127.0.0.1:55432:5432 postgres:16-alpine
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/tokens uv run pytest
```

HTTP tests use `with TestClient(app) as client:` so that one event loop
serves the whole test; asyncpg connections cannot move between loops.

## Changing the database schema

1. Change the models in `app/models.py`.
2. Generate a revision with the next number and review it:

    ```bash
    APP_ENVIRONMENT=development uv run alembic revision --autogenerate --rev-id 0003 -m "describe the change"
    ```

3. Make it safe for a rolling upgrade: the previous release must keep working
   while the migration runs and until all pods are replaced. Add columns as
   nullable or with a server default, build indexes `CONCURRENTLY` inside
   `op.get_context().autocommit_block()` on PostgreSQL, and remove columns
   only in a later release. Statements that take exclusive locks (most
   `ALTER TABLE`) should set a short `lock_timeout` themselves: while they
   wait, they block other queries on the table, and migration connections
   otherwise allow 30 seconds.
4. `tests/test_migrations.py` fails until the migrations produce exactly the
   models' schema; run it on both SQLite and PostgreSQL.

## Continuous integration

Every push and pull request runs:

- lint (ruff), a JavaScript syntax check and a lockfile check;
- the test suite on SQLite and on PostgreSQL 16;
- `pip-audit` on the locked production dependencies;
- the Helm render tests, `helm lint`, and Kubernetes schema validation of the
  rendered chart;
- builds of the application, PostgreSQL and Redis images with a full
  vulnerability scan and SBOM each, failing on high or critical findings that
  have no current [risk assessment](security.md#security-audit), on secrets in
  an image, and on an operating system past its end of support (the
  PostgreSQL and Redis servers, built from source, are scanned with Grype as
  well, since Trivy sees only Alpine packages);
- a strict documentation build.

Tools are pinned: Python tools (ruff, pip-audit) through `uv.lock`, scanner
images by digest, Helm by checksum, actions by commit. Scanners run in
containers that see only the image under test, and no cache is shared
between runs.

Dependabot proposes updates for Python packages, base images and actions
every week, after a week's cooldown. It does not see the scanner and build
tool images in the workflows (`TRIVY_IMAGE`, `GRYPE_IMAGE`, `SKOPEO_IMAGE`,
buildkit, binfmt, the SBOM scanner), the Helm version and checksum, or the
kubeconform digest: update those by hand, for example when a release scans
with an outdated Trivy.

## Pull requests

Squash merging makes the pull request title the commit message, so it must be
a [Conventional Commit](https://www.conventionalcommits.org/), for example
`feat(courses): single-use invitations` or `fix(tokens): keep revocation
evidence`. The `PR title` workflow checks it on every pull request and checks
it again when the title is edited. It accepts the types the release notes and
version bumps understand: `feat`, `fix`, `deps`, `perf`, `revert`, `security`,
`docs`, `chore`, `ci`, `build`, `refactor`, `test` and `style`.

## Releases

Conventional commit messages decide the next version: `feat` bumps the minor,
`fix` and `deps` the patch, and `chore`, `ci`, `docs`, `test`, `build` and
`refactor` do not bump on their own. Pull requests are squash-merged, so the
pull request title is the commit message.

release-please reads those commits and keeps a `chore: release X.Y.Z` pull
request open that bumps `pyproject.toml`, `app/__init__.py`, the chart's
`version` and `appVersion` and `CHANGELOG.md`. The `Release PR lockfile`
workflow refreshes `uv.lock` in that pull request (uv rewrites the file without
comments, so release-please cannot update it in place). Merging the release
pull request creates the `vX.Y.Z` tag and the GitHub release, and starts the
release workflow, which publishes the images and the chart, adds the digests
and scan results to that release and then opens the promotion pull request in
`blablador-k8s`.

The version in `pyproject.toml`, `app/__init__.py`, the chart's `version` and
`appVersion`, and `uv.lock` are always equal; a test and the release workflow
check it.

One-time setup: create a fine-grained personal access token with contents and
pull requests write and store it as the `RELEASE_PLEASE_TOKEN` secret. Without
it the workflow fails on purpose: a release pull request created with
`GITHUB_TOKEN` starts no workflow runs, so its required checks never report and
it could never merge. The tag pushed with the token starts the release workflow
by itself.

To publish a tag again, dispatch the workflow on it:

```bash
gh workflow run release.yml --ref v1.6.0
```

The release workflow refuses tags on commits that are not on `main` or whose
CI did not pass (it waits up to 20 minutes for CI on that commit). It builds
the three images once for `linux/amd64` and `linux/arm64` into OCI archives
(no build cache), scans and gates every architecture of those archives in a
job without credentials, and pushes exactly the scanned bytes from a job in
the `release` environment to
`registry.jsc.fz-juelich.de/kaas/rke2-clusters/blablador/blablador-token-generator{,-postgresql,-redis}`
(tags `X.Y.Z` and `X.Y`), with SBOM and provenance attestations. A tag that is
already published is reused instead of rebuilt, so re-running an interrupted
release finishes it without overwriting anything. Dispatching it with
`-f amd64_only=true` leaves out `linux/arm64`, for example while an arm64
package lacks a security fix; that version then has no arm64 images. It publishes
the chart to `oci://registry.jsc.fz-juelich.de/kaas/rke2-clusters/blablador/charts`
and completes the GitHub release with the changelog section, the image digests,
the scan results and the command to verify an image's attestation. Publishing
needs the secrets `JSC_REGISTRY_USER` and `JSC_REGISTRY_TOKEN` (a GitLab deploy
token with `read_registry` and `write_registry`) in the `release` environment;
it has no required reviewers, so a merged release pull request publishes
without further approval.

The final `promote` job turns the published digests into a deployment: it
checks out the private `blablador-k8s` repository on `main`, runs that
repository's `scripts/promote.sh` with the tag and the digests that changed
(`-` for a datastore image this release did not rebuild), and opens the branch
`promote/vX.Y.Z` as a pull request. Review the digests against the
release notes and merge; Argo CD syncs `main`, so the merge is the deployment.
Reverting the commit rolls back. Re-running a release force-updates the same
branch and pull request, and does nothing once the promotion is on `main`.

The promotion needs `GITOPS_TOKEN` in the `release` environment: a fine-grained
personal access token with contents and pull requests write on
`blablador-k8s`. A preflight job checks it, together with the registry
credentials, before anything is built. If one is missing the run stops with the
tag already created but nothing published or deployed; add the credential and
dispatch the workflow again for that tag.

The repository rulesets protect the release path. `main` takes changes only
through a pull request with a conventional title, merged by squash (so the
history stays linear) after `lint`, `test`, `chart`, `docs`, `image`,
`datastore-images (postgresql)`, `datastore-images (redis)` and `conventional`
passed; the branch cannot be force-pushed or deleted. The `release tags`
ruleset stops a published `v*` tag from being moved or deleted.

## Documentation

```bash
uv run --only-group docs mkdocs serve      # http://127.0.0.1:8000
```

Pushes to `main` that touch `docs/`, `mkdocs.yml` or `CHANGELOG.md` publish
the site to GitHub Pages.
