"""HTTP requests to this machine, and as much of a browser as Keycloak's pages need."""

import json
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit

LOCAL = ("localhost", "127.0.0.1")
HTTP_TIMEOUT = 30


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


_opener = urllib.request.build_opener(_NoRedirect())


def _send(method, url, data, headers):
    # Whatever a page or a redirect says: this run talks to nobody but this machine.
    if urlsplit(url).hostname not in LOCAL:
        raise RuntimeError(f"{url} is not on this machine")
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        answer = _opener.open(request, timeout=HTTP_TIMEOUT)
    except urllib.error.HTTPError as error:
        answer = error
    with answer:
        return answer.status, answer.headers, answer.read().decode("utf-8", "replace")


class Answer:
    def __init__(self, asked, status, headers, text):
        self.asked, self.status, self.headers, self.text = asked, status, headers, text
        try:
            self.data = json.loads(text)
        except ValueError:
            self.data = None

    def get(self, name, default=None):
        return self.data.get(name, default) if isinstance(self.data, dict) else default

    def says(self, status, /, **fields):
        """It has this status, and these fields with these values."""
        return self.status == status and all(self.get(name) == value for name, value in fields.items())

    def __str__(self):
        return f"{self.asked}: {self.status} {self.text[:800]}"


def call(method, url, body=None, form=None, token=None, headers=None):
    """A request of a program: JSON or a form out, whatever comes back in, redirects not followed."""
    sent = {"accept": "application/json", **(headers or {})}
    data = None
    if token:
        sent["authorization"] = f"Bearer {token}"
    if body is not None:
        data, sent["content-type"] = json.dumps(body).encode(), "application/json"
    elif form is not None:
        data, sent["content-type"] = urlencode(form).encode(), "application/x-www-form-urlencoded"
    return Answer(f"{method} {url}", *_send(method, url, data, sent))


class Page(HTMLParser):
    """What somebody sees of a page: text, links and forms. `app` is the web app's address, when it led there."""

    def __init__(self, url, status=200, body="", app=None):
        super().__init__()
        self.url, self.status, self.app = url, status, app
        self.forms, self.links, self._words, self._open = {}, [], [], None
        self.feed(body)
        self.text = " ".join(self._words)

    def handle_starttag(self, tag, attrs):
        has = dict(attrs)
        if tag == "form":
            self._open = {"action": has.get("action"), "fields": {}}
            self.forms[has.get("id") or f"form {len(self.forms) + 1}"] = self._open
        elif tag == "a" and has.get("href"):
            self.links.append(urljoin(self.url, has["href"]))
        elif tag == "input" and self._open is not None and has.get("name"):
            box = has.get("type") == "checkbox"
            if has.get("type") != "submit" and (not box or "checked" in has):
                self._open["fields"][has["name"]] = has.get("value") or ("on" if box else "")

    def handle_endtag(self, tag):
        if tag == "form":
            self._open = None

    def handle_data(self, data):
        if self.lasttag not in ("script", "style") and data.strip():
            self._words.append(data.strip())

    def link(self, part):
        """The first link whose address has this in it, or None."""
        return next((link for link in self.links if part in link), None)

    def __str__(self):
        return self.app or f"{self.status} {self.url.split('?')[0]}, forms {list(self.forms)}: {self.text[:500]}"


class Browser:
    """One person's browser: cookies by name and path, redirects followed on this machine and up to the web app."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def _cookies_for(self, url):
        path = urlsplit(url).path
        return "; ".join(f"{name}={value}" for (name, below), value in self.cookies.items() if path.startswith(below))

    def _keep(self, headers):
        # http.cookiejar would drop Keycloak's cookies: they are Secure, which browsers accept on http://localhost.
        for line in headers.get_all("Set-Cookie") or []:
            pair, *options = (part.strip() for part in line.split(";"))
            name, _, value = pair.partition("=")
            path = next((option[5:] for option in options if option.lower().startswith("path=")), "/")
            if value and "max-age=0" not in line.lower():
                self.cookies[name, path] = value
            else:
                self.cookies.pop((name, path), None)

    def open(self, url, form=None):
        for _ in range(12):
            headers = {"accept": "text/html", "cookie": self._cookies_for(url)}
            data = None
            if form is not None:
                data, headers["content-type"] = urlencode(form).encode(), "application/x-www-form-urlencoded"
            status, answered, body = _send("GET" if form is None else "POST", url, data, headers)
            self._keep(answered)
            if status not in (301, 302, 303, 307, 308):
                return Page(url, status, body)
            url, form = urljoin(url, answered["Location"]), None
            if url.startswith(self.app):
                return Page(url, status, app=url)
            if urlsplit(url).hostname not in LOCAL:
                return Page(url, status)
        raise RuntimeError(f"too many redirects, the last one to {url}")

    def submit(self, page, form, filled):
        """Sends a form of the page: what is filled in, and what the page has put into its other fields."""
        if form not in page.forms:
            raise RuntimeError(f"no form {form} on this page: {page}")
        found = page.forms[form]
        return self.open(urljoin(page.url, found["action"]), {**found["fields"], **filled})
