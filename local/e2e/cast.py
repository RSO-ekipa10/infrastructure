"""The people of a run, what they have made so far, and what they do more than once."""

import uuid

import stack
from keycloak import Person
from report import wait_until
from stack import PROVIDER, ask
from web import call

MICRO = 1_000_000


class Cast:
    """Ana runs an organization, Bor trades in it, Eva runs another one and comes in through a shared market."""

    def __init__(self):
        admin = [stack.setting("keycloak", f"PLATFORM_ADMIN_{name}") for name in ("USERNAME", "EMAIL", "PASSWORD")]
        self.platform = Person("platform admin", *admin)
        self.ana, self.bor, self.eva = Person("ana"), Person("bor"), Person("eva")
        self.organization = self.evas = self.market = None
        # Credits that came and went through the provider.
        self.paid_in = self.paid_out = 0
        # Each deposit that somebody has paid: who, and how much.
        self.paid = {}

    def do(self, person, service, method, path, **more):
        """A call of one of them in Ana's organization."""
        return ask(service, method, path, person.token(self.organization), **more)

    def portfolio(self, person):
        return self.do(person, "trading", "GET", "/v1/trading/portfolio")

    def balance(self, person):
        """In millionths of a credit."""
        return self.portfolio(person).data["balanceMicro"]

    def balance_is(self, person, expected):
        return wait_until(lambda: self.balance(person), lambda now: now == expected) == expected

    def shares(self, person):
        """YES shares in the market, in millionths."""
        held = {one["marketId"]: one["yesMicro"] for one in self.portfolio(person).data["positions"]}
        return held.get(self.market, 0)

    def buy(self, person, amount, key):
        order = {"marketId": self.market, "side": "YES", "amount": amount}
        return self.do(person, "trading", "POST", "/v1/trading/orders", body=order, key=key)

    def deposit(self, person, amount, button="pay"):
        """Orders a deposit and presses a button on the provider's page: the page, the button's answer, the deposit."""
        key = str(uuid.uuid4())
        ordered = self.do(person, "payments", "POST", "/v1/deposits", body={"amount": amount}, key=key)
        address = ordered.get("checkoutUrl") or ""
        if not address.startswith(f"{PROVIDER}/checkout/"):
            raise RuntimeError(f"no payment page for the deposit: {ordered}")
        page = call("GET", address, headers={"accept": "text/html"})
        pressed = self.press(button, person, ordered.data)
        ended = self._ended(person, f"/v1/deposits/{ordered.data['id']}", "pending")
        if ended.get("status") == "succeeded":
            self.paid_in += amount
        return page, pressed, ended

    def press(self, button, person, deposit):
        """Presses a button on the provider's page for a deposit, and keeps the receipt."""
        pressed = call("POST", f"{deposit['checkoutUrl']}/{button}", headers={"accept": "text/html"})
        if button == "pay" and pressed.status == 303:
            self.paid[deposit["id"]] = (person.id, deposit["amount"])
        return pressed

    def withdraw(self, person, amount, key):
        """Asks for a withdrawal: the refusal, or the withdrawal once it has ended."""
        asked = self.do(person, "payments", "POST", "/v1/withdrawals", body={"amount": amount}, key=key)
        if asked.status != 202:
            return asked
        ended = self._ended(person, f"/v1/withdrawals/{asked.data['id']}", "requested", "debited", "failed")
        if ended.get("status") == "paid_out":
            self.paid_out += amount
        return ended

    def _ended(self, person, path, *running):
        return wait_until(
            lambda: self.do(person, "payments", "GET", path), lambda now: now.get("status") not in running, seconds=60
        )
