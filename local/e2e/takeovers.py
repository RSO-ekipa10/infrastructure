"""Attempts to get into somebody else's account, or to hold their address, as the README of identity lists them.

Google cannot be driven from here. A second realm of the same Keycloak takes its place: a provider set up like the
realm's Google, whose accounts the run makes itself.
"""

import functools
import secrets

import stack
from keycloak import APP, KEYCLOAK, LOGIN, NEW_PASSWORD, REALM, SIGN_UP
from keycloak import Login, Person, account, admin, ask_for_reset, claims, mail_text, mailed_link, mails_to
from report import wait_until
from web import Browser, call

# Keycloak gives the page "Account already exists" the id of the sign-up form.
EXISTS = SIGN_UP
STAND_IN = f"stand-in-{stack.RUN}"


@functools.cache
def _stand_in():
    google = admin("GET", "identity-provider/instances/google").data
    [mapper] = admin("GET", "identity-provider/instances/google/mappers").data
    secret = secrets.token_urlsafe(24)
    # The browser reaches the provider at the published port, Keycloak itself inside its container.
    outside, inside = f"{KEYCLOAK}/realms/{STAND_IN}", f"http://localhost:8080/realms/{STAND_IN}"
    config = {
        **{name: google["config"][name] for name in ("syncMode", "defaultScope")},
        "clientId": "chance",
        "clientSecret": secret,
        "issuer": outside,
        "authorizationUrl": f"{outside}/protocol/openid-connect/auth",
        "tokenUrl": f"{inside}/protocol/openid-connect/token",
        "jwksUrl": f"{inside}/protocol/openid-connect/certs",
        "useJwksUrl": "true",
        "validateSignature": "true",
    }
    same = {name: google[name] for name in ("enabled", "trustEmail", "firstBrokerLoginFlowAlias")}
    provider = {**same, "alias": STAND_IN, "providerId": "oidc", "config": config}
    template = mapper["config"]["template"].replace("google", STAND_IN)
    names = {
        **mapper,
        "id": None,
        "identityProviderAlias": STAND_IN,
        "config": {**mapper["config"], "template": template},
    }
    client = {"clientId": "chance", "secret": secret, "redirectUris": [f"{REALM}/broker/{STAND_IN}/endpoint"]}
    for answer in (
        admin("POST", "", {"realm": STAND_IN, "enabled": True}, realm=""),
        admin("POST", "clients", client, realm=STAND_IN),
        admin("POST", "identity-provider/instances", provider),
        admin("POST", f"identity-provider/instances/{STAND_IN}/mappers", names),
    ):
        if answer.status != 201:
            raise RuntimeError(f"no stand-in for Google: {answer}")


class ProviderAccount:
    """An account at the stand-in, with the address it claims there."""

    def __init__(self, name, email, proven=True):
        _stand_in()
        self.username, self.password = f"{name}-{stack.RUN}", secrets.token_urlsafe(15)
        person = {"username": self.username, "email": email, "emailVerified": proven, "enabled": True}
        password = {"type": "password", "value": self.password, "temporary": False}
        names = {"firstName": name.capitalize(), "lastName": "Test"}
        made = admin("POST", "users", {**person, **names, "credentials": [password]}, realm=STAND_IN)
        if made.status != 201:
            raise RuntimeError(f"no account at the stand-in: {made}")
        self.id = made.headers["Location"].split("/")[-1]

    def enter(self, browser):
        """Signs in to the web app through the provider, as far as Keycloak goes by itself."""
        login = Login(browser, kc_idp_hint=STAND_IN)
        return login, browser.submit(login.page, LOGIN, {"username": self.username, "password": self.password})


def links_of(user):
    return [link["identityProvider"] for link in admin("GET", f"users/{user}/federated-identity").data]


def signed_in(browser):
    """Whose account the web app would get in this browser without asking; None when Keycloak shows a login page."""
    login = Login(browser)
    return claims(login.token(login.page))["sub"] if login.page.app else None


def to_the_password(report, browser, page):
    """From "Account already exists" to the page that wants that account's password."""
    report.need("the provider's login stops at the account that has the address", "already exists" in page.text, page)
    page = browser.submit(page, EXISTS, {"submitAction": "linkAccount"})
    report.need("and goes on only with that account's password", LOGIN in page.forms, page)
    return page


def linking(report, _):
    """What has to work: a person adds the provider to an account of their own."""
    check, need, owner = report.check, report.need, Person("lan")
    owner.sign_up()
    provider, browser = ProviderAccount("lan-there", owner.email), Browser(APP)
    login, page = provider.enter(browser)
    page = to_the_password(report, browser, page)
    page = owner.enter(page, browser, "Not-the-password-1")
    check("a wrong password links nothing", LOGIN in page.forms and links_of(owner.id) == [], page)
    page = owner.enter(page, browser)
    need("the right one ends in the web app", page.app, page)
    check("in the account that was there before", claims(login.token(page))["sub"] == owner.id)
    login, page = provider.enter(Browser(APP))
    need("from then on the provider opens it without the password", page.app, page)
    check("and it is still the same account", claims(login.token(page))["sub"] == owner.id)


def squat(report, address):
    """A stranger signs up with the address of somebody else, with a password smuggled into the form."""
    stranger = Person(f"stranger{secrets.randbelow(10_000)}", email=address)
    smuggled = "Smuggled-in-1234"
    more = {"password": smuggled, "password-confirm": smuggled}
    waiting = stranger.send_sign_up(stranger.sign_up_form(), more)
    report.need("a stranger's sign-up waits for the mailed link", "verify your email" in waiting.text.lower(), waiting)
    has = account(stranger.username)
    report.check("a password added to the form is not stored", has["credentials"] == [], has)
    stranger.password = smuggled
    return stranger, waiting, has["id"]


def stays_out(report, stranger, waiting, owned):
    """The stranger tries everything that is left to try."""
    page = stranger.browser.open(waiting.url)
    report.check("the stranger's waiting page leads nowhere", not page.app and NEW_PASSWORD not in page.forms, page)
    report.check("the stranger's browser is not signed in", signed_in(stranger.browser) is None)
    browser = Browser(APP)
    page = stranger.enter(Login(browser).page, browser)
    report.check("the smuggled password opens nothing", LOGIN in page.forms, page)
    has = admin("GET", f"users/{owned}/credentials").data
    report.check("the account has one password, the owner's", [one["type"] for one in has] == ["password"], has)


def squatted_address(report, _):
    check, need = report.check, report.need

    # The owner follows the mail that the stranger's sign-up has sent.
    owner = Person("maja")
    stranger, waiting, squatted = squat(report, owner.email)
    owner.username = stranger.username
    warning = mail_text(mails_to(owner.email)[0])
    check("the mail tells people who did not sign up to leave the link alone", "did not" in warning, warning)
    page = owner.browser.open(mailed_link(owner.email))
    page = owner.browser.open(page.link("/login-actions/action-token"))
    need("whoever follows the link anyway chooses the password", list(page.forms) == [NEW_PASSWORD], page)
    owner.choose_password(page)
    check("and owns the account", claims(owner.token())["sub"] == squatted)
    stays_out(report, stranger, waiting, squatted)

    # The owner never opens that mail and comes in through the provider.
    owner = Person("nina")
    stranger, waiting, squatted = squat(report, owner.email)
    owner.username = stranger.username
    login, page = ProviderAccount("nina-there", owner.email).enter(owner.browser)
    page = to_the_password(report, owner.browser, page)
    check("no mail offers a way around it", len(mails_to(owner.email)) == 1, mails_to(owner.email))
    ask_for_reset(owner.browser, page, owner.email)
    page = owner.browser.open(mailed_link(owner.email, 1))
    # The address was never confirmed, so Keycloak mails a second link before it asks for the password.
    need("a reset has the owner confirm the address first", "verify your email" in page.text.lower(), page)
    page = owner.browser.open(mailed_link(owner.email, 2))
    need("and then choose the password", list(page.forms) == [NEW_PASSWORD], page)
    page = owner.choose_password(page)
    need("and ends in the web app", page.app, page)
    check("in the account with the address", claims(login.token(page))["sub"] == squatted)
    check("which the provider opens now", links_of(squatted) == [STAND_IN], links_of(squatted))
    stays_out(report, stranger, waiting, squatted)


def squatted_name(report, _):
    check, need = report.check, report.need
    owner = Person("oto")
    stranger = Person("stranger", username=owner.email)
    page = stranger.send_sign_up(stranger.sign_up_form())
    check("an address is refused as a user name", SIGN_UP in page.forms and account(owner.email) is None, page)
    provider = ProviderAccount("oto", owner.email)
    stranger = Person("stranger", username=provider.username)
    stranger.sign_up()
    login, page = provider.enter(owner.browser)
    need("somebody has the name that the provider uses, and the owner still gets in", page.app, page)
    says = claims(login.token(page))
    named = says["preferred_username"] == f"{STAND_IN}.{provider.id}"
    check("to an account of their own, named by the provider's id", named and says["sub"] != stranger.id, says)
    check("the stranger's account has no link to the provider", links_of(stranger.id) == [], links_of(stranger.id))


def changed_address(report, _):
    """Somebody who is signed in wants the address of somebody else."""
    check, need = report.check, report.need
    victim, browser = Person("pia"), Browser(APP)
    login, page = ProviderAccount("mallory", f"mallory-{stack.RUN}@example.com").enter(browser)
    need("a first login through the provider shows no form with an address", page.app, page)
    token = login.token(page)
    mallory = claims(token)

    def address():
        return admin("GET", f"users/{mallory['sub']}").get("email")

    page = Login(browser, kc_action="UPDATE_PROFILE").page
    [form] = page.forms
    check("the profile form has no field for it", "email" not in page.forms[form]["fields"], page.forms)
    browser.submit(page, form, {"email": victim.email})
    check("an address added to that form changes nothing", address() == mallory["email"], address())
    names = {"username": mallory["preferred_username"], "firstName": "Mallory", "lastName": "Test"}
    answer = call("POST", f"{REALM}/account", body={**names, "email": victim.email}, token=token)
    check("the account's own API refuses it", answer.status == 400 and address() == mallory["email"], answer)
    page = Login(browser, kc_action="UPDATE_EMAIL").page
    [form] = page.forms
    browser.submit(page, form, {"email": victim.email})
    mails = wait_until(lambda: mails_to(victim.email), bool)
    text = mail_text(mails[0]) if mails else "no mail"
    check("asking for a change mails the address a text without a link", mails and "action-token" not in text, text)
    check("and changes nothing either", address() == mallory["email"], address())
    victim.sign_up()
    check("the owner of the address signs up with it", account(victim.username)["emailVerified"] is True)


def unproven_address(report, _):
    """The provider does not vouch for the address."""
    check, need = report.check, report.need
    browser, address = Browser(APP), f"rok-{stack.RUN}@example.com"
    _, page = ProviderAccount("rok-there", address, proven=False).enter(browser)
    check(
        "nobody is signed in with an address that is not confirmed", not page.app and signed_in(browser) is None, page
    )

    owner, browser = Person("sara"), Browser(APP)
    owner.sign_up()
    _, page = ProviderAccount("sara-there", owner.email, proven=False).enter(browser)
    page = to_the_password(report, browser, page)
    ask_for_reset(browser, page, owner.username)
    # The owner gets a mail out of nowhere and does what it says, in a browser of their own.
    own = Browser(APP)
    page = own.open(mailed_link(owner.email, 1))
    need("a reset asked for there reaches the owner", list(page.forms) == [NEW_PASSWORD], page)
    owner.choose_password(page, own)
    check("and links nothing when the owner follows it", links_of(owner.id) == [], links_of(owner.id))
    check("nor lets the other browser in", signed_in(browser) is None)


def admin_address(report, cast):
    check, browser = report.check, Browser(APP)
    boss = account(cast.platform.username)
    before = len(mails_to(boss["email"]))
    _, page = ProviderAccount("boss", boss["email"]).enter(browser)
    page = to_the_password(report, browser, page)
    page = cast.platform.enter(page, browser, "Not-the-password-1")
    check("a wrong one is refused", LOGIN in page.forms, page)
    check("no mail offers a way around it", len(mails_to(boss["email"])) == before)
    check("the platform admin's account has no link", links_of(boss["id"]) == [], links_of(boss["id"]))
    check("and nobody is signed in", signed_in(browser) is None)
