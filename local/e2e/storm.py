"""Many people at once, requests sent twice, services killed in the middle; then everything has to add up.

run.sh starts the stack. Each request is repeated with its key until an answer says what happened, as the web app does.
"""

import collections
import http.client
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import market
import organization
import settling
from cast import Cast
from chaos import Chaos
from keycloak import Person
from report import Report, wait_until
from stack import ask
from web import call

TRADERS, NEWCOMERS = 5, 8
# An answer that is lost, late or "not now" says nothing about what happened.
LOST = (OSError, http.client.HTTPException)
NOT_NOW = {429, 500, 502, 503, 504}


class Storm:
    def __init__(self, report, cast, chaos):
        self.report, self.cast, self.chaos = report, cast, chaos
        self.traders, self.newcomers = [cast.bor], []
        self.promoted = Person("cem")
        self.open_markets = []
        self.answers = collections.Counter()
        self.trades, self.contradictions = set(), []
        self._over = threading.Event()
        self._tokens = collections.defaultdict(threading.Lock)
        self._twice = ThreadPoolExecutor(20)

    # ---- People ----

    def gather(self):
        invite = self._invite(TRADERS + 1)
        for person in (*(Person(f"trader{n}") for n in range(TRADERS)), self.promoted):
            person.sign_up()
            answer = ask("tenants", "POST", "/v1/invites/accept", person.token(), {"code": invite})
            self.report.need(f"{person.name} joins", answer.status == 200, answer)
            organization.reaches_keycloak(self.report, person)
            if person is not self.promoted:
                self.traders.append(person)
        for n in range(NEWCOMERS):
            person = Person(f"newcomer{n}")
            person.sign_up()
            self.newcomers.append(person)

    def _invite(self, places):
        body = {"role": "trader", "maxUses": places}
        return self.cast.do(self.cast.ana, "tenants", "POST", self._tenant("invites"), body=body).data["code"]

    def _tenant(self, rest):
        return f"/v1/tenants/{self.cast.organization}/{rest}"

    # ---- Requests ----

    def _once(self, person, service, method, path, body=None, key=None):
        """One try at one of the copies; None when the answer was lost."""
        inside = person not in self.newcomers
        with self._tokens[person.name]:
            token = person.token(self.cast.organization if inside else None)
        headers = {"idempotency-key": key} if key else None
        try:
            return call(method, random.choice(self.chaos.urls(service)) + path, body=body, token=token, headers=headers)
        except LOST:
            return None

    def _until_known(self, *request, **more):
        """The same request until an answer says what happened; None when a minute was not enough."""
        until = time.monotonic() + 60
        while time.monotonic() < until:
            answer = self._once(*request, **more)
            self.answers["lost" if answer is None else answer.status] += 1
            # A withdrawal that trading never heard of is stored as rejected: the same key gets this answer for ever.
            if answer and (answer.status not in NOT_NOW or answer.get("code") == "trading_unavailable"):
                if answer.get("tradeId"):
                    self.trades.add(answer.data["tradeId"])
                return answer
            time.sleep(random.uniform(0.05, 0.4))
        self.contradictions.append(f"no answer in a minute: {request[1:4]}")
        return None

    def send(self, *request, **more):
        """One in four goes out twice at the same moment, as after a double click."""
        if random.random() > 0.25:
            return self._until_known(*request, **more)
        other = self._twice.submit(self._until_known, *request, **more)
        first, second = self._until_known(*request, **more), other.result()
        if first and second and max(first.status, second.status) < 300:
            for name in ("id", "tradeId"):
                if first.get(name) != second.get(name):
                    self.contradictions.append(f"two answers for one key: {first} and {second}")
        return first

    # ---- What people do ----

    def deposit(self, person):
        body = {"amount": random.randint(1, 300)}
        made = self.send(person, "payments", "POST", "/v1/deposits", body=body, key=market.key())
        if made and made.get("checkoutUrl"):
            button = "decline" if random.random() < 0.15 else "pay"
            call("POST", f"{made.data['checkoutUrl']}/{button}", headers={"accept": "text/html"})

    def withdraw(self, person):
        body = {"amount": random.randint(1, 120)}
        self.send(person, "payments", "POST", "/v1/withdrawals", body=body, key=market.key())

    def buy(self, person):
        if self.open_markets:
            order = {"marketId": random.choice(self.open_markets), "side": random.choice(("YES", "NO"))}
            order["amount"] = random.randint(1, 25)
            self.send(person, "trading", "POST", "/v1/trading/orders", body=order, key=market.key())

    def sell(self, person):
        portfolio = self._once(person, "trading", "GET", "/v1/trading/portfolio")
        held = [
            one
            for one in (portfolio.get("positions") or [] if portfolio else [])
            if one["marketId"] in self.open_markets
        ]
        if held:
            position = random.choice(held)
            side = max(("YES", "NO"), key=lambda one: position[f"{one.lower()}Micro"])
            shares = position[f"{side.lower()}Micro"]
            order = {
                "marketId": position["marketId"],
                "side": side,
                "sharesMicro": random.choice((shares, max(10_000, shares // 3))),
            }
            self.send(person, "trading", "POST", "/v1/trading/sales", body=order, key=market.key())

    def trade(self):
        while not self._over.is_set():
            what = random.choices((self.deposit, self.withdraw, self.buy, self.sell), (3, 2, 6, 3))[0]
            what(random.choice(self.traders))
            time.sleep(0.02)

    def run_markets(self):
        while not self._over.is_set():
            self._run_market()

    def _run_market(self):
        """One market from its draft to its end, or to being left open."""
        ana = self.cast.ana
        wanted = {
            **market.draft("Does everything add up after the storm?"),
            "fundingAmount": random.randint(100, 400),
        }
        made = self._until_known(ana, "markets", "POST", "/v1/markets", body=wanted)
        if not made or made.status != 201:
            self._over.wait(1)
            return
        here = f"/v1/markets/{made.data['id']}"

        def look():
            return self._once(ana, "markets", "GET", here)

        self._until_known(ana, "markets", "POST", f"{here}/open")
        seen = wait_until(look, lambda now: now and now.get("status") == "open")
        if not seen or seen.get("status") != "open":
            return
        self.open_markets.append(made.data["id"])
        self._over.wait(random.uniform(4, 12))
        if random.random() < 0.8:
            self._until_known(ana, "markets", "POST", f"{here}/close")
            outcome = {"outcome": random.choice(("YES", "NO", "INVALID"))}
            self._until_known(ana, "markets", "POST", f"{here}/resolve", body=outcome)
            self.open_markets.remove(made.data["id"])

    def change_roles(self):
        path = self._tenant(f"members/{self.promoted.id}/role")
        for role in ("tenant-admin", "trader") * 10:
            if self._over.wait(2):
                return
            self._until_known(self.cast.ana, "tenants", "PUT", path, body={"role": role})

    def join(self):
        """Four people at once for the three places of an invite, twice."""
        for at in range(0, NEWCOMERS, 4):
            code = {"code": self._invite(3)}
            for person in self.newcomers[at : at + 4]:
                self._twice.submit(self._until_known, person, "tenants", "POST", "/v1/invites/accept", body=code)

    # ---- All of it ----

    def rage(self, seconds):
        ready = self.chaos.all_ready()
        self.report.need(f"all {len(self.chaos.copies)} copies of the services are ready", ready)
        self.join()
        jobs = [self.trade] * 12 + [self.run_markets] * 3 + [self.change_roles]
        threads = [threading.Thread(target=job, daemon=True) for job in jobs]
        for thread in threads:
            thread.start()
        self.chaos.begin(seconds)
        time.sleep(seconds)
        self._over.set()
        for thread in threads:
            thread.join(90)
        self._twice.shutdown()
        self.chaos.stop()
        check, killed = self.report.check, self.chaos.killed
        print(f"      killed: {dict(collections.Counter(killed))}\n      answers: {dict(self.answers)}")
        check(
            "the storm has hit: services were killed, and answers were lost",
            len(killed) > 5 and self.answers["lost"],
            killed,
        )
        check("a service that is asked to stop does so in time", not self.chaos.slow, self.chaos.slow)
        check("they all come back by themselves", self.chaos.all_ready())
        check("no request stayed without an answer or got two", not self.contradictions, self.contradictions)
        check("nobody was told of an error of a service", not self.answers[500], self.answers[500])


def main(seconds):
    report, cast = Report(), Cast()
    report.run("sign-up", lambda: organization.sign_up(report, cast))
    report.run("organizations", lambda: organization.organizations(report, cast), ["sign-up"])
    report.run("deposits", lambda: market.deposits(report, cast), ["organizations"])
    with Chaos() as chaos:
        storm = Storm(report, cast, chaos)
        report.run("people", storm.gather, ["deposits"])
        cast.deposit(cast.ana, 50_000)
        report.run("storm", lambda: storm.rage(seconds), ["people"])
        report.run("settling", lambda: settling.settle(report, storm), ["people"])
    return 0 if report.table() else 1


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 40))
