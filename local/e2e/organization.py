"""From the first login to an organization with members."""

import stack
from keycloak import APP, LOGIN, NEW_PASSWORD, SIGN_UP
from keycloak import Login, account, admin, claims, mail_text, mailed_link, mails_to
from report import wait_until
from stack import ask
from web import Browser


def groups_in(token):
    """The organizations that a token names, each with the member's groups there."""
    return {alias: entry.get("groups") for alias, entry in (claims(token).get("organization") or {}).items()}


def platform_admin(report, cast):
    check, need, person = report.check, report.need, cast.platform
    login = Login(person.browser)
    page = person.enter(login.page)
    if LOGIN in page.forms:
        # Not the first run on this stack. Back to how the import leaves the account, so that the step can be repeated.
        password = {"type": "password", "value": person.password, "temporary": True}
        admin("PUT", f"users/{account(person.username)['id']}/reset-password", password)
        page = person.enter(page)
    need("the temporary password opens nothing but the form for a new one", list(page.forms) == [NEW_PASSWORD], page)
    page = person.choose_password(page)
    need("the new password ends the login, with nothing else asked", page.app, page)
    token = person.remember(login.token(page))
    says = claims(token)
    check("the token names a platform admin and no other role", says["realm_access"]["roles"] == ["platform-admin"], says)
    check(
        "with a verified address and in no organization", says["email_verified"] is True and not groups_in(token), says
    )
    check("for the one audience that the services expect", says["aud"] == "chance", says)
    answer = ask("tenants", "GET", "/v1/tenants", token)
    check("the platform admin lists all organizations", answer.status == 200, answer)
    answer = ask("markets", "GET", "/v1/markets", token)
    check("but sees the markets of none", answer.status == 403, answer)


def sign_up(report, cast):
    check, need, ana = report.check, report.need, cast.ana
    login = ana.sign_up_form()
    need("the web app's link for a new account opens the sign-up form", SIGN_UP in login.page.forms, login.page)
    asked = set(login.page.forms[SIGN_UP]["fields"])
    check("the form asks for no password", not {"password", "password-confirm"} & asked, sorted(asked))
    page = ana.send_sign_up(login)
    need("after it Keycloak waits until the address is confirmed", "verify your email" in page.text.lower(), page)
    waiting = account(ana.username)
    check("until then the account has no password", waiting and waiting["credentials"] == [], waiting)
    check("and no verified address", waiting and waiting["emailVerified"] is False, waiting)
    link = mailed_link(ana.email)
    mails = mails_to(ana.email)
    check("one mail has come", len(mails) == 1, mails)
    check("with a word to people who did not sign up", "did not" in mail_text(mails[0]), mail_text(mails[0]))
    page = ana.browser.open(link)
    need("its link asks for a password", list(page.forms) == [NEW_PASSWORD], page)
    page = ana.choose_password(page)
    need("the password ends the sign-up in the web app", page.app, page)
    says = claims(ana.remember(login.token(page)))
    check("the token has the address as verified", says["email"] == ana.email and says["email_verified"] is True, says)
    elsewhere = Browser(APP)
    page = ana.enter(Login(elsewhere).page, elsewhere, "Not-the-password-1")
    refused = LOGIN in page.forms and "Invalid username or password." in page.text
    check("a wrong password is refused without a word on what was wrong", refused, page)
    page = ana.enter(page, elsewhere)
    check("the right one signs in from another browser", page.app, page)
    cast.bor.sign_up()
    cast.eva.sign_up()
    check("two more people sign up", cast.bor.id and cast.eva.id)


def reaches_keycloak(report, person):
    def mine():
        return ask("tenants", "GET", "/v1/me/organizations", person.token())

    answer = wait_until(mine, lambda now: now.get("identityPending") is False)
    report.need(f"the membership of {person.name} reaches Keycloak", answer.says(200, identityPending=False), answer)


def create(report, person, name):
    wanted = {"name": name, "slug": name.lower().replace(" ", "-")}
    answer = ask("tenants", "POST", "/v1/tenants", person.token(), wanted)
    role = (answer.get("membership") or {}).get("role")
    report.need(f"{person.name} creates an organization and is its admin at once", role == "tenant-admin", answer)
    reaches_keycloak(report, person)
    return answer.data["tenant"]["id"]


def organizations(report, cast):
    check, need, ana, bor, eva = report.check, report.need, cast.ana, cast.bor, cast.eva
    name = f"Alpha {stack.RUN}"
    alpha = cast.organization = create(report, ana, name)
    [found] = admin("GET", f"organizations?search={alpha}&exact=true&briefRepresentation=false").data or [{}]
    check("Keycloak has it under the tenant's id", found.get("alias") == alpha, found)
    attributes = found.get("attributes") or {}
    shown = {"displayName": [name], "status": ["active"]}
    check("with its name and status", {one: attributes.get(one) for one in shown} == shown, found)
    groups = {group["name"] for group in admin("GET", f"organizations/{found.get('id')}/groups").data or []}
    check("and a group for each of its roles", groups == {"tenant-admin", "trader"}, sorted(groups))
    seen = groups_in(ana.token(alpha))
    check("ana's token for it says tenant admin", seen == {alpha: ["/tenant-admin"]}, seen)
    same = {"name": "Another", "slug": f"alpha-{stack.RUN}"}
    answer = ask("tenants", "POST", "/v1/tenants", bor.token(), same)
    check("nobody else gets the same short name", answer.says(409, code="slug_taken"), answer)

    one_trader = {"role": "trader", "maxUses": 1}
    invite = cast.do(ana, "tenants", "POST", f"/v1/tenants/{alpha}/invites", body=one_trader)
    need("ana makes an invite for one trader", invite.status == 201 and invite.get("code"), invite)

    def accept(person, code):
        return ask("tenants", "POST", "/v1/invites/accept", person.token(), {"code": code})

    answer = accept(bor, "not-a-code-anybody-made")
    check("a made-up code is refused", answer.says(404, code="invite_not_found"), answer)
    answer = accept(bor, invite.data["code"])
    need("bor joins with the real one", answer.says(200, role="trader"), answer)
    answer = accept(bor, invite.data["code"])
    check("the same code again gives the same membership", answer.says(200, role="trader"), answer)
    answer = accept(eva, invite.data["code"])
    check("and is used up for everybody else", answer.says(410, code="invite_used_up"), answer)
    reaches_keycloak(report, bor)
    seen = groups_in(bor.token(alpha))
    check("bor's token for the organization says trader", seen == {alpha: ["/trader"]}, seen)

    members = f"/v1/tenants/{alpha}/members"
    answer = cast.do(ana, "tenants", "GET", members)
    roles = {one["userId"]: one["role"] for one in answer.get("items") or []}
    check("ana sees both members", roles == {ana.id: "tenant-admin", bor.id: "trader"}, answer)
    answer = cast.do(bor, "tenants", "GET", members)
    check("bor may not list them", answer.status == 403, answer)
    answer = cast.do(ana, "tenants", "PUT", f"{members}/{ana.id}/role", body={"role": "trader"})
    check("the only admin cannot step down", answer.says(409, code="last_admin"), answer)
    cast.evas = create(report, eva, f"Gamma {stack.RUN}")
    answer = ask("tenants", "GET", members, eva.token(cast.evas))
    check("for eva, who runs another organization, this one does not exist", answer.status == 404, answer)
