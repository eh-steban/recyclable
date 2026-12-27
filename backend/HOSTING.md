# Hosting the MCP server

The server runs on Railway and its database on Neon. The MCP server goes live
with both its tools: `check_item`, open to anyone, and `find_drop_off`, which
asks for a Google sign-in. The website and the admin pages stay off.

The hosted database is a copy. Rules and drop-off places are reviewed on the
local admin pages, and `bin/publish-rules` puts both in place of the hosted
ones. Neither is in this public repository, nor in the deployed image.

## Cost

Both services have a free plan that asks for no card, and the server fits
them: it holds about 160 MB of memory, and the database is about 12 MB.

- **Railway Free:** $5 of usage a month. The server sleeps after 5 to 10 idle
  minutes, so the first request after that is slow and may fail once. When the
  $5 is spent, it stops until the next month. Railway picks the region.
- **Railway Hobby:** $5 a month, with $5 of usage included. The server stays
  awake, which suits a demo. Usage past that is billed, up to your cap.
- **Neon Free:** 1 GB of storage, 5 GB of transfer and 100 compute hours a
  month. The database sleeps after 5 idle minutes and stops at a limit.

## First launch

1. **Neon:** create a project and a database. Copy the direct connection
   string (not the pooled one, since each deploy runs migrations). Change its
   start from `postgresql://` to `postgresql+psycopg://`, and end
   it with `?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt`,
   so the server's certificate is checked and not only used.
2. **Railway:** create a project from the GitHub repository, in a region near
   the Neon one if the plan lets you choose. In the service's settings:

   | Setting | Value |
   | --- | --- |
   | Branch | `main` |
   | Root directory | `/backend` |
   | Watch paths | `/backend/**` |
   | Pre-deploy command | `alembic upgrade head` |
   | Health check path | `/health` |
   | Replicas | 1, since the rate limit counts in memory |

   Railway finds the `Dockerfile` by itself and builds its last stage,
   `runner`. Set these on the dashboard: Railway no longer accepts a
   `railway.json` for a new service.
3. **Variables:**

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | the Neon address from step 1 |
   | `CLIENT_IP_HEADER` | `X-Real-IP` |
   | `CONTACT_URL` | the address of your contact form |

   Leave out `ADMIN_ENABLED`, `WEB_API_ENABLED`, `HOSTED_COPY` and every API
   key. The server calls no model.
4. **Rules:** once the first deploy is up, put the Neon address in
   `.env.hosted` at the repository root, then run `bin/publish-rules`:

   ```text
   HOSTED_DATABASE_URL='postgresql+psycopg://...?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'
   ```

   Until then the server is up but knows no rules and no drop-off places.
5. **Address:** generate a Railway domain, or add your own. Choose the one you
   mean to keep, since sign-in is tied to it.
6. **Sign-in:** in the Google Cloud console, create an OAuth client of type
   "Web application", separate from the local one. Its redirect URI is the
   address from step 5 followed by `/sign-in/return`. Publish the consent
   screen ("In production"), or only the test users you list can sign in. The
   app asks Google for `openid` alone. Then add these to Railway, all four or
   none, or the server will not start:

   | Variable | Value |
   | --- | --- |
   | `PUBLIC_URL` | the address from step 5, with `https://` |
   | `GOOGLE_CLIENT_ID` | from the Google client |
   | `GOOGLE_CLIENT_SECRET` | from the Google client |
   | `SIGN_IN_KEY` | a new key, not the local one |

   This prints a new key:

   ```bash
   docker compose exec -T app-backend python -c \
     'from cryptography.fernet import Fernet as F; print(F.generate_key().decode())'
   ```

7. **Spending limits:** on a paid plan, set a cap before sharing the address.
   Check Neon's data transfer allowance: a new question reads about 165 KB
   from the database, a repeated one about 2 KB, and each `find_drop_off`
   question about 18 KB.
8. **Uptime:** on Hobby, point a free uptime checker at `/health`. On Free it
   would keep the server awake and spend the $5. It does not touch the
   database, so also run the check below after each deploy and each publish.

## Check a deploy

Replace the address, then expect an accepted answer with a quote:

```bash
curl -s https://YOUR-ADDRESS/mcp \
  -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":
      {"name":"check_item","arguments":
        {"item":"aluminum can","location":"Denver"}}}'
```

`/admin/batches`, `/lookup` and `/docs` must each answer 404. The
front page says what the server keeps and how to get in touch.

For `find_drop_off`, connect an app that supports MCP and ask where to take a
couch. It should ask you to sign in, then name places near your ZIP code.

## Read the logs

In the Railway project, open **Observability** and search every log, or open
the service's latest deployment for that deploy's alone. From a terminal in
this folder, `railway logs` prints the latest deployment's.

Railway keeps them 7 days on the trial and on Hobby, and 3 days on Free. They
hold how each question ended, how long it took and how long the item's text
was, never the item, a ZIP code or an address.

Ingestion does not run on the server. Its logs and traces are on the owner's
machine, in Grafana, when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

## Update the rules or the drop-off places

1. Approve the changes on the local admin pages.
2. If the change came with new code, wait for its deploy, since that may
   change the database.
3. Run `bin/publish-rules`. It exports both, says how many rules would replace
   how many and how many places there are, asks before replacing them, and
   keeps a copy in `private/approved/`.
   No deploy is needed. Requests are answered from the old rules until the
   new ones are all in place.
4. Commit the copies in `private/`, so there are versions to go back to.

A database with a replaced or retired rule is refused, since that is where the
rules are reviewed.

## When something goes wrong

- **A deploy fails:** a failed migration stops it, and the old version keeps
  serving. The reason is in the deploy log.
- **A wrong rule is live:** retire it on the admin page and publish. To go back
  a step, check out the older copy in `private/` and run
  `bin/publish-rules --file private/approved/knowledge-base.json`, which
  leaves the drop-off places as they are. For those, restore the older
  `private/places/` and publish.
- **A wrong drop-off place is live:** mark it wrong on the admin page and
  publish.
- **Everyone must sign in again:** change `SIGN_IN_KEY` in Railway. Each app's
  registration ends too, so some may need the server removed and added again.
- **Too many requests:** each address may ask 30 questions a minute and
  everyone together 600. To stop all traffic, remove the domain in Railway.
- **The database is lost:** create a new one, change `DATABASE_URL`,
  redeploy and publish. Only the log of unanswered questions is lost.
