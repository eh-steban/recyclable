"""The public page at the server's root: what it is and what it keeps."""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from src.api.mcp.server import MCP_PATH
from src.api.notice import PRIVACY_ANCHOR, contact_url
from src.api.sign_in.provider import TOKEN_SECONDS
from src.config import settings
from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION

router = APIRouter()

_PAGE = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Recyclable</title>
</head>
<body>
<h1>Recyclable</h1>
<p>Tells you what to do with an item you are throwing away in Denver,
Colorado, and quotes the official source for each answer. It is an
independent project, not a City of Denver service.</p>
<h2>Connect</h2>
<p>This is an MCP server. Add this site's address followed by
<code>{MCP_PATH}</code> to an app that supports MCP. Asking about an item
needs no account.</p>
<h2>Check before you act</h2>
<p>Answers can be wrong, incomplete or out of date. Rules change, and the app
you ask through may misread an answer or add its own. Each rule links to the
official page it quotes: read it before you act, and if they differ, follow the
official page. When there is no rule for an item, any advice you get on it is
not from Recyclable.</p>
<p>Take extra care with anything hazardous, such as batteries, paint,
chemicals, medicine or needles. Ask your city how to get rid of it, and do not
rely on this app alone.</p>
<p>This is general information, offered as is and with no guarantee. It is not
legal, safety or environmental advice.</p>
<h2 id="{PRIVACY_ANCHOR}">Privacy</h2>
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

_END_OF_PRIVACY = "</ul>\n"

_CONTACT = """<h2>Contact</h2>
<p><a href="{url}">Report a wrong answer or ask about your data</a>.</p>
"""

_END = """</body>
</html>
"""

_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}


@router.get("/", include_in_schema=False)
def about() -> HTMLResponse:
    url = contact_url()
    contact = _CONTACT.format(url=escape(url)) if url else ""
    # Set only when sign-in is on: the app starts with all of its settings or
    # none.
    sign_in = _SIGN_IN if settings.public_url else ""
    return HTMLResponse(
        f"{_PAGE}{sign_in}{_END_OF_PRIVACY}{contact}{_END}", headers=_HEADERS
    )
