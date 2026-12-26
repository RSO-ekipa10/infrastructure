"""What run.sh has started: where it answers and its settings."""

import functools
import json
import secrets
import subprocess
from pathlib import Path

from web import call

HERE = Path(__file__).resolve().parent

# In every name and address of this run, so that a second run on the same stack makes its own.
RUN = secrets.token_hex(3)

SERVICES = ("tenants", "payments", "audit", "markets", "trading", "market-data", "market-maker")
API = {name: f"http://localhost:{8101 + n}" for n, name in enumerate(SERVICES)}


@functools.cache
def _compose():
    files = ("-f", HERE.parent / "compose.yaml", "-f", HERE / "compose.override.yaml")
    command = ["docker", "compose", *files, "config", "--format", "json"]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)["services"]


def setting(service, name):
    """A value of a container, from the compose files: the only place with local logins."""
    return _compose()[service]["environment"][name]


def ask(service, method, path, token=None, body=None):
    """A call to a service."""
    return call(method, f"{API[service]}{path}", body=body, token=token)
