"""What was checked and how it went."""

import json
import time


class Stopped(Exception):
    """A check that the rest of its step needs has failed."""


class Report:
    def __init__(self):
        self.steps = []
        self.broken = set()
        self.began = time.monotonic()

    def run(self, name, step, needs=()):
        """Runs one step. When it breaks off, the steps that need it fail as well, and all others still run."""
        self.steps.append({"name": name, "PASS": 0, "FAIL": 0})
        print(f"\n{name}", flush=True)
        began = time.monotonic()
        try:
            for missing in self.broken & set(needs):
                self.need(f"it can go on from {missing}", False)
            step()
        except Stopped:
            self.broken.add(name)
            print("      The rest of this step was not tried.", flush=True)
        except Exception as error:
            self.broken.add(name)
            self.check("the step runs to its end", False, f"{type(error).__name__}: {error}")
        self.steps[-1]["seconds"] = time.monotonic() - began

    def check(self, what, good, seen=None):
        verdict = "PASS" if good else "FAIL"
        self.steps[-1][verdict] += 1
        print(f"{verdict}  {what}", flush=True)
        if not good and seen is not None:
            data = isinstance(seen, (dict, list, tuple))
            print(f"      {(json.dumps(seen, default=str) if data else str(seen))[:1200]}", flush=True)
        return bool(good)

    def need(self, what, good, seen=None):
        if not self.check(what, good, seen):
            raise Stopped

    def table(self):
        """Prints the summary; True when every check has passed."""
        good, bad = (sum(step[verdict] for step in self.steps) for verdict in ("PASS", "FAIL"))
        everything = {"name": "all", "PASS": good, "FAIL": bad, "seconds": time.monotonic() - self.began}
        print(f"\n{'':16}PASS  FAIL  seconds")
        for step in (*self.steps, everything):
            print(f"{step['name']:16}{step['PASS']:4}  {step['FAIL']:4}  {step['seconds']:7.1f}", flush=True)
        return bad == 0 and good > 0


def wait_until(read, good, seconds=30, pause=0.5):
    """Reads until the answer is good or the time is up; the last answer either way."""
    until = time.monotonic() + seconds
    while True:
        answer = read()
        if good(answer) or time.monotonic() > until:
            return answer
        time.sleep(pause)
