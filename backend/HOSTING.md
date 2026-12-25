# Hosting the MCP server

The server runs on Railway and its database on Neon. Only the MCP server
goes live: the website, the admin pages and `find_drop_off` stay off.

The hosted database is a copy. Rules are reviewed on the local admin page,
exported to `approved/knowledge-base.json`, and committed. Each deploy puts
the committed file in place of the rules stored there.

## First launch

1. **Neon:** create a project and a database. Copy the direct connection
   string (not the pooled one, since each deploy runs migrations). Change its
   start from `postgresql://` to `postgresql+psycopg://`, and keep
   `?sslmode=require`.
2. **Railway:** create a project from the GitHub repository, in a region near
   the Neon one. In the service's settings:

   | Setting | Value |
   | --- | --- |
   | Branch | `main` |
   | Root directory | `/backend` |
   | Watch paths | `/backend/**` |
   | Pre-deploy command | `./release.sh` |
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
   | `HOSTED_COPY` | `true` |

   Leave out `ADMIN_ENABLED`, `WEB_API_ENABLED` and every API key. The server
   calls no model.
4. **Address:** generate a Railway domain, or add your own.
5. **Spending limits:** set a cap on both Railway and Neon before sharing the
   address. Check Neon's data transfer allowance: a new question reads about
   165 KB from the database, a repeated one about 2 KB.
6. **Uptime:** point a free uptime checker at `/health`. It does not touch the
   database, so also run the check below after each deploy.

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

`/admin/ingestion/batches`, `/lookup` and `/docs` must each answer 404. The
front page says what the server keeps and how to report a problem.

## Update the rules

1. Approve the changes on the local admin page.
2. Export and commit the file:

   ```bash
   docker compose exec app-backend python -m src.cli export-approved --out approved/knowledge-base.json
   ```

3. Merge to `main`. Requests are answered from the old rules until the new
   ones are all in place.

`HOSTED_COPY` is what lets a deploy replace the stored rules, so never set it
locally. Even with it, a database with a replaced or retired rule is refused.

## When something goes wrong

- **A deploy fails:** a failing `release.sh` stops it, and the old version
  keeps serving. The reason is in the deploy log.
- **A wrong rule is live:** retire it on the admin page, export, and merge. To
  go back a step, revert the commit and merge; the deploy loads the older
  file.
- **Too many requests:** each address may ask 30 questions a minute and
  everyone together 600. To stop all traffic, remove the domain in Railway.
- **The database is lost:** create a new one, change `DATABASE_URL` and
  redeploy. Only the log of unanswered questions is lost.
