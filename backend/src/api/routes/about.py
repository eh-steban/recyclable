"""The public pages: what the server is, its terms, and what it keeps."""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from src.api.mcp.server import MCP_PATH
from src.api.notice import PRIVACY_PATH, TERMS_PATH, contact_url
from src.api.sign_in.provider import TOKEN_SECONDS
from src.config import settings
from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION

router = APIRouter()

_ABOUT = f"""<h1>Recyclable</h1>
<p>Tells you what to do with an item you are throwing away in Denver,
Colorado, and quotes the official source for each answer. It is an
independent project, not a City of Denver service.</p>
<h2>Connect it to Claude</h2>
<ol>
<li>On claude.ai or in the Claude desktop app, open the Connectors page.</li>
<li>Choose Add, then Add custom connector.</li>
<li>Enter this site's address followed by <code>{MCP_PATH}</code>.</li>
<li>If a sign-in method is shown, choose Sign in when needed. It may be under
Other options.</li>
<li>Choose Add, then ask something like "What do I do with a pizza box in
Denver?"</li>
</ol>
<p>Any other app that supports remote MCP servers can use the same address.
Asking about an item needs no account. Finding a drop-off place near you asks
you to sign in with Google.</p>
<h2>Before you use it</h2>
<p>Answers can be wrong or out of date, so check the official page each rule
links to. Using Recyclable means accepting its <a href="{TERMS_PATH}">terms of
service</a>. The <a href="{PRIVACY_PATH}">privacy page</a> says what is
kept.</p>
"""

_TERMS = f"""<h1>Terms of service</h1>
<p>Last changed December 26, 2026.</p>
<p>By using Recyclable, directly or through another app, you accept these
terms. If you do not accept them, do not use it.</p>
<h2>What it is</h2>
<p>Recyclable gives general information about getting rid of household items,
with quotes from official sources. It is an independent project, not a service
of the City of Denver or any other government. It is not legal, safety or
environmental advice.</p>
<h2>Check before you act</h2>
<ul>
<li>Answers can be wrong, incomplete or out of date. Rules change, and the app
you ask through may misread an answer or add its own.</li>
<li>Each rule links to the official page it quotes. Read it before you act. If
they differ, follow the official page.</li>
<li>When there is no rule for an item, any advice you get on it is not from
Recyclable.</li>
<li>Take extra care with anything hazardous, such as batteries, paint,
chemicals, medicine or needles. Ask your city how to get rid of it, and do not
rely on Recyclable alone.</li>
</ul>
<h2>No guarantee</h2>
<p>Recyclable is free and offered as is, with no guarantee that it is right,
complete, or available. What you do with an item is your decision. As far as
the law allows, the person who runs Recyclable is not responsible for any loss,
harm, fine or cost that comes from using it or relying on an answer.</p>
<h2>Fair use</h2>
<p>Do not try to break, overload or get around the limits of the service. It
may change, limit access or stop at any time.</p>
<h2>Changes and privacy</h2>
<p>These terms may change, and the date above says when they last did. The
<a href="{PRIVACY_PATH}">privacy page</a> says what is kept.</p>
"""

_PRIVACY = f"""<h1>Privacy</h1>
<ul>
<li>When a question can't be fully answered, the item as typed, the city,
state and ZIP code and the time are kept, so the gap can be fixed. Entries
older than {UNSERVED_RETENTION.days} days are deleted as new ones arrive.</li>
<li>Street addresses are not kept. Please leave names and other personal
details out of the item.</li>
<li>Your network address is held in memory for about a minute to limit
heavy use, and is never saved by this app. The hosting company may keep its
own connection logs.</li>
"""

_SIGN_IN = f"""<li>Finding a drop-off place near you asks you to sign in with
Google. This app does not ask Google for your name or email, and discards the
account number Google sends.</li>
<li>To sign in you give a ZIP code or share your location. It is rounded to
about a kilometer. While you sign in it is in an encrypted cookie and in this
app's memory; after that your own app keeps it, encrypted, in a pass that lasts
{TOKEN_SECONDS // 3600} hours. If your app never collects that pass, the
location stays in memory until someone else signs in or this app restarts.
This app never saves it.</li>
"""

_END_OF_PRIVACY = f"""</ul>
<p>See also the <a href="{TERMS_PATH}">terms of service</a>.</p>
"""

_CONTACT = """<h2>Contact</h2>
<p><a href="{url}">Report a wrong answer or ask about your data</a>.</p>
"""

_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}


def _page(title: str, body: str) -> HTMLResponse:
    url = contact_url()
    contact = _CONTACT.format(url=escape(url)) if url else ""
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
</head>
<body>
{body}{contact}</body>
</html>
""",
        headers=_HEADERS,
    )


@router.get("/", include_in_schema=False)
def about() -> HTMLResponse:
    return _page("Recyclable", _ABOUT)


@router.get(TERMS_PATH, include_in_schema=False)
def terms() -> HTMLResponse:
    return _page("Recyclable terms of service", _TERMS)


@router.get(PRIVACY_PATH, include_in_schema=False)
def privacy() -> HTMLResponse:
    # Set only when sign-in is on: the app starts with all of its settings or
    # none.
    sign_in = _SIGN_IN if settings.public_url else ""
    return _page("Recyclable privacy", _PRIVACY + sign_in + _END_OF_PRIVACY)
