"""Regression tests for the December 2026 multi-model audit."""
import asyncio
import importlib.util
import json
import os
import re
import stat
from pathlib import Path

import pytest

from app.config import SmtpConfig, get_config
from app.database import close_db, init_db
from tests.test_followup_audit import production_config

ROOT = Path(__file__).resolve().parent.parent


def test_curl_line_is_rendered_after_the_token_is_masked():
    """F4: the test command must not show the token while the box shows bullets."""
    script = (ROOT / "app/static/dashboard.js").read_text()
    for block in re.findall(r"textContent = result\.token;(.*?)newTokenDisplay'\)\.style\.display = 'block'", script, re.S):
        assert block.index("style.display = 'none'") < block.index("showCurl();")
    assert script.count("textContent = result.token;") == 2


def test_pagehide_scrubs_the_curl_line():
    script = (ROOT / "app/static/dashboard.js").read_text()
    handler = script[script.index("addEventListener('pagehide'"):]
    handler = handler[:handler.index("});")]
    assert "newTokenCurl" in handler


@pytest.mark.parametrize("username", ["", "mailer"])
def test_production_smtp_requires_tls(username, monkeypatch):
    """F1: plaintext SMTP would carry bearer links, with or without credentials."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "127.0.0.1")
    config = production_config()
    config.smtp = SmtpConfig(enabled=True, host="mail", from_address="a@example.org",
                             username=username, starttls=False, use_tls=False)
    with pytest.raises(ValueError, match="TLS"):
        config.validate_security()
    config.smtp = SmtpConfig(enabled=True, host="mail", from_address="a@example.org")
    config.validate_security()


def test_sqlite_file_is_owner_only_from_creation(tmp_path):
    """F3: the database is never readable by others, even mid-migration."""
    config = get_config()
    original = config.database.url
    target = tmp_path / "data" / "tokens.db"
    created_modes = []
    real_open = os.open

    def recording_open(path, flags, mode=0o777, *args, **kwargs):
        fd = real_open(path, flags, mode, *args, **kwargs)
        if Path(path) == target and not created_modes:
            created_modes.append(stat.S_IMODE(os.stat(path).st_mode))
        return fd

    previous_umask = os.umask(0o022)
    config.database.url = f"sqlite+aiosqlite:///{target}"
    os.open = recording_open
    try:
        asyncio.run(init_db())
        asyncio.run(close_db())
    finally:
        os.open = real_open
        os.umask(previous_umask)
        config.database.url = original
        asyncio.run(init_db())
    assert created_modes == [0o600]
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700


def test_secret_text_is_redacted_from_scan_evidence(tmp_path):
    """F2: the uploaded Trivy JSON keeps the finding but not the secret."""
    path = ROOT / "helm/blablador-token-generator/tests/container_risk_gate.py"
    spec = importlib.util.spec_from_file_location("container_risk_gate", path)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    scan = {"Results": [{"Target": "/app/.env", "Secrets": [
        {"RuleID": "github-pat", "StartLine": 1, "Match": "ghp_synthetic", "Code": {"Lines": [{"Content": "ghp_synthetic"}]}}]}]}
    assert "ghp_synthetic" not in json.dumps(gate.redact_secrets(scan))
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    for evidence in ("trivy-results.json", "datastore-trivy.json"):
        assert f'--redact-secrets "$RUNNER_TEMP/scan/{evidence}"' in workflow
