"""After the storm: what people paid and were told, held against the databases of the services and the provider.

No service is asked about its own books. What people were told is written down in cast.py and storm.py as it happens.
"""

import re

import stack
from cast import MICRO
from organization import groups_in
from report import wait_until
from stack import PROVIDER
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
        """The ids of what was booked."""
        names = ", ".join(f"'{one}'" for one in types)
        return self.ids("trading", f"SELECT business_key FROM $ledger_events WHERE type IN ({names})")

    def booked(self, kind):
        """The same with whose account it was and how much, as entry() writes it."""
        columns = "business_key, substr(stream_id, 9), (data->>'amountMicro')::bigint"
        return self.ids("trading", f"SELECT concat_ws(' ', {columns}) FROM $ledger_events WHERE type = '{kind}'")

    def withdrawals(self, *states):
        names = ", ".join(f"'{one}'" for one in states)
        columns = f"id, user_id, amount::bigint * {MICRO}"
        return self.ids("payments", f"SELECT concat_ws(' ', {columns}) FROM $withdrawals WHERE status IN ({names})")

    def with_status(self, table, *states):
        names = ", ".join(f"'{one}'" for one in states)
        database = "markets" if table == "markets" else "payments"
        return self.ids(database, f"SELECT id FROM ${table} WHERE status IN ({names})")

    def members(self):
        """The role of each member."""
        query = f"SELECT user_id || ' ' || role FROM shared.memberships WHERE tenant_id = '{self.organization}'"
        return dict(line.split() for line in self.lines("tenants", query))

    def published(self):
        found = []
        for service in PUBLISHERS:
            query = f"SELECT payload->>'id' FROM shared.outbox WHERE subject LIKE '%.{self.organization}'"
            found += self.lines(service, query)
        return sorted(found)

    def owed(self):
        """The events that there have to be by the state of each thing, whether or not one was written: type and id."""
        settled = self.with_status("markets", "resolved")
        closed = [*settled, *self.with_status("markets", "closed")]
        refunded = self.with_status("withdrawals", "refunded")
        events = {
            "tenants.TenantCreated": [self.organization],
            "tenants.MemberJoined": self.members(),
            "payments.DepositSucceeded": self.with_status("deposits", "succeeded"),
            "payments.DepositFailed": self.with_status("deposits", "failed"),
            "payments.WithdrawalSucceeded": self.with_status("withdrawals", "paid_out"),
            "payments.WithdrawalFailed": refunded,
            "markets.MarketOpened": [*closed, *self.with_status("markets", "open")],
            "markets.MarketClosed": closed,
            "markets.MarketResolved": settled,
            "trading.MarketFunded": self.ledger("MarketFundingPaid"),
            "trading.MarketSettled": settled,
            "trading.TradeExecuted": self.ledger("SharesBought", "SharesSold"),
            "trading.WithdrawalRefunded": refunded,
        }
        return {f"si.chance.{event}.v1": sorted(ids) for event, ids in events.items()}

    def recorded(self, types):
        """The entries of the audit log of these types, by the id that each is about."""
        names = ("depositId", "withdrawalId", "tradeId", "marketId", "userId", "tenantId")
        about = ", ".join(f"payload->>'{name}'" for name in names)
        found = {one: [] for one in types}
        for line in self.lines("audit", f"SELECT event_type || ' ' || coalesce({about}) FROM $audit_entries"):
            event, one = line.split()
            if event in found:
                found[event].append(one)
        return {event: sorted(ids) for event, ids in found.items()}

    def under_way(self, paid):
        """What the background jobs still have to do."""
        left = {
            f"events of {one}": self.number(one, "SELECT count(*) FROM shared.outbox WHERE published_at IS NULL")
            for one in PUBLISHERS
        }
        # The provider sends its webhook again while payments is away.
        left["paid deposits"] = len(set(paid) - set(self.with_status("deposits", "succeeded")))
        left["withdrawals"] = len(self.withdrawals("requested", "debited", "failed"))
        left["openings"] = len(self.with_status("markets", "opening"))
        left["memberships"] = self.number("tenants", "SELECT count(*) FROM shared.identity_sync WHERE NOT routine")
        # What a killed copy was holding comes to another one after half a minute, and until then a book lacks it.
        left["events not read"] = stack.unread_events()
        return left


def entry(one, person, credits):
    """A movement of credits as the ledger has it."""
    return f"{one} {person} {credits * MICRO}"


def settle(report, storm, seconds):
    check, cast = report.check, storm.cast
    books = Books(cast.organization)

    def same(what, one, other):
        seen = f"{one} instead of {other}"
        if isinstance(one, (list, set)):
            twice = len(one) - len(set(one))
            seen = f"missing {sorted(set(other) - set(one))}, too many {sorted(set(one) - set(other))}, {twice} twice"
        check(what, one == other, seen)

    left = wait_until(lambda: books.under_way(cast.paid), lambda now: not any(now.values()), seconds=150, pause=2)
    check("the background jobs finish what was interrupted", not any(left.values()), left)
    happened = {
        "deposits": len(books.ledger("DepositCredited")),
        "payouts": len(books.withdrawals("paid_out")),
        "buys": len(books.ledger("SharesBought")),
        "sales": len(books.ledger("SharesSold")),
    }
    rare = {"refunds": len(books.withdrawals("refunded")), "markets": len(books.with_status("markets", "resolved"))}
    print(f"      in the books: {happened | rare}", flush=True)
    # A storm in which nothing happens has nothing to get wrong.
    enough = min(happened.values()) >= seconds / 4 and min(rare.values()) > 0
    check("enough has happened to be worth counting", enough, happened | rare)
    credits(same, books, cast)
    withdrawals(check, same, books, storm)
    trades(same, books, storm)
    same_events(same, books, cast)
    members(same, books, storm)
    calls = [
        f"{copy.name}: {line.get('msg')}"
        for copy in storm.chaos.copies
        for line in stack.log_lines(copy.name)
        if line.get("needsPerson")
    ]
    check("no service has called a person", not calls, calls[:5])


def credits(same, books, cast):
    paid = sorted(entry(one, *payment) for one, payment in cast.paid.items())
    same(
        f"each of the {len(paid)} deposits somebody paid is credited once, to that person and in full",
        books.booked("DepositCredited"),
        paid,
    )
    same("payments counts the same ones as paid", books.with_status("deposits", "succeeded"), sorted(cast.paid))
    came = sum(amount for _, amount in cast.paid.values())
    query = "SELECT coalesce(sum(amount::bigint), 0) FROM $withdrawals WHERE status = 'paid_out'"
    went = books.number("payments", query)
    balances = books.number("trading", "SELECT sum(balance_micro) FROM $accounts")
    yes, no = (
        books.number("trading", f"SELECT coalesce(sum({one}_micro), 0) FROM $positions") for one in ("yes", "no")
    )
    same("there are as many YES as NO shares", yes, no)
    # A pair of shares is worth the credit that was paid for it.
    same("accounts and shares hold what was paid in less what was paid out", balances + yes, (came - went) * MICRO)


def withdrawals(check, same, books, storm):
    told = {entry(one, *asked) for one, asked in storm.asked_out.items()}
    ended = {state: books.withdrawals(state) for state in ("paid_out", "refunded", "rejected")}
    debited = sorted([*ended["paid_out"], *ended["refunded"]])
    unknown = set(debited) - told, told - set(debited) - set(ended["rejected"])
    check("payments has the withdrawals that people were told of, and no others", not any(unknown), unknown)
    same("each is debited once, from the one who asked", books.booked("WithdrawalDebited"), debited)
    refunded = ended["refunded"]
    same(f"each of the {len(refunded)} refused ones is refunded once", books.booked("WithdrawalRefunded"), refunded)

    merchant = stack.setting("payment-provider", "PROVIDER_API_KEY")
    query = "SELECT provider_payout_id, amount, status FROM $withdrawals WHERE provider_payout_id IS NOT NULL"
    payouts = [line.split("|") for line in books.lines("payments", query)]
    wrong = []
    for payout, amount, status in payouts:
        answer = call("GET", f"{PROVIDER}/v1/payouts/{payout}", token=merchant)
        if not answer.says(200, status="paid" if status == "paid_out" else "failed", amount=int(amount)):
            wrong.append(f"{status} here, {answer}")
    check(f"the provider has paid {len(ended['paid_out'])} of them, and none that was refunded", not wrong, wrong[:3])
    same("and has made no payout that payments does not know", storm.payouts_made(), len(payouts))


def trades(same, books, storm):
    trade = "FROM $ledger_events WHERE type IN ('SharesBought', 'SharesSold')"
    booked = set(books.ids("trading", f"SELECT business_key || ' ' || substr(stream_id, 9) {trade}"))
    same(
        f"each of the {len(booked)} trades was told to the one it is booked for, and none that is not there",
        storm.trades,
        booked,
    )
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
    wanted = books.published()
    logged = wait_until(
        lambda: books.ids("audit", "SELECT event_id FROM $audit_entries"), lambda now: now == wanted, SENT_AGAIN
    )
    same(f"the audit log has each of the {len(wanted)} published events once", logged, wanted)
    owed = books.owed()
    recorded = books.recorded(owed)
    wrong = {event: (recorded[event], ids) for event, ids in owed.items() if recorded[event] != ids}
    same("and one for everything that has happened to credits, markets and members", wrong, {})
    answer = cast.do(cast.ana, "audit", "GET", "/v1/audit/verify")
    same("and its chain holds", (answer.get("valid"), answer.get("entries")), (True, len(wanted)))
    for service in ("trading", "market-data"):
        code, printed = stack.command(service, "parked")
        same(
            f"{service} has set no event aside",
            (code, bool(re.search(r'No parked events|"found":0\b', printed))),
            (0, True),
        )


def members(same, books, storm):
    roles = books.members()
    joined = [person for person in storm.newcomers if person.id in roles]
    same("an invite for three has let in three of four, twice", len(joined), 6)
    organization = books.organization
    up_and_down = [storm.promoted]
    for what, people in (("everybody who has joined", joined), ("the last role of who went up and down", up_and_down)):
        same(
            f"Keycloak knows {what}",
            {one.name: groups_in(one.token(organization, fresh=True)) for one in people},
            {one.name: {organization: [f"/{roles[one.id]}"]} for one in people},
        )
