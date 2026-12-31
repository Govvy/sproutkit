"""`make dev` runs `main()` in scripts/dev.py: it must hand both servers their
environment, and stop the other one when either exits, a clean exit included."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev.py"

# Runs the real main() with stand-in servers: "web" exits by itself and "api"
# would outlive the test. A process of its own, because main() installs signal
# handlers and a supervisor that never stops has to be something we can kill.
RUNNER = """
import importlib.util, sys

dev_py, root, web_command = sys.argv[1:]
spec = importlib.util.spec_from_file_location("dev_supervisor", dev_py)
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)
dev.ROOT = root
api_command = 'echo "api pid=$$ cors=$CORS_ORIGINS frontend=$FRONTEND_URL"; exec sleep 60'
dev.SERVERS = [
    {"name": "api", "cwd": root, "cmd": ["sh", "-c", api_command]},
    {"name": "web", "cwd": root, "cmd": ["sh", "-c", web_command]},
]
sys.exit(dev.main())
"""


@pytest.fixture(autouse=True)
async def _clean_db():
    """Override conftest's DB reset: this suite never touches the API."""
    yield


def _run_main(root, web_command: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in {"API_PORT", "FRONTEND_URL"}}
    env |= {"WEB_PORT": "5318", "CORS_ORIGINS": "https://app.example"}
    proc = subprocess.Popen(
        [sys.executable, "-c", RUNNER, str(DEV), str(root), web_command],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        out, _ = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        proc.terminate()  # handled by main(), which stops both stand-ins
        out, _ = proc.communicate()
        pytest.fail(f"the supervisor kept running after web exited:\n{out[:500]}")
    return subprocess.CompletedProcess(proc.args, proc.returncode, out)


@pytest.mark.parametrize("status", [0, 3])
def test_either_server_exiting_stops_the_other(tmp_path, status):
    done = _run_main(tmp_path, f"sleep 0.5; exit {status}")
    assert done.returncode == status, done.stdout
    assert done.stdout.count("stopping the other") == 1, done.stdout
    api_pid = int(done.stdout.split("api pid=")[1].split()[0])
    with pytest.raises(ProcessLookupError):
        os.kill(api_pid, 0)


def test_the_api_is_given_the_allowed_origins(tmp_path):
    out = _run_main(tmp_path, "sleep 0.5").stdout
    origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5318",
        "http://127.0.0.1:5318",
        "https://app.example",
    ]
    assert f"cors={','.join(origins)} frontend=http://localhost:5318\n" in out, out
