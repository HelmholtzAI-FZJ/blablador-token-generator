# GitOps (Argo CD)

The production deployment is delivered by Argo CD from the private
[`blablador-k8s`](https://github.com/HelmholtzAI-FZJ/blablador-k8s) repository.
This repository stays the source of the chart and the images; the GitOps
repository pins both and carries the environment-specific values, the sealed
Secrets and the certificates. After the cut-over, `kubectl` and `helm upgrade`
are break-glass tools, not the normal path.

## Repository layout

```text
apps/token-generator/
  application.yml            # Argo CD Application (three sources)
  values.yaml                # chart values: digests, hosts, policies
  manifests/sealed/          # SealedSecrets (ciphertext only)
  manifests/tls/             # cert-manager Certificates and Issuers
bootstrap/
  root.yaml                  # app-of-apps that owns every Application
  project.yaml               # AppProject scope for that root
argocd/projects/
  token-generator.yaml       # AppProject: what the app may deploy
```

`manifests/` is a separate Argo CD source with `directory.recurse: true`. A
`ref: values` source is never rendered itself; it only provides `$values` to
the Helm source, which is why the manifests need their own source entry and why
`values.yaml` must stay outside `manifests/`.

The chart is referenced by release tag:

```yaml
sources:
  - repoURL: https://github.com/HelmholtzAI-FZJ/blablador-token-generator.git
    targetRevision: vX.Y.Z   # release tag, moved by the promotion
    path: helm/blablador-token-generator
    helm:
      releaseName: tokens
      valueFiles:
        - $values/apps/token-generator/values.yaml
```

`releaseName: tokens` is part of the data model: the service names, database
URL and Redis URI are derived from it and must not change.

## What belongs in Git

| In Git | Never in Git |
| --- | --- |
| Chart version, image digests | Plaintext Secret values |
| Hosts, policies, replica count | The Sealed Secrets sealing key |
| SealedSecret manifests | `kubeconfig`, registry credentials |
| `Application` and `AppProject` | Local overrides, `--set` flags |

## Sealing a Secret

The controller runs in `kube-system` as `sealed-secrets-controller`. Seal
against its certificate, not against a copy you believe is current:

```bash
kubeseal --fetch-cert \
    --controller-name sealed-secrets-controller \
    --controller-namespace kube-system > /tmp/sealed-secrets.pem

kubectl -n token-generator create secret generic tokens-config \
    --from-file=config.yaml=config.yaml --dry-run=client -o yaml \
  | kubeseal --cert /tmp/sealed-secrets.pem --format yaml \
  > apps/token-generator/manifests/sealed/tokens-config.yaml
```

Commit the result and let Argo CD sync. The default `strict` scope binds a
SealedSecret to its name and namespace; renaming either means re-sealing.

!!! danger "Back up the sealing key"
    Without the controller's private key, every SealedSecret in Git is
    undecryptable. Keep a GPG-encrypted export of the key Secret off the
    cluster (and off Git), and test the restore on a scratch cluster. Rotating
    the key does not re-encrypt existing SealedSecrets by itself; re-encrypt
    them while both keys are loaded.

## Changing a value

1. Edit the plaintext in your secret store, never in a file tracked by Git.
2. Re-seal the Secret and commit it together with any change to
   `secretRevision` in `values.yaml`.
3. Open a pull request; merging it is the deployment.

`secretRevision` is name-only from Helm's point of view: it annotates the pod
template, so bumping it rolls the pods that need the new values. Updating a
Secret without bumping it leaves the running pods on the old content.

## Promotion

A release is one commit that moves the chart tag and the image digests that
changed:

```yaml
# apps/token-generator/values.yaml
image:
  digest: sha256:…           # application: new in every release
postgresql:
  image:
    digest: sha256:…         # hardened PostgreSQL: only when it was rebuilt
redis:
  image:
    digest: sha256:…         # hardened Redis: only when it was rebuilt

# apps/token-generator/application.yml
targetRevision: v1.7.0
```

Never point `targetRevision` at a branch for the chart, and never deploy by
tag or `latest`: the digest is what was scanned and attested.

The release workflow opens this pull request by itself once the images and the
GitHub release are published: it downloads the digest artifacts, checks out
`blablador-k8s`, runs its `scripts/promote.sh token-generator <tag>
image=<app> postgresql=<postgresql> redis=<redis>` and pushes the branch
`promote/vX.Y.Z`. Re-running a release updates the same branch and pull
request; once the promotion is merged, a re-run reports that the cluster
already declares the tag and opens nothing.

The application image is rebuilt for every release. The hardened PostgreSQL and
Redis images are only rebuilt when their Dockerfile (or its base image) changed
since the previous release, and the promotion passes `-` for them in that case,
so their pinned digest — and their pods — stay as they are. A re-run can force
a rebuild with `gh workflow run release.yml --ref main -f tag=vX.Y.Z -f
rebuild_datastores=true`.

The job needs `GITOPS_TOKEN` in the `release` environment: a fine-grained
personal access token with contents and pull requests write on
`blablador-k8s`. The workflow refuses to build without it, so a missing token
stops the release instead of leaving a published version undeployed.

If the promotion fails after the images are published, re-run the release from
`main` (`gh workflow run release.yml --ref main -f tag=vX.Y.Z`): the publish and
chart jobs reuse the images and chart already published for that tag, then
finish the GitHub release and the promotion. A published version is never
overwritten.

Review the promotion pull request against the release notes, preview it with
`argocd app diff token-generator`, and merge. Roll back by reverting the
commit.

Every Application object is owned by `blablador-root`, an app-of-apps that
syncs `apps/*/application.yml` into the `argocd` namespace. A change to the
Application itself (chart tag, sources, sync policy) therefore lands by merging,
like every other change: the root applies it and the child app re-renders.

The root is the one object created by hand, once per cluster, after Argo CD
itself is installed:

```bash
kubectl apply -f bootstrap/project.yaml
kubectl apply -f bootstrap/root.yaml
```

Do not `kubectl apply` an Application afterwards. It would be overwritten by the
root on its next sync, and a difference between Git and the cluster is exactly
the drift this setup removes. Keep write access to `bootstrap/` and
`apps/*/application.yml` restricted: those files grant deploy rights over
everything Argo CD can reach.

## Prune and protected objects

Auto-sync with self-heal is enabled: a manual change to a live object is
reconciled back to Git. Prune is separate — it deletes objects that were in Git
and no longer are.

State that must outlive a prune carries an object-level exception:

```yaml
metadata:
  annotations:
    helm.sh/resource-policy: keep                   # survives Application deletion
    argocd.argoproj.io/sync-options: Prune=false    # survives a sync prune
```

The chart sets both on the backup PVC and on the SQLite PVC. `Prune=false` is
an exemption, not an enablement: pruning may stay on globally while the dumps
are never deleted. The PostgreSQL data PVC needs no annotation — it comes from
`volumeClaimTemplates` and never appears in the rendered manifests.

Pruning is on: the annotation was verified on the live backup PVC before
`syncPolicy.automated.prune` was set to `true`.

Enabling `prune: true` before such an annotation is live on the object makes
the next `postgresql.backup.enabled: false` destroy the backups. Order matters:

1. release the chart with the annotation,
2. bump `targetRevision`, sync, and verify the annotation on the live PVC,
3. only then set `syncPolicy.automated.prune: true`.

A protected object that is removed from Git still exists in the cluster, so the
Application reports `OutOfSync` until you either keep it deliberately or delete
it by hand. That is the intended trade-off.

## Restore drill

Self-heal would recreate pods and revert the scale-down that a restore needs,
so suspend automation first. Follow [Backups and restore](../operations/backups.md)
for the restore itself.

```bash
argocd app set token-generator --sync-policy none

# … restore the database and the PVC …

argocd app set token-generator --sync-policy automated --self-heal
argocd app get token-generator --refresh
```

Re-enable auto-sync only after the restored state is what Git describes.
Anything changed while automation was off is reverted on the next reconcile.

## Break-glass and disaster recovery

- Manual changes: disable auto-sync, edit, verify, re-enable. Unrecorded
  `kubectl` edits are reverted, so record them in Git before re-enabling.
- Suspicious sync: disable auto-sync, then inspect with `argocd app diff`,
  `argocd app history` and the live object's `argocd.argoproj.io/tracking-id`.
- Cluster rebuild: install Argo CD, install Sealed Secrets (pinned chart
  version), restore the sealing key, then apply `argocd/projects/` and
  `apps/token-generator/application.yml`. Certificates are reissued by
  cert-manager; nothing in Git is secret plaintext.

For a deployment without Argo CD (a test cluster, an air-gapped site), the
direct Helm path in [Kubernetes](kubernetes.md) still applies; the two must not
manage the same release at the same time.
