"""Credits in, a market, its share links, credits out, and what is left in the books."""

import re
import time
import uuid

import stack
from cast import MICRO
from keycloak import APP
from organization import groups_in, reaches_keycloak
from report import wait_until
from stack import METRICS, PROVIDER, ask
from web import call


def key():
    return str(uuid.uuid4())


def draft(question):
    tomorrow = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86_400))
    return {
        "question": question,
        "closeTime": tomorrow,
        "startingPrice": 0.5,
        "fundingAmount": 1000,
        "sharing": {"whoMayShare": "admins", "linkTypes": ["members", "profiles", "everyone"]},
    }


def funds(report, cast, amount):
    before = cast.balance(cast.ana)
    _, _, ended = cast.deposit(cast.ana, amount)
    good = ended.get("status") == "succeeded" and cast.balance_is(cast.ana, before + amount * MICRO)
    report.need("ana has the credits that her markets begin with", good, ended)


def deposits(report, cast):
    check, need, ana, bor = report.check, report.need, cast.ana, cast.bor
    ready = wait_until(lambda: cast.portfolio(ana), lambda answer: answer.status != 503)
    need("trading has set the new organization up", ready.says(200, balanceMicro=0), ready)
    page, pressed, ended = cast.deposit(ana, 5000)
    need("ana's deposit opens a page of the payment provider", page.status == 200 and pressed, page)
    check("the page names the amount", re.search(r"\b50[.,]00\b", page.text), page)
    back = pressed.headers["Location"] or ""
    check("the pay button leads back to the web app", back.startswith(f"{APP}/deposits/success"), pressed)
    need("the provider's webhook ends the deposit", ended.says(200, status="succeeded"), ended)
    need("trading credits it", cast.balance_is(ana, 5000 * MICRO), cast.portfolio(ana))
    _, _, ended = cast.deposit(bor, 2000)
    need("bor deposits as well", ended and cast.balance_is(bor, 2000 * MICRO), ended)
    _, _, ended = cast.deposit(bor, 300, "decline")
    check("a declined payment fails the deposit", ended.says(200, status="failed", failureReason="declined"), ended)

    def order(amount, with_key):
        return cast.do(bor, "payments", "POST", "/v1/deposits", body={"amount": amount}, key=with_key)

    again = key()
    first, second, other = order(40, again), order(40, again), order(41, again)
    need("an order repeated with its key is the same deposit", first.says(201, id=second.get("id")), second)
    reused = other.get("code") == "idempotency_key_reused"
    check("and with another amount it is refused", reused and other.status in (409, 422), other)
    answer = ask("payments", "GET", f"/v1/deposits/{first.data['id']}", cast.eva.token(cast.evas))
    check("eva does not see bor's deposit", answer.status == 404, answer)
    check("none of this has changed bor's credits", cast.balance(bor) == 2000 * MICRO, cast.portfolio(bor))


def trading(report, cast):
    check, need, ana, bor = report.check, report.need, cast.ana, cast.bor
    wanted = draft(f"Does the run {stack.RUN} pass?")
    answer = cast.do(bor, "markets", "POST", "/v1/markets", body=wanted)
    check("bor may not make a market", answer.status == 403, answer)
    made = cast.do(ana, "markets", "POST", "/v1/markets", body=wanted)
    need("ana makes one, as a draft", made.says(201, status="draft"), made)
    market = cast.market = made.data["id"]
    here = f"/v1/markets/{market}"
    answer = cast.do(bor, "markets", "GET", here)
    check("bor does not see the draft", answer.status == 404, answer)
    answer = cast.do(ana, "markets", "POST", f"{here}/open")
    check("ana opens it", answer.status in (200, 202), answer)
    answer = wait_until(lambda: cast.do(bor, "markets", "GET", here), lambda now: now.get("status") == "open")
    need("and bor sees it", answer.says(200, status="open"), answer)
    check("the funding has left ana's credits", cast.balance_is(ana, 4000 * MICRO), cast.portfolio(ana))
    answer = ask("markets", "GET", here, cast.eva.token(cast.evas))
    check("for eva's organization it does not exist", answer.status == 404, answer)

    def quote():
        return cast.do(bor, "trading", "GET", f"/v1/trading/quote?marketId={market}&side=YES&amount=40")

    offered = wait_until(quote, lambda answer: answer.status == 200)
    need("the market maker offers shares", offered.status == 200, offered)
    again = key()
    bought = cast.buy(bor, 40, again)
    as_quoted = bought.says(201, sharesMicro=offered.data["sharesMicro"], balanceMicro=1960 * MICRO)
    need("bor buys YES for 40 credits, at the price of the quote", as_quoted, bought)
    answer = cast.buy(bor, 40, again)
    check("the order repeated with its key is the same trade", answer.says(200, tradeId=bought.data["tradeId"]), answer)
    answer = cast.buy(bor, 41, again)
    check("and with another amount it is refused", answer.says(422, code="idempotency_key_reused"), answer)
    answer = cast.buy(ana, 40, key())
    check("ana, who runs the market, may not trade", answer.status == 403, answer)
    answer = cast.buy(bor, 90_000, key())
    too_much = answer.get("code") in ("insufficient_credits", "insufficient_liquidity")
    check("bor cannot spend more than there is", answer.status == 409 and too_much, answer)
    before = offered.data["averagePriceMicro"]
    dearer = wait_until(quote, lambda answer: answer.get("averagePriceMicro", 0) > before)
    check("the market maker asks more for the next YES", dearer.get("averagePriceMicro", 0) > before, dearer)

    ten = {"marketId": market, "side": "YES", "sharesMicro": 10 * MICRO}
    sold = cast.do(bor, "trading", "POST", "/v1/trading/sales", body=ten, key=key())
    need("bor sells ten of the shares", sold.status == 201 and 0 < sold.data["proceedsMicro"] < 10 * MICRO, sold)
    left = (cast.balance(bor), cast.shares(bor))
    right = (1960 * MICRO + sold.data["proceedsMicro"], bought.data["sharesMicro"] - 10 * MICRO)
    check("which leaves the right credits and shares", left == right, f"{left} instead of {right}")

    query = """query ($id: ID!, $sequence: Long) {
      market(id: $id, afterSequence: $sequence) {
        status tradeCount history(interval: ONE_MINUTE) { buckets { trades } }
      }
    }"""
    asked = {"query": query, "variables": {"id": market, "sequence": sold.data["tradeSequence"]}}

    def shown(answer):
        return (answer.get("data") or {}).get("market") or {"history": {"buckets": []}}

    def ask_market_data():
        return cast.do(bor, "market-data", "POST", "/v1/market-data/graphql", body=asked)

    answer = wait_until(ask_market_data, lambda now: shown(now).get("tradeCount") == 2)
    seen = shown(answer)
    check("market-data has both trades", seen.get("status") == "OPEN" and seen.get("tradeCount") == 2, answer)
    counted = sum(bucket["trades"] for bucket in seen["history"]["buckets"])
    check("and shows them in the price history", counted == 2, answer)


def sharing(report, cast):
    check, need, ana, bor, eva = report.check, report.need, cast.ana, cast.bor, cast.eva
    links = f"/v1/markets/{cast.market}/share-links"
    home = eva.token(cast.evas)

    def share(**what):
        made = cast.do(ana, "markets", "POST", links, body=what)
        need(f"ana makes a link of the type {what['type']}", made.status == 201, made)
        return made.data

    def look(link, token=None):
        return ask("markets", "POST", "/v1/shared-markets/lookup", token, {"token": link["token"]})

    def join(link):
        return ask("tenants", "POST", "/v1/share-joins", home, {"token": link["token"]})

    answer = cast.do(bor, "markets", "POST", links, body={"type": "everyone"})
    check("bor may not share a market that only admins share", answer.status == 403, answer)
    everyone = share(type="everyone")
    answer = look(everyone)
    shown = answer.says(200, next=["sign_in"]) and answer.data["market"]["id"] == cast.market
    check("without an account it shows the market and offers to sign in", shown, answer)
    members = share(type="members")
    answer = look(members, home)
    check("eva does not see the market through it", answer.says(403, code="share_link_not_permitted"), answer)
    answer = join(members)
    check("and does not get in with it", answer.status == 403, answer)
    answer = join(share(type="profiles", emails=[bor.email]))
    check("nor with one for bor's address", answer.status == 403, answer)
    answer = join(share(type="profiles", emails=[eva.email]))
    need("the one for eva's address lets eva join as a trader", answer.says(200, joined=True, role="trader"), answer)
    reaches_keycloak(report, eva)
    seen = {one: groups_in(eva.token(one, fresh=True)) for one in (cast.organization, cast.evas)}
    right = {
        cast.organization: {cast.organization: ["/trader"]},
        cast.evas: {cast.evas: ["/tenant-admin"]},
    }
    check("eva's token names one organization at a time, with the role there", seen == right, seen)
    answer = cast.do(ana, "markets", "DELETE", f"{links}/{everyone['id']}")
    check("ana takes the link for everyone back", answer.status == 204, answer)
    answer = look(everyone)
    check("it shows nothing any more", answer.status == 404, answer)


def withdrawals(report, cast):
    check, need, bor = report.check, report.need, cast.bor
    before = cast.balance(bor)
    answer = cast.withdraw(bor, 500, key())
    need("bor's withdrawal is paid out", answer.says(200, status="paid_out"), answer)
    check("the credits are less by exactly that", cast.balance(bor) == before - 500 * MICRO, cast.portfolio(bor))
    counted = call("GET", METRICS["trading"]).text
    over_rest = 'route="/v1/internal/debits"' in counted
    check("the debit went over gRPC: nobody called trading's REST route for it", not over_rest)
    answer = cast.withdraw(bor, 900_000, key())
    check("nor is more withdrawn than there is", answer.says(409, code="insufficient_credits"), answer)

    def refuse_payouts(on):
        merchant = stack.setting("payment-provider", "PROVIDER_API_KEY")
        return call("PUT", f"{PROVIDER}/v1/test-mode", body={"declinePayouts": on}, token=merchant)

    need("the provider is told to refuse payouts", refuse_payouts(True).status == 200)
    try:
        answer = cast.withdraw(bor, 200, key())
    finally:
        refuse_payouts(False)
    check("a refused payout ends in a refund", answer.says(200, status="refunded", reason="declined"), answer)
    check("and the credits are back", cast.balance_is(bor, before - 500 * MICRO), cast.portfolio(bor))


def settlement(report, cast):
    check, need, ana, bor = report.check, report.need, cast.ana, cast.bor
    here = f"/v1/markets/{cast.market}"
    before, shares = cast.balance(bor), cast.shares(bor)
    answer = cast.do(ana, "markets", "POST", f"{here}/close")
    need("ana closes the market", answer.says(200, status="closed"), answer)
    answer = cast.do(ana, "markets", "POST", f"{here}/resolve", body={"outcome": "YES"})
    need("and resolves it as YES", answer.says(200, status="resolved", outcome="YES"), answer)
    check("each of bor's YES shares pays a credit", cast.balance_is(bor, before + shares), cast.portfolio(bor))
    left, right = cast.balance(ana) + cast.balance(bor), (cast.paid_in - cast.paid_out) * MICRO
    check("ana and bor have what was paid in less what was paid out", left == right, f"{left} instead of {right}")
    answer = cast.buy(bor, 5, key())
    check("nobody buys in it any more", answer.says(409, code="market_not_open"), answer)


def suspension(report, cast):
    check, need, ana, bor = report.check, report.need, cast.ana, cast.bor
    tenant = f"/v1/tenants/{cast.organization}"

    def another_market():
        question = "Does a suspended organization make markets?"
        return cast.do(ana, "markets", "POST", "/v1/markets", body=draft(question))

    def refused(answer):
        return answer.says(403, code="tenant_suspended")

    reason = {"reason": "End-to-end run"}
    answer = ask("tenants", "POST", f"{tenant}/suspend", cast.platform.token(), reason)
    need("the platform admin suspends the organization", answer.says(200, status="suspended"), answer)
    answer = wait_until(another_market, refused)
    check("markets refuses its new markets", refused(answer), answer)
    answer = wait_until(lambda: cast.buy(bor, 5, key()), refused)
    check("trading refuses its orders", refused(answer), answer)
    answer = cast.do(ana, "tenants", "POST", f"{tenant}/invites", body={})
    check("tenants refuses its invites", refused(answer), answer)
    answer = cast.withdraw(bor, 10, key())
    check("but bor still gets credits out", answer.says(200, status="paid_out"), answer)
    answer = ask("tenants", "POST", f"{tenant}/reactivate", cast.platform.token())
    check("the platform admin lets it work again", answer.says(200, status="active"), answer)
    answer = wait_until(another_market, lambda now: not refused(now))
    check("and ana can make markets again", answer.status == 201, answer)


def books(report, cast):
    """What the run has left behind, once everything has arrived everywhere."""
    check, ana = report.check, cast.ana
    markets = ("MarketOpened", "MarketClosed", "MarketResolved", "ShareLinkCreated", "ShareLinkRevoked")
    events = {
        "tenants": ("TenantCreated", "MemberJoined", "TenantSuspended", "TenantReactivated"),
        "markets": markets,
        "trading": ("MarketFunded", "TradeExecuted", "MarketSettled", "WithdrawalRefunded"),
        "payments": ("DepositSucceeded", "DepositFailed", "WithdrawalSucceeded", "WithdrawalFailed"),
    }
    wanted = {f"si.chance.{service}.{event}.v1" for service, names in events.items() for event in names}

    def by_type(answer):
        return {entry["eventType"]: entry for entry in answer.get("items") or []}

    log = wait_until(
        lambda: cast.do(ana, "audit", "GET", "/v1/audit?limit=100"), lambda answer: wanted <= set(by_type(answer))
    )
    found = by_type(log)
    check(f"the audit log has all {len(wanted)} kinds of events", wanted <= set(found), sorted(wanted - set(found)))
    actors = {event: found.get(f"si.chance.markets.{event}.v1", {}).get("actor") for event in markets}
    check("it names ana for what she did with the market", set(actors.values()) == {ana.id}, actors)
    answer = cast.do(ana, "audit", "GET", "/v1/audit/verify")
    check("its chain holds", answer.says(200, valid=True, entries=len(log.get("items") or [])), answer)
    answer = cast.do(cast.bor, "audit", "GET", "/v1/audit")
    check("bor may not read it", answer.status == 403, answer)

    code, printed = stack.command("trading", "replay", "--tenant", cast.organization)
    check("trading's balances are what its ledger adds up to", code == 0 and "0 differences" in printed, printed)
    for service in ("trading", "market-data"):
        code, printed = stack.command(service, "parked")
        nothing = re.search(r'No parked events|"found":0\b', printed)
        check(f"{service} has set no event aside", code == 0 and nothing, printed)
    for service, address in METRICS.items():
        # The market maker is asked for nothing but its health, which nobody counts.
        name = "market_maker_quote_runs_total" if service == "market-maker" else "http_requests_total"
        answer = call("GET", address)
        lines = [line for line in answer.text.splitlines() if line.startswith(f"{name}{{")]
        counted = sum(float(line.split()[-1]) for line in lines)
        check(f"{service} counts what it does", answer.status == 200 and counted > 0, answer)
    for service in stack.SERVICES:
        errors = [line for line in stack.log_lines(service) if line.get("level", 0) >= 50]
        check(f"{service} has logged no error", not errors, errors[:3])
