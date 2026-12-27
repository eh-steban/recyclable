"""The one page a person sees on the way to Google: what is asked for, and
a ZIP code or the browser's location."""

import base64
import hashlib
import html
from typing import Final
from urllib.parse import urlsplit

from fastapi.responses import HTMLResponse

from src.api.notice import PRIVACY_PATH, TERMS_PATH
from src.api.sign_in.provider import SIGN_IN_PATH, AppRequest

_SCRIPT: Final = """
const button = document.getElementById("locate");
const status = document.getElementById("status");
button.hidden = !("geolocation" in navigator);
button.addEventListener("click", () => {
  status.textContent = "Finding your location...";
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => {
      const form = document.getElementById("sign-in");
      form.latitude.value = coords.latitude.toFixed(2);
      form.longitude.value = coords.longitude.toFixed(2);
      form.zip.required = false;
      form.zip.value = "";
      form.submit();
    },
    () => {
      status.textContent = "No location found. Enter a ZIP code instead.";
    },
  );
});
"""
_STYLE: Final = """
:root { color-scheme: light dark; }
body { font: 1rem/1.5 system-ui, sans-serif; max-width: 28rem;
  margin: 3rem auto; padding: 0 1rem; }
h1 { font-size: 1.4rem; }
label { display: block; font-weight: 600; margin-top: 1.5rem; }
input, button { font: inherit; padding: .6rem .8rem; margin-top: .5rem;
  width: 100%; box-sizing: border-box; }
[role=alert] { color: light-dark(#a40000, #ff9a9a); }
"""


def _hash(text: str) -> str:
    digest = hashlib.sha256(text.encode()).digest()
    return f"'sha256-{base64.b64encode(digest).decode()}'"


_HEADERS: Final = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    # The page names the app asking, so it must not be framed by one.
    "Content-Security-Policy": (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none';"
        + f" script-src {_hash(_SCRIPT)}; style-src {_hash(_STYLE)}"
    ),
}


def sign_in_page(
    request: AppRequest, sealed: str, problem: str | None = None
) -> HTMLResponse:
    # Anyone may register an app under any name, so the host leads, and no
    # direction mark in the name can reorder it.
    name = "".join(c for c in request.client_name or "" if c.isprintable())
    app = f" as <bdi>{html.escape(name)}</bdi>" if name else ""
    to = urlsplit(request.redirect_uri)
    # Never the user part: "claude.ai@evil.test" is evil.test.
    host = html.escape(to.netloc.rpartition("@")[2])
    alert = f'<p role="alert">{html.escape(problem)}</p>' if problem else ""
    return _page(
        f"""<h1>Find a drop-off place near you</h1>
<p>An app at <strong>{host}</strong>, signing in{app}, wants to look up places
near you that take what your carts do not.</p>
<p>It will get your approximate location, to about a kilometer, for 12 hours.
Google confirms you signed in; we do not ask it for your name or email, and we
store nothing about you.</p>
<p>Continuing means accepting the <a href="{TERMS_PATH}">terms of service</a>.
The <a href="{PRIVACY_PATH}">privacy page</a> says what is kept.</p>
{alert}
<form id="sign-in" method="post" action="{SIGN_IN_PATH}">
<input type="hidden" name="request" value="{html.escape(sealed)}">
<input type="hidden" name="latitude"><input type="hidden" name="longitude">
<label for="zip">ZIP code</label>
<input id="zip" name="zip" inputmode="numeric" autocomplete="postal-code"
 pattern="[0-9]{{5}}" maxlength="5" required>
<button type="submit">Continue with Google</button>
<button type="button" id="locate" hidden>Use my location instead</button>
<p id="status" role="status"></p>
</form>
<script>{_SCRIPT}</script>""",
        400 if problem else 200,
    )


def refusal_page(reason: str) -> HTMLResponse:
    return _page(
        f"<h1>Sign-in did not finish</h1><p>{html.escape(reason)}</p>"
        + "<p>Go back to your app and try again.</p>",
        400,
    )


def _page(body: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        + '<meta name="viewport" content="width=device-width">'
        + f"<title>Recyclable sign-in</title><style>{_STYLE}</style></head>"
        + f"<body><main>{body}</main></body></html>",
        status_code=status,
        headers=_HEADERS,
    )
