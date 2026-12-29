"""What run.sh has started: where it answers, its settings, its logs."""

import functools
import json
import os
import secrets
import signal
import subprocess
import time
from pathlib import Path

from web import call

HERE = Path(__file__).resolve().parent
REPOS = Path(os.environ.get("REPOS_DIR") or HERE.parent.parent.parent).resolve()
LOGS = HERE / "logs"

# In every name and address of this run, so that a second run on the same stack makes its own.
RUN = secrets.token_hex(3)

SERVICES = ("tenants", "payments", "audit", "markets", "trading", "market-data", "market-maker")
API = {name: f"http://localhost:{8101 + n}" for n, name in enumerate(SERVICES)}
# The logs of an earlier run on this stack are not about this one.
_LOGGED_BEFORE = {file.stem: file.stat().st_size for file in LOGS.glob("*.log")}

METRICS = {name: f"http://localhost:{9101 + n}/metrics" for n, name in enumerate((*SERVICES, "payment-provider"))}
PROVIDER = "http://localhost:8082"
BROKER = "http://localhost:8222"


def compose(*arguments):
    """Runs a command of docker compose on the stack; what it printed."""
    files = ("-f", HERE.parent / "compose.yaml", "-f", HERE / "compose.override.yaml")
    return subprocess.run(["docker", "compose", *files, *arguments], capture_output=True, text=True, check=True).stdout


@functools.cache
def _containers():
    return json.loads(compose("config", "--format", "json"))["services"]


def setting(service, name):
    """A value of a container, from the compose files: the only place with local logins."""
    return _containers()[service]["environment"][name]


def sql(database, query):
    """What the superuser reads in a service's database, one string per line."""
    return compose("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", database, "-XAt", "-c", query).splitlines()


def unread_events():
    """How many events a consumer has still to handle, those included that a killed copy of it was holding."""
    accounts = call("GET", f"{BROKER}/jsz?consumers=true").data["account_details"]
    streams = [stream for account in accounts for stream in account["stream_detail"]]
    consumers = [consumer for stream in streams for consumer in stream.get("consumer_detail") or []]
    return sum(consumer["num_pending"] + consumer["num_ack_pending"] for consumer in consumers)


def end_process(pid_file, how, seconds):
    """Sends a signal to a service that run.sh has started, and waits for its end; False when that takes too long."""
    pid = int(pid_file.read_text())
    os.kill(pid, how)
    until = time.monotonic() + seconds
    while Path(f"/proc/{pid}").exists():
        if time.monotonic() > until:
            os.kill(pid, signal.SIGKILL)
            return False
        time.sleep(0.05)
    return True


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
    """What the service has logged since this run began, one object per line."""
    with (LOGS / f"{service}.log").open(encoding="utf-8", errors="replace") as log:
        log.seek(_LOGGED_BEFORE.get(service, 0))
        return [found for found in map(_object, log) if found]


def _object(line):
    try:
        return json.loads(line) if line.startswith("{") else None
    except ValueError:  # the last line of a process that was killed in the middle of it
        return None
