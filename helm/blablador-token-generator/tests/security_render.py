import copy
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import yaml

CHART = Path(__file__).resolve().parents[1]
ROOT = CHART.parents[1]


def render(values: dict, valid: bool = True, release: str = "security-test") -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="token-generator-chart-test-") as directory:
        value_file = Path(directory) / "values.yaml"
        value_file.write_text(yaml.safe_dump(values))
        result = subprocess.run(
            ["helm", "template", release, str(CHART), "-f", str(value_file)],
            capture_output=True,
            text=True,
        )
    if not valid:
        assert result.returncode != 0, "Unsafe values unexpectedly rendered"
        return []
    assert result.returncode == 0, result.stderr
    return [resource for resource in yaml.safe_load_all(result.stdout) if resource]


def index(resources: list[dict]) -> dict[tuple[str, str], dict]:
    return {(resource["kind"], resource["metadata"]["name"]): resource for resource in resources}


def test_chart() -> None:
    values = {
        "image": {"tag": "reviewed-release"},
        "config": {
            "app": {
                "secret_key": "s" * 64,
                "token_hash_key": "h" * 64,
                "jwt_expiration_hours": 2,
                "admin_jwt_expiration_hours": 1,
                "max_body_bytes": 1024,
                "body_timeout_seconds": 3.0,
                "max_concurrent_requests": 16,
                "readiness_timeout_seconds": 1.0,
                "log_level": "WARNING",
            },
            "local": {"enabled": True, "max_concurrent_password_operations": 2},
        },
        "postgresql": {"image": {"tag": "reviewed-postgres-release"}, "password": "p" * 64, "adminPassword": "a" * 64, "tls": {"existingSecret": "postgres-tls"}},
        "redis": {"image": {"tag": "reviewed-redis-release"}, "password": "r" * 64, "tls": {"existingSecret": "redis-tls"}},
        "forwardedAllowIps": "192.0.2.1",
        "networkPolicy": {
            "app": {
                "from": [{"ipBlock": {"cidr": "192.0.2.1/32"}}],
                "egress": {"extraRules": [{"to": [{"ipBlock": {"cidr": "192.0.2.2/32"}}], "ports": [{"port": 443, "protocol": "TCP"}]}]},
            }
        },
    }
    resources = render(values)
    name = "security-test-blablador-token-generator"
    mapped = index(resources)
    app = mapped[("Deployment", name)]
    pg = mapped[("StatefulSet", name + "-postgresql")]
    redis = mapped[("Deployment", name + "-redis")]
    config = yaml.safe_load(mapped[("Secret", name + "-config")]["stringData"]["config.yaml"])
    for key, value in values["config"]["app"].items():
        assert config["app"][key] == value
    assert config["local"]["enabled"] is True
    assert config["database"]["ssl_ca_file"] == "/app/tls/postgresql/ca.crt"
    for workload in (app, pg, redis):
        pod = workload["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        container = pod["containers"][0]
        assert container["securityContext"]["readOnlyRootFilesystem"] is True
        assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert app["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"] == "/readyz"
    assert mapped[("NetworkPolicy", name)]["spec"]["policyTypes"] == ["Ingress", "Egress"]
    assert "noeviction" in redis["spec"]["template"]["spec"]["containers"][0]["args"]
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION" in mapped[("ConfigMap", name + "-postgresql-init")]["data"]["10-runtime-role.sh"]
    assert mapped[("Secret", name + "-redis")]["stringData"]["storage-uri"].startswith("rediss://")
    pull = copy.deepcopy(values)
    pull.update(imagePullSecrets=[{"name": "global"}])
    pull["postgresql"].update(imagePullSecrets=[{"name": "pg"}, {"name": "global"}], backup={"enabled": True})
    pull["redis"].update(imagePullSecrets=[{"name": "redis"}])
    pulled = index(render(pull))

    def pull_secrets(resource: dict, path: tuple) -> list:
        spec = resource
        for step in path:
            spec = spec[step]
        return [entry["name"] for entry in spec.get("imagePullSecrets", [])]

    pod_path = ("spec", "template", "spec")
    assert pull_secrets(pulled[("Deployment", name)], pod_path) == ["global"]
    assert pull_secrets(pulled[("StatefulSet", name + "-postgresql")], pod_path) == ["global", "pg"]
    assert pull_secrets(pulled[("Deployment", name + "-redis")], pod_path) == ["global", "redis"]
    backup_job = next(
        resource for resource in pulled.values()
        if resource["kind"] == "CronJob" and resource["metadata"]["name"].endswith("-postgresql-backup")
    )
    assert pull_secrets(
        backup_job, ("spec", "jobTemplate", "spec", "template", "spec"),
    ) == ["global", "pg"]

    reminders = copy.deepcopy(values)
    reminders["imagePullSecrets"] = [{"name": "global"}]
    reminders["expiryReminders"] = {"enabled": True}
    reminders["smtpPasswordSecret"] = "smtp-credentials"
    reminded = index(render(reminders))
    reminder_job = next(
        resource for resource in reminded.values()
        if resource["kind"] == "CronJob" and resource["metadata"]["name"].endswith("-expiry-reminders")
    )
    reminder_template = reminder_job["spec"]["jobTemplate"]["spec"]["template"]
    reminder_pod = reminder_template["spec"]
    reminder_container = reminder_pod["containers"][0]
    assert reminder_container["command"] == ["python", "-m", "app.manage", "notify-expiring-tokens"]
    assert reminder_container["securityContext"]["readOnlyRootFilesystem"] is True
    assert [entry["name"] for entry in reminder_pod["imagePullSecrets"]] == ["global"]
    # It carries the application labels to satisfy the NetworkPolicy, so the
    # readiness gate must keep it out of the Service endpoints.
    assert reminder_pod["readinessGates"], "reminder pod would receive user traffic"
    assert reminder_template["metadata"]["labels"]["app.kubernetes.io/name"] == "blablador-token-generator"
    smtp_env = next(entry for entry in reminder_container["env"] if entry["name"] == "SMTP_PASSWORD")
    assert smtp_env["valueFrom"]["secretKeyRef"] == {"name": "smtp-credentials", "key": "password"}
    reminded_app = reminded[("Deployment", name)]["spec"]["template"]["spec"]["containers"][0]
    assert "SMTP_PASSWORD" in [entry["name"] for entry in reminded_app["env"]]

    purging = copy.deepcopy(values)
    purging["coursePurge"] = {"enabled": True}
    purge_job = next(
        resource for resource in index(render(purging)).values()
        if resource["kind"] == "CronJob" and resource["metadata"]["name"].endswith("-course-purge")
    )
    purge_pod = purge_job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    purge_container = purge_pod["containers"][0]
    assert purge_container["command"] == ["python", "-m", "app.manage", "purge-course-tokens"]
    assert purge_container["securityContext"]["readOnlyRootFilesystem"] is True
    assert purge_pod["readinessGates"], "purge pod would receive user traffic"
    assert "SMTP_PASSWORD" not in [entry["name"] for entry in purge_container["env"]]
    assert not any(resource["metadata"]["name"].endswith("-course-purge") for resource in render(values))

    rotated = copy.deepcopy(values)
    rotated["postgresql"]["password"] = "P" * 64
    rotated["redis"]["password"] = "R" * 64
    after = index(render(rotated))
    for key in (("Deployment", name), ("StatefulSet", name + "-postgresql"), ("Deployment", name + "-redis")):
        assert mapped[key]["spec"]["template"] != after[key]["spec"]["template"]
    external = copy.deepcopy(values)
    external.update(configExistingSecret="app-config", secretRevision="rotated-2")
    external["postgresql"].update(existingSecret="pg-credentials", password="", adminPassword="")
    external["redis"].update(existingSecret="redis-credentials", password="")
    external["config"]["app"].update(secret_key="", token_hash_key="")
    assert all(resource["kind"] != "Secret" for resource in render(external))
    pinned = copy.deepcopy(values)
    pinned["image"]["digest"] = "sha256:" + "0" * 64
    pinned_app = index(render(pinned))[("Deployment", name)]
    assert "@sha256:" in pinned_app["spec"]["template"]["spec"]["containers"][0]["image"]
    for mutation in (
        {"image": {"tag": "latest"}},
        {"forwardedAllowIps": "*"},
        {"forwardedAllowIps": "10.0.0.0/8"},
        {"networkPolicy": {"app": {"enabled": False}}},
        {"networkPolicy": {"app": {"from": [{"namespaceSelector": {}}]}}},
        {"networkPolicy": {"app": {"egress": {"extraRules": [{}]}}}},
        {"postgresql": {"tls": {"enabled": False}}},
        {"postgresql": {"username": "token_admin"}},
        {"postgresql": {"password": "a" * 64}},
        {"postgresql": {"existingSecret": "opaque-credentials", "username": "token_admin"}},
        {"redis": {"tls": {"enabled": False}}},
        {"databaseBackend": "sqlite"},
    ):
        unsafe = copy.deepcopy(values)
        def merge(target: dict, changes: dict) -> None:
            for key, value in changes.items():
                if isinstance(value, dict):
                    merge(target.setdefault(key, {}), value)
                else:
                    target[key] = value
        merge(unsafe, mutation)
        render(unsafe, valid=False)
    render({}, valid=False)
    print("Helm security rendering checks passed")


def test_operations() -> None:
    values = yaml.safe_load((CHART / "ci" / "test-values.yaml").read_text())
    name = "security-test-blablador-token-generator"
    mapped = index(render(values))
    pod = mapped[("Deployment", name)]["spec"]["template"]["spec"]
    container = pod["containers"][0]
    environment = {item["name"]: item.get("value") for item in container["env"]}
    assert pod["terminationGracePeriodSeconds"] == 30
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]
    assert environment["GRACEFUL_SHUTDOWN_SECONDS"] == "20"

    backup_name = "security-test-blablador-token-gene-postgresql-backup"
    backup = mapped[("CronJob", backup_name)]
    assert backup["spec"]["concurrencyPolicy"] == "Forbid"
    job = backup["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    assert job["automountServiceAccountToken"] is False
    assert job["securityContext"]["runAsUser"] == 70
    assert job["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    job_container = job["containers"][0]
    assert job_container["securityContext"]["readOnlyRootFilesystem"] is True
    assert job_container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    job_env = {item["name"]: item for item in job_container["env"]}
    assert job_env["PGSSLMODE"]["value"] == "verify-full"
    assert job_env["PGUSER"]["value"] == "tokens", "backups use the runtime role, not the administrator"
    assert job_env["PGPASSWORD"]["valueFrom"]["secretKeyRef"]["key"] == "password"
    claim = mapped[("PersistentVolumeClaim", backup_name)]["metadata"]["annotations"]
    assert claim["helm.sh/resource-policy"] == "keep"
    assert claim["argocd.argoproj.io/sync-options"] == "Prune=false", "a GitOps prune would delete the dumps"
    database_policy = mapped[("NetworkPolicy", name + "-postgresql")]["spec"]["ingress"][0]["from"]
    backup_labels = backup["spec"]["jobTemplate"]["spec"]["template"]["metadata"]["labels"]
    assert backup_labels in [peer["podSelector"]["matchLabels"] for peer in database_policy]
    backup_policy = mapped[("NetworkPolicy", backup_name)]["spec"]
    assert backup_policy["podSelector"]["matchLabels"] == backup_labels
    assert backup_policy["ingress"] == []
    assert [rule["ports"][0]["port"] for rule in backup_policy["egress"]] == [53, 5432]

    sqlite = copy.deepcopy(values)
    sqlite.update(databaseBackend="sqlite", replicaCount=1)
    sqlite["config"]["app"]["environment"] = "development"
    sqlite["postgresql"]["enabled"] = False
    database = index(render(sqlite))[("PersistentVolumeClaim", name + "-db")]
    assert database["metadata"]["annotations"]["argocd.argoproj.io/sync-options"] == "Prune=false"

    without_backup = copy.deepcopy(values)
    without_backup["postgresql"]["backup"]["enabled"] = False
    resources = index(render(without_backup))
    assert not any(kind == "CronJob" for kind, _ in resources)
    assert ("NetworkPolicy", backup_name) not in resources
    # Backup settings must not restart the database or the application.
    for key in (("StatefulSet", name + "-postgresql"), ("Deployment", name)):
        assert resources[key]["spec"]["template"] == mapped[key]["spec"]["template"], key
    rescheduled = copy.deepcopy(values)
    rescheduled["postgresql"]["backup"]["schedule"] = "5 4 * * *"
    after = index(render(rescheduled))
    assert after[("StatefulSet", name + "-postgresql")]["spec"]["template"] == mapped[("StatefulSet", name + "-postgresql")]["spec"]["template"]

    # Long release names keep every name and label within Kubernetes limits:
    # 52 characters for CronJobs and StatefulSets (their pods' labels add a
    # suffix), 63 for Services and label values. Selectors still match.
    for release in ("blablador", "a-much-longer-release-name-for-tokens", "r" * 53):
        long_names = render(values, release=release)
        for resource in long_names:
            limit = 52 if resource["kind"] in ("CronJob", "StatefulSet") else 63
            if resource["kind"] in ("CronJob", "StatefulSet", "Service", "Deployment"):
                assert len(resource["metadata"]["name"]) <= limit, (release, resource["metadata"]["name"])
            template = resource.get("spec", {}).get("template") or resource.get("spec", {}).get("jobTemplate", {}).get("spec", {}).get("template")
            for value in ((template or {}).get("metadata", {}).get("labels") or {}).values():
                assert len(value) <= 63, (release, value)
        cronjob = next(r for r in long_names if r["kind"] == "CronJob")
        assert cronjob["metadata"]["name"].endswith("-postgresql-backup")
        label = cronjob["spec"]["jobTemplate"]["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"]
        policies = [r for r in long_names if r["kind"] == "NetworkPolicy"]
        assert any(p["spec"]["podSelector"]["matchLabels"].get("app.kubernetes.io/name") == label for p in policies)
        services = {r["metadata"]["name"] for r in long_names if r["kind"] == "Service"}
        for workload in (r for r in long_names if r["kind"] in ("StatefulSet", "Deployment")):
            pod_labels = workload["spec"]["template"]["metadata"]["labels"]
            assert any(all(pod_labels.get(k) == v for k, v in p["spec"]["podSelector"]["matchLabels"].items())
                       for p in policies), workload["metadata"]["name"]
        database = next(r for r in long_names if r["kind"] == "StatefulSet")["metadata"]["name"]
        assert database in services
        assert next(r for r in long_names if r["kind"] == "CronJob")["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["env"][0]["value"] == database
    assert pod["containers"][0]["startupProbe"]["failureThreshold"] * pod["containers"][0]["startupProbe"]["periodSeconds"] >= 150
    no_delay = copy.deepcopy(values)
    no_delay["shutdownDelaySeconds"] = 0
    assert "lifecycle" not in index(render(no_delay))[("Deployment", name)]["spec"]["template"]["spec"]["containers"][0]
    readiness = pod["containers"][0]["readinessProbe"]
    assert readiness["timeoutSeconds"] >= 4, "readiness waits for the database and Redis in turn"
    for unsafe in ({"postgresql": {"backup": {"retentionDays": 0}}}, {"shutdownDelaySeconds": 120},
                   {"shutdownDelaySeconds": 26}, {"unknownTopLevelKey": True}):
        broken = copy.deepcopy(values)
        for key, value in unsafe.items():
            if key == "postgresql":
                broken["postgresql"]["backup"].update(value["backup"])
            else:
                broken[key] = value
        render(broken, valid=False)
    print("Graceful shutdown and backup rendering checks passed")


def test_startup() -> None:
    with tempfile.TemporaryDirectory(prefix="token-generator-start-test-") as directory:
        work = Path(directory)
        shutil.copyfile(ROOT / "start.sh", work / "start.sh")
        binaries = work / ".venv" / "bin"
        binaries.mkdir(parents=True)
        (binaries / "activate").write_text("true\n")
        executable = binaries / "python"
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        executable.chmod(0o700)
        environment = dict(os.environ, HOST="127.0.0.2", PORT="9123", WORKERS="3", FORWARDED_ALLOW_IPS="192.0.2.1")
        result = subprocess.run(["bash", str(work / "start.sh"), "production"], env=environment, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        arguments = result.stdout.splitlines()
        for flag, expected in (("--host", "127.0.0.2"), ("--port", "9123"), ("--workers", "3")):
            assert arguments[arguments.index(flag) + 1] == expected
        environment["FORWARDED_ALLOW_IPS"] = "*"
        assert subprocess.run(["bash", str(work / "start.sh"), "production"], env=environment, capture_output=True).returncode != 0
    print("Startup binding and override checks passed")


def test_postgresql_separation() -> None:
    credential_names = ("POSTGRES_USER", "POSTGRES_PASSWORD", "TOKEN_DB_USER", "TOKEN_DB_PASSWORD")
    with tempfile.TemporaryDirectory(prefix="token-generator-role-guard-test-") as directory:
        work = Path(directory)
        marker = work / "psql-called"
        executable = work / "psql"
        executable.write_text('#!/bin/sh\nprintf "called\\n" >> "$AUDIT_PSQL_MARKER"\ncat >/dev/null\n')
        executable.chmod(0o700)
        data = work / "pgdata"
        data.mkdir()
        (data / "pg_hba.conf").write_text("host all all all scram-sha-256\n")
        environment = dict(os.environ, PATH=str(work) + os.pathsep + os.environ["PATH"],
            AUDIT_PSQL_MARKER=str(marker), POSTGRES_USER="token_admin", POSTGRES_DB="tokens",
            POSTGRES_PASSWORD="SyntheticSeparateAdminPassword", TOKEN_DB_USER="tokens",
            TOKEN_DB_PASSWORD="SyntheticSeparateRuntimePassword", TOKEN_DB_REQUIRE_TLS="true",
            PGDATA=str(data))
        cases = [
            {"TOKEN_DB_USER": environment["POSTGRES_USER"]},
            {"TOKEN_DB_PASSWORD": environment["POSTGRES_PASSWORD"]},
            {"POSTGRES_USER": "admin all all trust\nhost"},
            {"POSTGRES_USER": "Admin"},
            *({name: ""} for name in credential_names),
        ]
        for overrides in cases:
            unsafe = dict(environment, **overrides)
            result = subprocess.run(["sh", str(CHART / "files/init-runtime-role.sh")], env=unsafe,
                capture_output=True, text=True)
            assert result.returncode != 0
            assert not marker.exists(), "Unsafe credentials reached psql"
            for name in credential_names:
                if unsafe[name]:
                    assert unsafe[name] not in result.stdout + result.stderr, "Credential value leaked"
        for name in credential_names:
            missing = dict(environment)
            del missing[name]
            result = subprocess.run(["sh", str(CHART / "files/init-runtime-role.sh")], env=missing,
                capture_output=True, text=True)
            assert result.returncode != 0 and not marker.exists()
        safe = subprocess.run(["sh", str(CHART / "files/init-runtime-role.sh")], env=environment,
            capture_output=True, text=True)
        assert safe.returncode == 0, safe.stderr
        assert marker.read_text() == "called\n"
        # The administrator never signs in over the network; nothing over
        # plaintext; the image's own rules follow.
        assert (data / "pg_hba.conf").read_text().splitlines() == [
            "host all token_admin all reject",
            "hostnossl all all 0.0.0.0/0 reject",
            "hostnossl all all ::/0 reject",
            "host all all all scram-sha-256",
        ]
    print("PostgreSQL credential separation guards passed before SQL")


if __name__ == "__main__":
    test_chart()
    test_operations()
    test_startup()
    test_postgresql_separation()
