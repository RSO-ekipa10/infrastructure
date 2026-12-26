"""People who sign in through Keycloak's own pages, as the web app sends them there, and the view of its admin."""

import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import stack
from report import wait_until
from web import Browser, call

KEYCLOAK = "http://localhost:8081"
REALM = f"{KEYCLOAK}/realms/chance"
APP = "http://localhost:5173"
CALLBACK = f"{APP}/auth/callback"
MAILPIT = "http://localhost:8025/api/v1"

LOGIN = "kc-form-login"
SIGN_UP = "kc-register-form"
NEW_PASSWORD = "kc-passwd-update-form"  # hooks:allow the id of a form
FORGOTTEN = "kc-reset-password-form"


def claims(token):
    """What a token says. Not verified here; the services do that."""
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class Login:
    """One authorization request of the web app: the code flow with PKCE, for one organization when it is named."""

    def __init__(self, browser, organization=None, **more):
        self.verifier, self.state = secrets.token_urlsafe(48), secrets.token_urlsafe(12)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        scope = "openid profile email chance-organization" + (f":{organization}" if organization else "")
        asked = {
            "client_id": "web",
            "redirect_uri": CALLBACK,
            "response_type": "code",
            "scope": scope,
            "state": self.state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **more,
        }
        self.page = browser.open(f"{REALM}/protocol/openid-connect/auth?{urlencode(asked)}")

    def token(self, page):
        """The access token for the code that the browser came back to the app with."""
        came_back = parse_qs(urlsplit(page.app or "").query)
        if "code" not in came_back or came_back.get("state") != [self.state]:
            raise RuntimeError(f"no code for this login: {page}")
        answer = call(
            "POST",
            f"{REALM}/protocol/openid-connect/token",
            form={
                "grant_type": "authorization_code",
                "client_id": "web",
                "code": came_back["code"][0],
                "redirect_uri": CALLBACK,
                "code_verifier": self.verifier,
            },
        )
        if answer.status != 200:
            raise RuntimeError(f"the code was refused: {answer}")
        return answer.data["access_token"]


class Person:
    """Somebody with an account, or about to get one, and a browser of their own."""

    def __init__(self, name, username=None, email=None, password=None):
        self.name = name
        self.username = username or f"{name}-{stack.RUN}"
        self.email = email or f"{name}-{stack.RUN}@example.com"
        self.password = password
        self.id = None
        self.browser = Browser(APP)
        self._tokens = {}

    def sign_up_form(self):
        return Login(self.browser, prompt="create")

    def send_sign_up(self, login, more=None):
        """Sends the form, with more fields than it has when they are given; the answer waits for the mailed link."""
        filled = {
            "username": self.username,
            "email": self.email,
            "firstName": self.name.capitalize(),
            "lastName": "Test",
            **(more or {}),
        }
        return self.browser.submit(login.page, SIGN_UP, filled)

    def choose_password(self, page, browser=None, others_out=False):
        self.password = f"Aa1-{secrets.token_urlsafe(15)}"
        filled = {"password-new": self.password, "password-confirm": self.password}
        if others_out:
            # "Sign out from other devices", which the page leaves unticked.
            filled["logout-sessions"] = "on"
        return (browser or self.browser).submit(page, NEW_PASSWORD, filled)

    def sign_up(self):
        """All of it: the form, the link from the mail and the password."""
        login = self.sign_up_form()
        self.send_sign_up(login)
        self.remember(login.token(self.choose_password(self.browser.open(mailed_link(self.email)))))

    def enter(self, page, browser=None, password=None):
        """Fills in the login page, by default in the browser and with the password that belong to this person."""
        filled = {"username": self.username, "password": password or self.password}
        return (browser or self.browser).submit(page, LOGIN, filled)

    def remember(self, token, organization=None):
        self._tokens[organization] = token
        self.id = claims(token)["sub"]
        return token

    def token(self, organization=None, fresh=False):
        """An access token, for an organization when it is named. A browser that is signed in gets it without a page."""
        known = self._tokens.get(organization)
        if known and not fresh and claims(known)["exp"] - time.time() > 60:
            return known
        login = Login(self.browser, organization)
        page = login.page if login.page.app else self.enter(login.page)
        return self.remember(login.token(page), organization)


def ask_for_reset(browser, page, name):
    """Asks for the mail on a page with "Forgot Password?". Keycloak sends an account one in half a minute at most."""
    page = browser.open(page.link("/login-actions/reset-credentials"))
    return browser.submit(page, FORGOTTEN, {"username": name})


def mails_to(address):
    """The mails to an address, newest first."""
    return call("GET", f"{MAILPIT}/search?{urlencode({'query': f'to:"{address}"'})}").get("messages") or []


def mail_text(mail):
    return call("GET", f"{MAILPIT}/message/{mail['ID']}").get("Text")


def mailed_link(address, mails_before=0):
    """The link in the newest mail to an address, once there are more mails than before."""
    mails = wait_until(lambda: mails_to(address), lambda found: len(found) > mails_before)
    new = mail_text(mails[0]) if len(mails) > mails_before else ""
    link = re.search(r"http\S+/login-actions/action-token\?\S+", new)
    if not link:
        raise RuntimeError(f"no new mail with a link to {address}")
    return link[0]


def admin(method, path, body=None, realm="chance"):
    """The Admin REST API of a realm, with the login of the server's own administrator."""
    login = {
        "grant_type": "password",
        "client_id": "admin-cli",
        "username": stack.setting("keycloak", "KC_BOOTSTRAP_ADMIN_USERNAME"),
        "password": stack.setting("keycloak", "KC_BOOTSTRAP_ADMIN_PASSWORD"),
    }
    token = call("POST", f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", form=login).data["access_token"]
    return call(method, f"{KEYCLOAK}/admin/realms/{realm}/{path}".rstrip("/"), body=body, token=token)


def account(username):
    """An account as the admin sees it, with the types of its credentials; None when there is none."""
    found = admin("GET", f"users?username={quote(username)}&exact=true").data
    if not found:
        return None
    credentials = admin("GET", f"users/{found[0]['id']}/credentials").data
    return {**found[0], "credentials": [one["type"] for one in credentials]}
