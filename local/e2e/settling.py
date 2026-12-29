"""After the storm: what the databases of the services say about each other. No service is asked about its own books."""

import re

import stack
from cast import MICRO
from organization import groups_in
from report import wait_until
from stack import PROVIDER, ask
from web import call

# Whose events are in the audit log.
PUBLISHERS = ("tenants", "payments", "markets", "trading")
# The broker waits half a minute for a consumer that was killed before it sends the event to another one.
SENT_AGAIN = 90


class Books:
    """The databases, in the schema of one organization."""

    def __init__(self, organization):
        self.organization = organization
        self._schema = f"tenant_{organization.replace('-', '')}"

    def lines(self, database, query):
        return stack.sql(database, query.replace("$", f"{self._schema}."))

    def number(self, database, query):
        return int(self.lines(database, query)[0] or 0)

    def ids(self, database, query):
        return sorted(self.lines(database, query))

    def ledger(self, *types):
        names = ", ".join(f"'{one}'" for one in types)
        return self.ids("trading", f"SELECT business_key FROM $ledger_events WHERE type IN ({names})")

    def withdrawals(self, *states):
        names = ", ".join(f"'{one}'" for one in states)
        return self.ids("payments", f"SELECT id FROM $withdrawals WHERE status IN ({names})")

    def events(self):
        found = []
        for service in PUBLISHERS:
            query = f"SELECT payload->>'id' FROM shared.outbox WHERE subject LIKE '%.{self.organization}'"
            found += self.lines(service, query)
        return sorted(found)

    def under_way(self):
        """What the background jobs still have to do."""
        left = {
            f"events of {one}": self.number(one, "SELECT count(*) FROM shared.outbox WHERE published_at IS NULL")
            for one in PUBLISHERS
        }
        left["withdrawals"] = len(self.withdrawals("requested", "debited", "failed"))
        left["openings"] = self.number("markets", "SELECT count(*) FROM $markets WHERE status = 'opening'")
        left["memberships"] = self.number("tenants", "SELECT count(*) FROM shared.identity_sync WHERE NOT routine")
        # What a killed copy was holding comes to another one after half a minute, and until then a book lacks it.
        left["events not read"] = stack.unread_events()
        return left


def settle(report, storm):
    check, cast = report.check, storm.cast
    books = Books(cast.organization)

    def same(what, one, other):
        seen = f"{one} instead of {other}"
        if isinstance(one, (list, set)):
            twice = len(one) - len(set(one))
            seen = f"missing {sorted(set(other) - set(one))}, too many {sorted(set(one) - set(other))}, {twice} twice"
        check(what, one == other, seen)

    left = wait_until(books.under_way, lambda now: not any(now.values()), seconds=150, pause=2)
    check("the background jobs finish what was interrupted", not any(left.values()), left)
    credits(same, books)
    trades(same, books, storm)
    same_events(same, books, cast)
    provider(check, books)
    members(same, books, storm)


def credits(same, books):
    paid = books.ids("payments", "SELECT id FROM $deposits WHERE status = 'succeeded'")
    same(
        f"each of the {len(paid)} paid deposits is credited once, and nothing else",
        books.ledger("DepositCredited"),
        paid,
    )
    same(
        "each withdrawal is debited once",
        books.ledger("WithdrawalDebited"),
        books.withdrawals("debited", "paid_out", "refunded", "failed"),
    )
    same("each refused one is refunded once", books.ledger("WithdrawalRefunded"), books.withdrawals("refunded"))
    came = books.number("payments", "SELECT coalesce(sum(amount::bigint), 0) FROM $deposits WHERE status = 'succeeded'")
    went = books.number(
        "payments", "SELECT coalesce(sum(amount::bigint), 0) FROM $withdrawals WHERE status IN ('debited', 'paid_out')"
    )
    balances = books.number("trading", "SELECT sum(balance_micro) FROM $accounts")
    yes, no = (
        books.number("trading", f"SELECT coalesce(sum({one}_micro), 0) FROM $positions") for one in ("yes", "no")
    )
    same("there are as many YES as NO shares", yes, no)
    # A pair of shares is worth the credit that was paid for it.
    same("accounts and shares hold what was paid in less what was paid out", balances + yes, (came - went) * MICRO)


def trades(same, books, storm):
    booked = set(books.ledger("SharesBought", "SharesSold"))
    same(f"each of the {len(booked)} trades was told to somebody, and none that is not there", storm.trades, booked)
    states = "SELECT {} || ' ' || status FROM ${} WHERE status IN ('open', 'closed', 'resolved')"
    same(
        "trading knows every market as markets does",
        books.ids("trading", states.format("market_id", "market_state")),
        books.ids("markets", states.format("id", "markets")),
    )
    query = "SELECT count(*) FROM $positions JOIN $market_state USING (market_id) WHERE status = 'resolved'"
    same("nobody holds shares of a resolved market", books.number("trading", query), 0)
    code, printed = stack.command("trading", "replay", "--tenant", books.organization)
    same("trading's balances are what its ledger adds up to", (code, "0 differences" in printed), (0, True))

    def shown():
        table = "$market_summaries JOIN $projection_checkpoints ON version = projection_version AND state = 'active'"
        return books.ids("market_data", f"SELECT market_id || ' ' || trade_count FROM {table}")

    traded = books.ids(
        "trading", "SELECT market_id || ' ' || trade_sequence FROM $market_state WHERE status <> 'funded'"
    )
    same("market-data has counted the same trades", wait_until(shown, lambda now: now == traded, SENT_AGAIN), traded)


def same_events(same, books, cast):
    wanted = books.events()
    logged = wait_until(
        lambda: books.ids("audit", "SELECT event_id FROM $audit_entries"), lambda now: now == wanted, SENT_AGAIN
    )
    same(f"the audit log has each of the {len(wanted)} events once", logged, wanted)
    answer = cast.do(cast.ana, "audit", "GET", "/v1/audit/verify")
    same("and its chain holds", (answer.get("valid"), answer.get("entries")), (True, len(wanted)))
    for service in ("trading", "market-data"):
        code, printed = stack.command(service, "parked")
        same(
            f"{service} has set no event aside",
            (code, bool(re.search(r'No parked events|"found":0\b', printed))),
            (0, True),
        )


def provider(check, books):
    merchant = stack.setting("payment-provider", "PROVIDER_API_KEY")
    wrong = []
    lines = books.lines(
        "payments", "SELECT provider_payout_id || ' ' || amount FROM $withdrawals WHERE status = 'paid_out'"
    )
    for line in lines:
        payout, amount = line.split()
        answer = call("GET", f"{PROVIDER}/v1/payouts/{payout}", token=merchant)
        if not answer.says(200, status="paid", amount=int(amount)):
            wrong.append(str(answer))
    check(f"the provider has paid each of the {len(lines)} payouts, with its amount", not wrong, wrong[:3])


def members(same, books, storm):
    query = f"SELECT user_id || ' ' || role FROM shared.memberships WHERE tenant_id = '{books.organization}'"
    roles = dict(line.split() for line in books.lines("tenants", query))
    joined = [person for person in storm.newcomers if person.id in roles]
    same("an invite for three has let in three of four, twice", len(joined), 6)
    person = storm.promoted
    organization = books.organization
    same(
        "Keycloak has the last role of the member whose role went up and down",
        groups_in(person.token(organization, fresh=True)),
        {organization: [f"/{roles[person.id]}"]},
    )
    pending = [ask("tenants", "GET", "/v1/me", one.token()).get("identityPending") for one in joined]
    same("and knows everybody who has joined", pending, [False] * len(joined))
