# Hosting the MCP server

The server runs on Railway and its database on Neon. Only the MCP server
goes live: the website, the admin pages and `find_drop_off` stay off.

The hosted database is a copy. Rules are reviewed on the local admin page,
and `bin/publish-rules` puts them in place of the hosted ones. The rules are
not in this public repository, nor in the deployed image.

## First launch

1. **Neon:** create a project and a database. Copy the direct connection
   string (not the pooled one, since each deploy runs migrations). Change its
   start from `postgresql://` to `postgresql+psycopg://`, and end
   it with `?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt`,
   so the server's certificate is checked and not only used.
2. **Railway:** create a project from the GitHub repository, in a region near
   the Neon one. In the service's settings:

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

   Until then the server is up but knows no rules.
5. **Address:** generate a Railway domain, or add your own.
6. **Spending limits:** set a cap on both Railway and Neon before sharing the
   address. Check Neon's data transfer allowance: a new question reads about
   165 KB from the database, a repeated one about 2 KB.
7. **Uptime:** point a free uptime checker at `/health`. It does not touch the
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

## Update the rules

1. Approve the changes on the local admin page.
2. Run `bin/publish-rules`. It exports the rules, shows how many would replace
   how many, asks before replacing them, and keeps a copy in `private/approved/`.
   No deploy is needed. Requests are answered from the old rules until the
   new ones are all in place.
3. Commit the copy in `private/`, so there is a version to go back to.

A database with a replaced or retired rule is refused, since that is where the
rules are reviewed.

## When something goes wrong

- **A deploy fails:** a failed migration stops it, and the old version keeps
  serving. The reason is in the deploy log.
- **A wrong rule is live:** retire it on the admin page and publish. To go back
  a step, check out the older copy in `private/` and run
  `bin/publish-rules --file private/approved/knowledge-base.json`.
- **Too many requests:** each address may ask 30 questions a minute and
  everyone together 600. To stop all traffic, remove the domain in Railway.
- **The database is lost:** create a new one, change `DATABASE_URL`,
  redeploy and publish. Only the log of unanswered questions is lost.
