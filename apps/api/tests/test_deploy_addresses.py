"""The web image and the Helm chart must point at services that exist."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

INFRA = Path(__file__).resolve().parents[3] / "infra"
CHART = INFRA / "helm/sproutkit"

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


def _render(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["helm", "template", "myapp", str(CHART), *args], capture_output=True, text=True
    )


def _resources(*args: str) -> dict[tuple[str, str], dict]:
    result = _render(*args)
    assert result.returncode == 0, result.stderr
    documents = [d for d in yaml.safe_load_all(result.stdout) if d]
    return {(d["kind"], d["metadata"]["name"]): d for d in documents}


def test_web_image_fills_in_the_api_address():
    conf = (INFRA / "docker/nginx.conf").read_text()
    dockerfile = (INFRA / "docker/Dockerfile.web").read_text()
    assert set(re.findall(r"proxy_pass\s+([^;]+);", conf)) == {"http://$API_UPSTREAM"}
    # Compose names its service `api`; the template directory is what the nginx
    # image's entrypoint reads.
    assert re.search(r"^ENV API_UPSTREAM=api:8000\b", dockerfile, re.MULTILINE)
    assert "infra/docker/nginx.conf /etc/nginx/templates/default.conf.template" in dockerfile


@needs_helm
def test_chart_defaults_point_at_its_own_services():
    resources = _resources()
    services = {name for kind, name in resources if kind == "Service"}
    secret = resources["Secret", "myapp-sproutkit-secrets"]["stringData"]
    web = resources["Deployment", "myapp-sproutkit-web"]["spec"]["template"]["spec"]
    env = {e["name"]: e["value"] for e in web["containers"][0]["env"]}

    hosts = {
        re.search(r"@([^:/]+):5432/", secret["DATABASE_URL"]).group(1),
        re.search(r"//([^:/]+):4222$", secret["NATS_URL"]).group(1),
        env["API_UPSTREAM"].removesuffix(":80"),
    }
    assert len(hosts) == 3
    assert hosts <= services


@needs_helm
def test_chart_keeps_configured_addresses():
    secret = _resources("--set", "databaseUrl=postgresql+asyncpg://db/x,natsUrl=nats://n:1")[
        "Secret", "myapp-sproutkit-secrets"
    ]["stringData"]
    assert secret["DATABASE_URL"] == "postgresql+asyncpg://db/x"
    assert secret["NATS_URL"] == "nats://n:1"


@needs_helm
@pytest.mark.parametrize(
    ("disabled", "missing"), [("postgres", "databaseUrl"), ("nats", "natsUrl")]
)
def test_chart_asks_for_an_address_it_cannot_know(disabled, missing):
    result = _render("--set", f"{disabled}.enabled=false")
    assert result.returncode != 0
    assert f"set {missing}" in result.stderr
