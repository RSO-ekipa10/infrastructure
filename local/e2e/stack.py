"""What run.sh has started: where it answers, its settings, its logs."""

import functools
import json
import os
import secrets
import subprocess
from pathlib import Path

from web import call

HERE = Path(__file__).resolve().parent
REPOS = Path(os.environ.get("REPOS_DIR") or HERE.parent.parent.parent).resolve()
LOGS = HERE / "logs"

# In every name and address of this run, so that a second run on the same stack makes its own.
RUN = secrets.token_hex(3)

SERVICES = ("tenants", "payments", "audit", "markets", "trading", "market-data", "market-maker")
API = {name: f"http://localhost:{8101 + n}" for n, name in enumerate(SERVICES)}
METRICS = {name: f"http://localhost:{9101 + n}/metrics" for n, name in enumerate((*SERVICES, "payment-provider"))}
PROVIDER = "http://localhost:8082"


@functools.cache
def _compose():
    files = ("-f", HERE.parent / "compose.yaml", "-f", HERE / "compose.override.yaml")
    command = ["docker", "compose", *files, "config", "--format", "json"]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)["services"]


def setting(service, name):
    """A value of a container, from the compose files: the only place with local logins."""
    return _compose()[service]["environment"][name]


def ask(service, method, path, token=None, body=None, key=None):
    """A call to a service, with an Idempotency-Key when one is given."""
    headers = {"idempotency-key": key} if key else None
    return call(method, f"{API[service]}{path}", body=body, token=token, headers=headers)


def command(service, script, *arguments):
    """Runs one of a service's own commands with its settings; the exit code and what it printed."""
    line = '. "$0" "$1" && shift && exec node "$@"'
    done = subprocess.run(
        ["bash", "-c", line, HERE.parent / "env.sh", service, f"dist/{script}.js", *arguments],
        cwd=REPOS / service,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return done.returncode, (done.stdout + done.stderr).strip()


def log_lines(service):
    """The service's log so far, one object per line."""
    lines = (LOGS / f"{service}.log").read_text(encoding="utf-8", errors="replace").splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]
