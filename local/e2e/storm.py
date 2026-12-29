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
import stack
from cast import Cast
from chaos import Chaos
from keycloak import Person
from report import Report, wait_until
from stack import PROVIDER, ask
from web import call

TRADERS, NEWCOMERS = 5, 8
# An answer that is lost, late or "not now" says nothing about what happened.
LOST = (OSError, http.client.HTTPException)
NOT_NOW = {429, 500, 502, 503, 504}
# What may be refused: credits and shares that somebody else's request has used up, a market that was open a moment ago,
# a click repeated after its answer was lost, a fourth person at three places.
REFUSALS = {
    "insufficient_credits",
    "insufficient_holdings",
    "insufficient_liquidity",
    "insufficient_shares",
    "market_not_open",
    "market_closed",
    "too_many_open_deposits",
    "invalid_state",
    "invite_used_up",
}


class Storm:
    def __init__(self, report, cast, chaos):
        self.report, self.cast, self.chaos = report, cast, chaos
        self.traders, self.newcomers = [cast.bor], []
        self.promoted = Person("cem")
        self.open_markets = []
        self.answers = collections.Counter()
        self.trades, self.contradictions = set(), []
        # Withdrawals somebody has asked for: who, and how much.
        self.asked_out = {}
        # What went wrong here and not in a service.
        self.broken = []
        self._over = threading.Event()
        self._tokens = collections.defaultdict(threading.Lock)
        self._twice = ThreadPoolExecutor(20)
        self._payouts_before = self._payouts_in_log()

    @staticmethod
    def _payouts_in_log():
        printed = stack.compose("logs", "--no-color", "--no-log-prefix", "payment-provider")
        return printed.count('"A payout was created"')

    def payouts_made(self):
        """How many payouts the provider has made for this storm, by its own log."""
        return self._payouts_in_log() - self._payouts_before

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
            try:
                token = person.token(self.cast.organization if inside else None)
            except (*LOST, RuntimeError):  # Keycloak has its database on the server that is restarted
                self.answers["no token"] += 1
                return None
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
            code = answer.get("code") if answer else None
            self.answers["lost" if answer is None else f"{answer.status} {code}" if code else answer.status] += 1
            # A withdrawal that trading never heard of is stored as rejected: the same key gets this answer for ever.
            if answer and (answer.status not in NOT_NOW or answer.get("code") == "trading_unavailable"):
                if answer.get("tradeId"):
                    self.trades.add(f"{answer.data['tradeId']} {request[0].id}")
                if 400 <= answer.status < 500 and code not in REFUSALS:
                    self.contradictions.append(f"{request[0].name} was refused: {answer}")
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
            pressed = self.cast.press("decline" if random.random() < 0.15 else "pay", person, made.data)
            if pressed.status != 303:
                self.contradictions.append(f"the provider's page did not take the button: {pressed}")

    def withdraw(self, person):
        body = {"amount": random.randint(1, 120)}
        asked = self.send(person, "payments", "POST", "/v1/withdrawals", body=body, key=market.key())
        if asked and asked.status < 300:
            self.asked_out[asked.data["id"]] = (person.id, body["amount"])

    def decline_payouts(self):
        """Now and then the provider declines what it is asked to pay out, and the credits have to come back."""
        while not self._over.is_set():
            self._decline(True)
            self._over.wait(2)
            self._decline(False)
            self._over.wait(4)

    @staticmethod
    def _decline(on):
        merchant = stack.setting("payment-provider", "PROVIDER_API_KEY")
        call("PUT", f"{PROVIDER}/v1/test-mode", body={"declinePayouts": on}, token=merchant)

    def buy(self, person):
        if self.open_markets:
            order = {"marketId": random.choice(self.open_markets), "side": random.choice(("YES", "NO"))}
            order["amount"] = random.randint(1, 25)
            bought = self.send(person, "trading", "POST", "/v1/trading/orders", body=order, key=market.key())
            if bought and bought.get("code") == "insufficient_liquidity":
                # Everything on offer is sold; the market maker looks again every few seconds.
                self._over.wait(0.5)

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
            "fundingAmount": random.randint(500, 2000),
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
                self._twice.submit(
                    self._to_the_end, self._until_known, person, "tenants", "POST", "/v1/invites/accept", body=code
                )

    # ---- All of it ----

    def _to_the_end(self, job, *arguments, **more):
        """A thread that breaks off would only make the storm weaker, and nobody would know."""
        try:
            job(*arguments, **more)
        except Exception as error:
            self.broken.append(f"{job.__name__}: {type(error).__name__}: {error}")

    def rage(self, seconds):
        ready = self.chaos.all_ready()
        self.report.need(f"all {len(self.chaos.copies)} copies of the services are ready", ready)
        self.join()
        jobs = [self.trade] * 12 + [self.run_markets] * 3 + [self.change_roles, self.decline_payouts]
        threads = [
            threading.Thread(target=self._to_the_end, args=(job,), name=job.__name__, daemon=True) for job in jobs
        ]
        for thread in threads:
            thread.start()
        self.chaos.begin(seconds)
        time.sleep(seconds)
        self._over.set()
        for thread in threads:
            thread.join(90)
        self.broken += [f"{thread.name} does not end" for thread in threads if thread.is_alive()]
        self._twice.shutdown()
        self.chaos.stop()
        self.broken += self.chaos.broken
        check, killed = self.report.check, collections.Counter(self.chaos.killed)
        print(f"      killed: {dict(killed)}\n      answers: {dict(self.answers)}")
        check("the storm went on to its end", not self.broken, self.broken)
        hit = killed.total() > 5 and killed["nats"] and killed["postgres"] and self.answers["lost"]
        check("it has hit: services, the broker and the database were killed, and answers were lost", hit, killed)
        check("no service ended without being asked to", not self.chaos.crashed, self.chaos.crashed)
        check("one that is asked to stop does so in time", not self.chaos.slow, self.chaos.slow)
        check("they are all ready again", self.chaos.all_ready())
        good = not self.contradictions
        check("each request got one answer, and no refusal without a reason", good, self.contradictions)
        errors = {one: times for one, times in self.answers.items() if str(one).startswith("500")}
        check("nobody was told of an error of a service", not errors, errors)


def main(seconds):
    report, cast = Report(), Cast()
    report.run("sign-up", lambda: organization.sign_up(report, cast))
    report.run("organizations", lambda: organization.organizations(report, cast), ["sign-up"])
    report.run("deposits", lambda: market.deposits(report, cast), ["organizations"])
    with Chaos() as chaos:
        storm = Storm(report, cast, chaos)
        report.run("people", storm.gather, ["deposits"])
        report.run("credits for the markets", lambda: market.funds(report, cast, 50_000), ["people"])
        report.run("storm", lambda: storm.rage(seconds), ["people"])
        report.run("settling", lambda: settling.settle(report, storm, seconds), ["people"])
    return 0 if report.table() else 1


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 40))
