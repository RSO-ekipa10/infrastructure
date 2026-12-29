"""The services as processes to kill and to start again, three of them twice, and what they all depend on."""

import random
import signal
import subprocess
import threading
import time
from pathlib import Path

import stack
from report import wait_until
from web import call

# Two copies share a database and a consumer, as two Pods do.
TWICE = ("payments", "markets", "trading")
STOP_WITHIN = 20


class Copy:
    """One process of a service. The first one is run.sh's; the second has ports of its own, 100 higher."""

    def __init__(self, service, second=False):
        self.service, self.second = service, second
        self.name = f"{service}-2" if second else service
        self.port = 8101 + stack.SERVICES.index(service) + (100 if second else 0)
        self.url = f"http://localhost:{self.port}"
        self._log, self._pid = stack.LOGS / f"{self.name}.log", stack.LOGS / f"{self.name}.pid"
        self._process = None

    def start(self):
        ports = {}
        if self.second:
            ports = {"PORT": self.port, "METRICS_PORT": self.port + 1000}
            if self.service == "trading":
                ports |= {"INTERNAL_PORT": 8215, "GRPC_PORT": 8225}
        settings = "".join(f"export {name}={value}; " for name, value in ports.items())
        line = f'. "$0" {self.service}; {settings}exec node dist/main.js'
        with self._log.open("a") as log:
            # In a session of its own: Ctrl-C is for the run, and run.sh stops the service by its pid.
            self._process = subprocess.Popen(
                ["bash", "-c", line, stack.HERE.parent / "env.sh"],
                cwd=stack.REPOS / self.service,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        self._pid.write_text(str(self._process.pid))

    def gone(self):
        """Whether it has ended by itself."""
        if self._process is None:
            return not Path(f"/proc/{self._pid.read_text().strip()}").exists()
        return self._process.poll() is not None

    def end(self, how):
        """Sends the signal and waits; False when the process does not go within its time."""
        if self._process is None:  # run.sh has started it
            return stack.end_process(self._pid, how, STOP_WITHIN)
        self._process.send_signal(how)
        try:
            self._process.wait(STOP_WITHIN)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
            return False
        return True

    def ready(self):
        try:
            return call("GET", f"{self.url}/health/ready").status == 200
        except OSError:
            return False

    def forget(self):
        self._pid.unlink(missing_ok=True)


class Chaos:
    """Kills a copy every second or two, the broker once and the database once."""

    def __init__(self):
        self.copies = [Copy(service) for service in stack.SERVICES] + [Copy(service, second=True) for service in TWICE]
        self.killed, self.slow, self.crashed, self.broken = [], [], [], []
        self._over = threading.Event()
        self._thread = None

    def urls(self, service):
        return [copy.url for copy in self.copies if copy.service == service]

    def __enter__(self):
        for copy in self.copies:
            if copy.second:
                copy.start()
        return self

    def __exit__(self, *_):
        self.stop()
        for copy in self.copies:
            if copy.second:
                copy.end(signal.SIGTERM)
                copy.forget()

    def all_ready(self):
        return wait_until(lambda: all(copy.ready() for copy in self.copies), bool, seconds=60)

    def begin(self, seconds):
        self._thread = threading.Thread(target=self._run, args=(seconds,))
        self._thread.start()

    def stop(self):
        self._over.set()
        if self._thread:
            self._thread.join()
            self._thread = None
            self.crashed += [copy.name for copy in self.copies if copy.gone()]

    def _run(self, seconds):
        try:
            self._kill(seconds)
        except Exception as error:
            self.broken.append(f"killing: {type(error).__name__}: {error}")

    def _kill(self, seconds):
        began = time.monotonic()
        restarts = {"nats": began + seconds * 0.4, "postgres": began + seconds * 0.7}
        while not self._over.wait(random.uniform(0.8, 2.2)):
            due = next((name for name, at in restarts.items() if time.monotonic() > at), None)
            if due:
                del restarts[due]
                stack.compose("restart", "-t", "0", due)
                self.killed.append(due)
                continue
            copy = random.choice(self.copies)
            # Most of the time without a warning, as when a machine goes; else as when Kubernetes replaces a Pod.
            how = random.choice((signal.SIGKILL, signal.SIGKILL, signal.SIGTERM))
            if copy.gone():
                self.crashed.append(copy.name)
            elif not copy.end(how):
                self.slow.append(copy.name)
            self.killed.append(copy.name)
            time.sleep(random.uniform(0, 1))
            copy.start()
