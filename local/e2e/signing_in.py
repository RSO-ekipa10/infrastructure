"""The other ways in, beside the password: Google and the reset by mail."""

from urllib.parse import parse_qs, urlsplit

import stack
from keycloak import APP, LOGIN, NEW_PASSWORD, REALM
from keycloak import Login, Person, admin, ask_for_reset, claims, mailed_link, mails_to
from web import Browser


def google(report, _):
    """Up to Google's door. The client of compose.yaml is a stand-in, and nothing here leaves this machine."""
    check, need = report.check, report.need
    browser = Browser(APP)
    page = Login(browser).page
    link = page.link("/realms/chance/broker/google/login")
    need("the login page offers Google next to the password", link and LOGIN in page.forms, page)
    door = urlsplit(browser.open(link).url)
    check("the link leads to Google", (door.scheme, door.hostname) == ("https", "accounts.google.com"), door.geturl())
    asked = {name: values[0] for name, values in parse_qs(door.query).items()}
    ours = {
        "client_id": stack.setting("keycloak", "GOOGLE_CLIENT_ID"),
        "redirect_uri": f"{REALM}/broker/google/endpoint",
        "scope": "openid email profile",
    }
    seen = {name: asked.get(name) for name in ours}
    check("with this Keycloak's client, the way back and no more than address and name", seen == ours, seen)

    flow = "chance first broker login"
    provider = admin("GET", "identity-provider/instances/google")
    check("a first login runs the realm's own flow", provider.says(200, firstBrokerLoginFlowAlias=flow), provider)
    executions = admin("GET", f"authentication/flows/{flow.replace(' ', '%20')}/executions").data
    found = {one.get("providerId"): one["requirement"] for one in executions}
    asks = {found.get("idp-confirm-link"), found.get("idp-username-password-form")}
    check("which links an account that exists only after its password", asks == {"REQUIRED"}, found)
    shortcuts = {"idp-auto-link", "idp-email-verification", "idp-review-profile"} & set(found)
    check("never by itself, by a mailed link or with an edited address", not shortcuts, sorted(shortcuts))


def password_reset(report, _):
    check, need, person = report.check, report.need, Person("vid")
    person.sign_up()
    forgotten, elsewhere = person.password, Browser(APP)
    stranger = Browser(APP)
    nobody = ask_for_reset(stranger, Login(stranger).page, f"nobody-{stack.RUN}")
    before = len(mails_to(person.email))
    login = Login(elsewhere)
    page = ask_for_reset(elsewhere, login.page, person.username)
    same = page.text == nobody.text
    check("the page does not tell whether an account of that name exists", same, f"{page}\n{nobody}")
    link = mailed_link(person.email, before)
    page = elsewhere.open(link)
    need("the mailed link asks for a new password", list(page.forms) == [NEW_PASSWORD], page)
    other = Login(person.browser).page
    check("and has signed the other browser out already", LOGIN in other.forms, other)
    late = Browser(APP)
    entered = person.enter(Login(late).page, late, forgotten)
    need("until there is a new one, the old password still signs in", entered.app, entered)
    page = person.choose_password(page, elsewhere)
    need("the new one ends in the web app", page.app, page)
    check("in the same account", claims(login.token(page))["sub"] == person.id, page)
    page = Login(late).page
    check("and signs out whoever came in with the old one", LOGIN in page.forms, page)
    page = Login(person.browser).page
    page = person.enter(page, password=forgotten)
    check("the old password is refused", LOGIN in page.forms and "Invalid username or password." in page.text, page)
    page = person.enter(page)
    check("the new one signs in", page.app, page)
    page = Browser(APP).open(link)
    check("the link works only once", not page.forms and not page.app, page)
