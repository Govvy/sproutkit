"""`make check-node` must warn below the Node floor apps/web declares in engines.

By default it never fails, because the API needs no Node. With NODE_STRICT=1 (used by
`make web-install`, so by `make dev`) a missing or too-old Node stops with an error.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MAKE = shutil.which("make") or pytest.skip("make not installed", allow_module_level=True)


@pytest.fixture(autouse=True)
async def _clean_db():
    """Override conftest's DB reset: this suite only shells out to make, never the API."""
    yield


def _check_node(tmp_path, version=None, *args, target="check-node"):
    """Run `make <target>` with a `node` shim reporting `version` (None: no node at all)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    if version is None:
        path = str(bindir)
    else:
        shim = bindir / "node"
        shim.write_text(f'#!/bin/sh\necho "v{version}"\n')
        shim.chmod(0o755)
        path = f"{bindir}{os.pathsep}{os.environ['PATH']}"
    # Drop what an outer make exports: MAKELEVEL above 0 alone makes the child make
    # print `Entering directory` lines, which is what this file asserts against.
    env = {k: v for k, v in os.environ.items() if k not in {"MAKEFLAGS", "MFLAGS", "MAKELEVEL"}}
    env["PATH"] = path
    return subprocess.run(
        [MAKE, "--no-print-directory", target, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def test_makefile_floor_matches_engines():
    """The Makefile constants must track apps/web/package.json engines, or the warning lies."""
    engines = json.loads((ROOT / "apps/web/package.json").read_text())["engines"]["node"]
    major, minor = engines.removeprefix(">=").split(".")
    makefile = (ROOT / "Makefile").read_text()
    assert f"WEB_NODE_MAJOR := {major}\n" in makefile
    assert f"WEB_NODE_MINOR := {minor}\n" in makefile


@pytest.mark.parametrize("target", ["web-test", "web-build"])
def test_web_targets_run_the_node_check(target):
    """The warning is only seen if the targets that need Node ask for it. A dry
    run prints the commands, so neither npm nor the check itself runs."""
    out = subprocess.run([MAKE, "-n", target], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "check-node" in out.stdout, out.stdout


@pytest.mark.parametrize("version", ["18.20.4", "20.11.0", "22.17.9"])
def test_warns_below_floor(tmp_path, version):
    out = _check_node(tmp_path, version)
    assert out.returncode == 0, out.stderr
    assert "22.18" in out.stdout
    assert "apps/web" in out.stdout


@pytest.mark.parametrize("version", ["22.18.0", "24.19.0"])
def test_quiet_at_or_above_floor(tmp_path, version):
    out = _check_node(tmp_path, version)
    assert out.returncode == 0, out.stderr
    assert "warning" not in out.stdout


@pytest.mark.parametrize("version", ["weird", "22.x"])
def test_unparseable_version_is_silent(tmp_path, version):
    out = _check_node(tmp_path, version)
    assert out.returncode == 0, out.stderr
    assert "warning" not in out.stdout
    assert "integer" not in out.stderr


def test_silent_without_node(tmp_path):
    out = _check_node(tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout == ""


@pytest.mark.parametrize("version", ["18.20.4", "20.11.0", "22.17.9"])
def test_strict_fails_below_floor_naming_the_version(tmp_path, version):
    out = _check_node(tmp_path, version, "NODE_STRICT=1")
    assert out.returncode != 0
    assert f"requires Node >= 22.18 (found {version})" in out.stderr


@pytest.mark.parametrize("version", ["22.18.0", "24.19.0"])
def test_strict_passes_at_or_above_floor(tmp_path, version):
    out = _check_node(tmp_path, version, "NODE_STRICT=1")
    assert out.returncode == 0, out.stderr
    assert out.stdout == ""


def test_strict_fails_without_node(tmp_path):
    out = _check_node(tmp_path, None, "NODE_STRICT=1")
    assert out.returncode != 0
    assert "node not found" in out.stderr


def test_web_install_stops_before_npm_below_floor(tmp_path):
    """`make web-install` (and so `make dev`) stops on the Node check, before npm runs."""
    # An `npm` shim that leaves a marker, so a regressed check cannot run a real install.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "npm-ran"
    npm = bindir / "npm"
    npm.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    npm.chmod(0o755)
    out = _check_node(tmp_path, "20.11.0", target="web-install")
    assert out.returncode != 0
    assert "requires Node >= 22.18 (found 20.11.0)" in out.stderr
    assert not marker.exists(), "npm ran despite the too-old Node"
