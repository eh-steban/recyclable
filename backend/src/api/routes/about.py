"""The public page at the server's root: what it is and what it keeps."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from src.api.mcp.server import MCP_PATH
from src.infra.db.repos.unserved_request_repo import UNSERVED_RETENTION

router = APIRouter()

_REPO = "https://github.com/eh-steban/recyclable"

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
<code>{MCP_PATH}</code> to an app that supports MCP. No account is needed.</p>
<h2>Privacy</h2>
<ul>
<li>When a question can't be fully answered, the item as typed, the city or
ZIP code and the time are kept, so the gap can be fixed. Entries older than
{UNSERVED_RETENTION.days} days are deleted as new ones arrive.</li>
<li>Street addresses are not kept. Please leave names and other personal
details out of the item.</li>
<li>Your network address is held in memory for about a minute to limit
heavy use, and is never saved by this app. The hosting company may keep its
own connection logs.</li>
</ul>
<h2>Contact</h2>
<p><a href="{_REPO}/issues">Report a problem on GitHub</a>.</p>
</body>
</html>
"""

_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}


@router.get("/", include_in_schema=False)
def about() -> HTMLResponse:
    return HTMLResponse(_PAGE, headers=_HEADERS)
