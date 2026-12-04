# Cooperative Nursery Dashboard

A directory of the USDA cooperative small-grain nurseries: who coordinates each one, how to reach them, when things
happen during the season, and where the nursery's trials live in the [Triticeae Toolbox (T3)](https://triticeaetoolbox.org).

Anyone can browse it. People who run a nursery can sign in and keep their own entry current, and T3 admins can fix
anything directly on the page. Every edit is recorded and can be undone.

There are two ways to look at it:

- **The app** (Docker or Python), with sign-in, editing, the change log and account management.
- **The public site** on GitHub Pages, https://galibaanjum.github.io/cooperative-dashboards/: a read-only copy rebuilt
  automatically whenever the directory data changes.

## Running it

### With Docker

Docker packages the app with the exact Python version and libraries it needs, so it runs the same way on a laptop
and on a server, and whoever takes it over doesn't have to set up Python. Three pieces:

- the **image**, built from `Dockerfile`: the app and its libraries, with no data and no secrets in it;
- the **container**: the image running. Docker Desktop lists it under Containers > cooperative-dashboards;
- the **`nursery-data` volume**: the database, kept apart from the container, so rebuilding or updating the app never
  touches accounts or edits.

The port is bound to `127.0.0.1`, so only browsers on the same computer can open it: you, on your own machine, or
the HTTPS proxy on a server. The container runs as an unprivileged user on a read-only filesystem and can write only
to its volumes.

```bash
docker compose up -d --build
```

Open http://localhost:8000. The first start creates a database in the `nursery-data` volume and loads
`data/directory.json` into it. Later starts keep the volume, so edits survive restarts.

Day to day, from this folder:

```
docker compose ps                       is it running, and is it healthy
docker compose logs -f app              follow the server output (Ctrl+C stops following, not the server)
docker compose up -d --build            start in the background, rebuilding after code changes
docker compose up -d --force-recreate   restart after editing .env
docker compose down                     stop; the database volume is kept
docker compose exec app python -m nursery users list
```

`docker compose down -v` also deletes the database volume, and with it every account and unexported edit. Docker
Desktop shows the same things under Containers > cooperative-dashboards.

### Without Docker

Python 3.13:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m nursery init
.venv/bin/python -m nursery serve --reload
```

`init` creates `data/app.sqlite` and loads the directory into it. It's safe to run again; it only applies new
migrations and never reloads data into a database that already has some.

### Signing in

There are no passwords. You enter your email address on the sign-in page and get a link that works once, for 15
minutes.

Until SMTP is configured (see [Configuration](#configuration)), emails aren't sent. They're printed in the server's
output instead, so for a local copy you open the link from the terminal, or from `docker compose logs app` when running
in Docker. The super admin account (`SUPERADMIN_EMAILS`, ga324@cornell.edu by default) is created the first time that
address asks for a link.

You can also print a link directly:

```bash
python -m nursery users login-link ga324@cornell.edu
```

## How the data is organized

Everything lives in one database, but it holds two different kinds of data and the code treats them separately.

**The directory** is the content people come to see: nurseries, people, their roles, emails and phone numbers, T3
folder links, calendars, cooperators, the registry's research review, and a record of where each value came from.

**Accounts and workflow** are what make editing work: users, nursery team memberships, sign-in tokens, sessions, team
access requests, and the change log.

The directory is also kept as a plain JSON file, `data/directory.json`, committed to this repository. It's the
starting data for every new installation and the source of the public site. Accounts and workflow data are never
written to it, so the file is safe to publish and a commit diff shows exactly which directory values changed.

When edits made in the dashboard should become the published version:

```bash
python -m nursery export                         # or: docker compose exec app python -m nursery export
git add data/directory.json && git commit
git push                                         # the public site rebuilds from the new file
```

In Docker, `./data` is mounted into the container, so `export` writes straight into your checkout.

The database is SQLite. Queries are plain SQL with `?` placeholders; moving to Postgres on a T3 server means changing
`db.connect()` and the one `json_group_array` query in `directory.py`.

## Roles and permissions

Every account is one of:

| Account | Who | Can do |
|---|---|---|
| Super admin | Addresses in `SUPERADMIN_EMAILS` | Everything an admin can, plus create and change admin accounts |
| Admin | T3 team | Edit anything (applies immediately), decide held changes and access requests, undo, manage accounts |
| Nursery team | Approved through a team access request, or added by an admin | Edit their own nurseries, as below |
| Viewer | Program leaders and others who need the research review | See the full directory and the research review; edit nothing |
| Public | Anyone, no sign-in | Browse the directory, suggest corrections, request team access |

Nursery team accounts have a role on each of their nurseries:

| Team role | Description, website, planting, region, calendar, cooperators | People and contacts | Nursery name, codes, T3 links | Confirm still correct |
|---|---|---|---|---|
| Coordinator, co-coordinator | Apply now; an admin looks them over and can undo | Wait for an admin | Wait for an admin | Yes |
| Cooperator, breeder, data contact | Wait for a coordinator or an admin | Wait for an admin | No | No |

Coordinators also approve access requests from their own cooperators, breeders and data contacts. Automatic T3 checks
update trial counts, seasons and locations directly, but a renamed, moved or missing folder waits for an admin.

The rules are in `nursery/policy.py`, and the tests in `tests/test_policy.py` spell out each case.

## Team access requests

Anyone can ask to join a nursery's team from **Request team access** (on the sign-in page, in the header, and in each
nursery's panel). They give their name, email, institution, the nursery, and their role, and can attach up to three
verification files (a photo or scan of an institutional ID or USDA card; PDF, JPEG or PNG, 5 MB each).

1. We email a confirmation link to the address they gave. Nothing happens until it's opened.
2. When they confirm, the request is compared with the directory:
   - If the address is on record for one of the nursery's current coordinators, the request is approved for any role.
   - If it belongs to one of the nursery's cooperators, it's approved for cooperator, breeder or data contact.
   - Only contacts and roles from the source registry, a cited source or an approved change count. People and
     addresses found by research but not yet reviewed don't.
3. Anything else waits. Super admins and admins are emailed, plus the nursery's coordinators when the request is for a
   cooperator, breeder or data contact. Requests show at the top of the **Changes** page with Approve and Deny, and
   links to any verification files. Images open in the browser; PDFs download.

So the common case, a coordinator whose email is already in the registry, needs no one to approve it, and the rest
reach the person best placed to decide. Two exceptions keep this safe: an address whose account an admin deactivated
always waits for a person, and an address gets at most three confirmation emails a day however often the form is
sent.

Verification files are kept in the database only while they're needed. Deciding a request deletes its files, and so
does leaving it unconfirmed for a week. Only the people who can decide the request can open them. Files are checked
by their content, not their name, so anything that isn't really a PDF, JPEG or PNG is refused. Nightly backups
include whatever files are waiting at the time, so they leave the backups after 30 days.

## Editing in the dashboard

Signed-in admins and nursery team members get an **Edit mode** switch. With it on, every value they're allowed to
change has a pencil next to it. Clicking it opens a small form in place; saving sends one change. The form says before
you save whether the edit applies right away or waits for approval.

This covers nursery names, descriptions, websites, planting season, program region, official acronym and T3 trial
prefix, coordinators and their roles and periods, emails and phone numbers, calendar dates, cooperators, and T3
folder links. People can be marked as no longer in a role, which keeps them under "Former contacts".

Anyone without edit rights sees **Something wrong or missing? Suggest a correction** under each nursery's name. It
opens a short form (what should change, name, email). The suggestion is stored, `CORRECTIONS_EMAIL` is emailed, and
admins see it at the top of the **Changes** page. A suggestion changes nothing by itself: an admin makes the edit in
edit mode, so it lands in the change log like any other, then marks it resolved or dismisses it. The public site has
no server to send the form to, so there the link opens an email to `CORRECTIONS_EMAIL` instead.

Every nursery's panel has the same sections in the same order, with a short note where nothing is recorded yet.
"Not yet confirmed by the nursery team" means no coordinator (or admin) has pressed **Confirm still correct**; once
they do, the panel shows the date and the next six-month check. The **Has > Due for a check** filter lists entries
that were never confirmed or are past that check.

The **Changes** page lists every edit, by people and by automatic checks, with who made it and when. Undo records a
new change rather than deleting anything, and refuses to undo a value that has been changed again since.

## The public site

`.github/workflows/pages.yml` builds the site on every push to `main` that touches `data/`, `nursery/` or the
requirements, and publishes it to GitHub Pages. To turn it on, set **Settings > Pages > Source** to "GitHub Actions"
and add the repository variable `PUBLIC_SITE` with the value `1` (**Settings > Secrets and variables > Actions >
Variables**). Until then the workflow is skipped.
Pages for a private repository needs a paid GitHub plan, and the published site is public either way.

The build runs the real app against a temporary database loaded from `data/directory.json`, saves every public API
response as a JSON file, and serves them next to the same front end. The page notices it's static and reads those
files, so the public site matches the app's public view. To build and look at it locally:

```bash
python -m nursery site --out _site
python -m http.server --directory _site 8080
```

## Scheduled checks

```bash
python -m nursery jobs t3-watch      # re-check every linked T3 folder; writes runs/t3-watch-<time>/LINK_AUDIT.md
python -m nursery jobs link-check    # check nursery websites and report links
python -m nursery jobs checkin       # list entries due for their six-month check and the emails that would go out
```

Each run writes its report to a new timestamped directory under `runs/`.

`t3-watch` reads T3's public folder tree, which needs no account. T3's BrAPI answers anonymous requests with 401, so a
live run checks that each folder still exists, its name, its program and its trial count. Seasons and locations are
refreshed when it's given an inventory made by the authenticated collector in the research repository:
`--snapshot <inventory dir>`. Changes go through the same policy as people's edits.

`checkin` writes the emails to `runs/checkin-<time>/emails.txt` and sends nothing unless you add `--send`. Leave it
that way until contacting coordinators has been agreed.

On a server they run from cron; see [Deploying to a server](#deploying-to-a-server).

## Deploying to a server

GitHub Pages only serves files, so it can carry the read-only site but not the app: sign-in, editing and the database
need a server that runs the Docker image. Any Linux machine with Docker will do, ideally one T3 already runs.

`.github/workflows/image.yml` runs the tests on every push to `main` and, if they pass, publishes the image to the
GitHub Container Registry as `ghcr.io/galibaanjum/cooperative-dashboards` (tags `latest` and the commit sha). The
server never builds anything; it pulls that image.

Setting up the server once:

1. Install Docker, clone this repository, and create `.env` with at least `BASE_URL` (the public https address),
   `SUPERADMIN_EMAILS` and the SMTP settings. Without SMTP nobody can sign in, since links only reach the log.
   The container runs as user 10001, so let it write its folders: `mkdir -p backups runs && sudo chown 10001
   data backups runs`.
2. If the image's package is private (GitHub makes new packages private), create a GitHub token with only
   `read:packages` and run `docker login ghcr.io -u <github user>` on the server, pasting the token as the password.
3. `docker compose pull && docker compose up -d`.
4. Put a reverse proxy with HTTPS in front of port 8000 (Caddy does certificates on its own; nginx with certbot also
   works, with `client_max_body_size 25m;` so verification files fit). The port is bound to 127.0.0.1, so the app is
   only reachable through the proxy.

Updating is `git pull && docker compose pull && docker compose up -d`. `up -d` only restarts the container when the
image actually changed, and the database volume is untouched. A rollback is setting the image tag in
`docker-compose.yml` to an earlier commit sha and running `up -d` again.

The server's crontab then does the routine work (times are examples):

```
*/15 * * * *  cd /srv/cooperative-dashboards && git pull -q && docker compose pull -q && docker compose up -d
0 3 * * *     cd /srv/cooperative-dashboards && docker compose exec -T app python -m nursery backup
0 4 * * 1     cd /srv/cooperative-dashboards && docker compose exec -T app python -m nursery jobs link-check
0 5 1 * *     cd /srv/cooperative-dashboards && docker compose exec -T app python -m nursery jobs t3-watch
```

`backup` copies the database into `backups/` while the app keeps running and keeps the newest 30; copy that folder
off the server too. `export` keeps the directory itself in git, but accounts and the change log exist only in the
database. To restore, stop the app and load a backup; `restore` first saves the current database next to it:

```bash
docker compose stop app
docker compose run --rm app python -m nursery restore /srv/backups/app-<time>.sqlite
docker compose up -d
```

### Security

Security doesn't rely on the server being hidden.

- Every write goes through the API, which checks the session and `nursery/policy.py` on the server. The public can
  only read, and the tests in `tests/test_policy.py` and `tests/test_auth.py` cover each rule.
- No passwords are stored. Sign-in links work once, for 15 minutes, and only hashes of links and sessions are kept.
- Session cookies are HttpOnly and SameSite (and Secure under https). Cross-site writes are refused, and API writes
  must be JSON.
- Sign-in and access request forms are rate limited per visitor (behind the proxy too, via `FORWARDED_ALLOW_IPS`), and
  each address gets a limited number of emails.
- Only super admins create or change admin accounts, and the super admins themselves come from the server's
  settings, not the page. Deactivating an account ends its sessions, and its email on record no longer approves it.
- Pages are sent with a strict Content-Security-Policy, framing is disabled, and the front end turns only `http(s)`
  addresses into links. CSV downloads can't carry spreadsheet formulas.
- Verification files are limited to three PDFs, JPEGs or PNGs of 5 MB, recognized by content, visible only to the
  request's reviewers and deleted once it's decided. Requests larger than 24 MB are refused before they're read.
- The container is unprivileged and read-only, and the port is reachable only from the machine itself.

## Configuration

Settings come from environment variables; copy `.env.example` to `.env` to set them. Docker Compose reads `.env`
automatically.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_PATH` | `data/app.sqlite` | SQLite file. Docker uses `/var/lib/nursery/app.sqlite` |
| `BASE_URL` | `http://localhost:8000` | Address used in emailed links. `https` also makes cookies Secure |
| `SUPERADMIN_EMAILS` | `ga324@cornell.edu` | Comma-separated. Add a shared T3 team address so access doesn't depend on one person |
| `REQUIRE_LOGIN` | `0` | `1` puts the whole dashboard behind sign-in |
| `SESSION_DAYS` | `14` | How long a sign-in lasts |
| `CORRECTIONS_EMAIL` | `ga324@cornell.edu` | Told about each suggested correction, and the Reply-To on every email; the public site's email link uses it, so it's public |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies whose `X-Forwarded-For` is trusted. `docker-compose.yml` sets `*`, safe with its loopback-only port |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_SENDER` | empty | Outgoing mail. Empty host prints emails to the server output |

### Sending email

The dashboard needs an account to send from. It only sends: every email carries `CORRECTIONS_EMAIL` as its Reply-To,
so replies go to that person, and access requests and suggestions are emailed to the super admins and
`CORRECTIONS_EMAIL` as before.

A Cornell address can't be the sending account. Microsoft 365 no longer accepts an app signing in with a password,
and Cornell's relay for applications (AppSMTP) sends only from a registered group account on a registered server.
Once the dashboard runs on a Cornell or T3 server, that relay or T3's mail server can replace the account below.

A free option that needs no domain of your own is a Gmail account used only for the dashboard:

1. Create the Google account, turn on 2-Step Verification, then create an app password at
   https://myaccount.google.com/apppasswords. Google shows a 16-character password once.
2. In `.env`:
   ```
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=the-account@gmail.com
   SMTP_PASSWORD=the app password, without spaces
   SMTP_SENDER=Cooperative Nursery Dashboard <the-account@gmail.com>
   ```
3. Restart (`docker compose up -d --force-recreate`) and check it with
   `docker compose exec app python -m nursery test-email you@example.org`.

Gmail allows about 500 messages a day, far more than sign-in links need. When the dashboard moves to a T3 server, use
T3's own mail server instead. If sending fails at any point, the error is in the server output and visitors still see
the same "on its way" message.

## Commands

```
python -m nursery init                      create or upgrade the database; load data/directory.json if it's new
python -m nursery serve [--host --port --reload]
python -m nursery export [PATH]             write the directory to data/directory.json
python -m nursery test-email ADDRESS        send a test email to check the SMTP settings
python -m nursery backup [DIR] [--keep N]   copy the database to DIR (default backups/), keeping the newest N
python -m nursery restore FILE              replace the database with a backup (stop the app first)
python -m nursery site --out DIR            build the public site
python -m nursery users list
python -m nursery users add EMAIL --role admin|member|viewer [--name NAME] [--nursery ID[:TEAM_ROLE]]...
python -m nursery users login-link EMAIL
python -m nursery users deactivate EMAIL
python -m nursery jobs t3-watch [--dry-run] [--snapshot DIR] [--tree-only] [--run DIR]
python -m nursery jobs link-check [--run DIR]
python -m nursery jobs checkin [--send] [--run DIR]
```

Nursery ids look like `nursery-10` (Northern Regional Performance Nursery); they're in each nursery's address on the
dashboard, e.g. `/#nursery/nursery-10`.

## Code layout

```
nursery/
  web.py            HTTP routes, sign-in, the JSON API
  directory.py      read queries behind the pages, and what the public may see
  changes.py        the change flow: validate, apply or hold, approve, reject, undo
  policy.py         who may change what, and what happens when they do
  access.py         team access requests and automatic approval
  suggestions.py    corrections suggested by visitors
  auth.py           accounts, sign-in links, sessions, super admins
  snapshot.py       data/directory.json export and load
  site.py           static public site build
  mail.py           SMTP, or printing to the console when it isn't configured
  config.py, db.py  settings, connections, migrations
  cli.py            the command line
  jobs/             T3 watcher, link check, check-ins
  migrations/       schema history (Alembic, run by `init`)
  static/           the front end: one page plus sign-in and request forms, no build step
data/directory.json the directory
tests/              pytest suite; each test gets its own database loaded from data/directory.json
```

## Development

```bash
python -m pytest -q
```

Schema changes go in a new file under `nursery/migrations/versions/`, numbered after the last one. `init` (and the
Docker container on start) applies them. If a migration adds a directory table, add it to `TABLES` in
`nursery/snapshot.py` so it's exported.

The front end is plain JavaScript and CSS served as-is. Relative paths are deliberate, so the same files work at the
server root and under the Pages project path.

## Handing over

Access doesn't depend on any one person's account. To hand the dashboard to someone else, add their address (or a shared
T3 address) to `SUPERADMIN_EMAILS` and restart; they sign in like anyone else. To retire the old one, remove it from
`SUPERADMIN_EMAILS`, restart, and deactivate that account on the Accounts page (removing it from the setting alone
leaves an ordinary admin account). Point `CORRECTIONS_EMAIL` at the new owner as well; it's the other setting that names
a person. Everything else they need is in this repository and the database volume.
