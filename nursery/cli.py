"""Command line: python -m nursery <command>. Run with no arguments for the list of commands."""
import argparse
import datetime
import smtplib
import sys
from pathlib import Path

from . import auth, db
from .config import ROOT, SNAPSHOT, settings
from .policy import TEAM_ROLES


def cmd_init(a):
    """Apply migrations, load the snapshot into an empty database, and make sure super admin accounts exist."""
    db.migrate()
    from .snapshot import load
    with db.connect() as con:
        empty = not con.execute("select count(*) from nurseries").fetchone()[0]
    if empty:
        counts = load(SNAPSHOT)
        print(f"loaded {counts['nurseries']} nurseries from {SNAPSHOT.name}")
    _write(auth.ensure_superadmins)
    print(f"database ready at {settings().db} (schema {db.schema_version()})")


def cmd_serve(a):
    """Run the web app with uvicorn, failing early if the database hasn't been created."""
    import uvicorn
    db.connect().close()
    uvicorn.run("nursery.web:app", host=a.host, port=a.port, proxy_headers=True, reload=a.reload)


def cmd_export(a):
    """Write the directory tables to a snapshot file."""
    from .snapshot import export
    counts = export(Path(a.path))
    print(f"wrote {a.path}: {counts['nurseries']} nurseries, {counts['people']} people, {counts['contacts']} contacts")


def cmd_site(a):
    """Build the static public site."""
    from .site import build
    print(f"built {build(a.out)} pages into {a.out}")


def cmd_test_email(a):
    """Send one email through SMTP and report any failure, rather than logging it as the app does."""
    from . import mail
    if not settings().mail_configured:
        raise RuntimeError("SMTP_HOST isn't set, so emails are printed to the server output instead of sent (see .env.example)")
    try:
        mail.deliver(a.address, "Test email from the Cooperative Nursery Dashboard",
                     "This is a test. If you can read it, the dashboard can send sign-in links.\n")
    except (OSError, smtplib.SMTPException) as e:
        raise RuntimeError(f"could not send through {settings().smtp['host']}: {e}")
    print(f"sent a test email to {a.address}")


def cmd_backup(a):
    """Write a timestamped copy of the database to the backup directory and delete all but the newest --keep."""
    folder = Path(a.dir)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"wrote {db.backup(folder / f'app-{stamp}.sqlite')}")
    for old in sorted(folder.glob("app-*.sqlite"))[:-a.keep]:
        old.unlink()


def cmd_restore(a):
    """Replace the database with a backup, after first backing up the current one next to it."""
    src = Path(a.file)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    saved = db.backup(src.parent / f"before-restore-{stamp}.sqlite")
    db.restore(src)
    print(f"restored {src} (the database as it was is in {saved}); start the app again")


def _write(fn):
    """Run fn(con) in a write transaction and commit."""
    with db.connect(write=True) as con:
        out = fn(con)
        con.commit()
    return out


def _memberships(values):
    """Turn --nursery ID[:TEAM_ROLE] values into {nursery_id: team_role}; the team role defaults to coordinator."""
    out = {}
    for v in values or []:
        nursery, _, team = v.partition(":")
        out[nursery] = team or "coordinator"
    return out


def cmd_users_list(a):
    """Print every account with its role and nursery memberships."""
    with db.connect() as con:
        for u in auth.list_users(con):
            teams = ", ".join(f"{m['nursery_id']}:{m['team_role']}" for m in u["memberships"])
            flag = "super admin" if u["superadmin"] else u["role"]
            print(f"{u['email']:<36} {flag:<12} {'active' if u['active'] else 'inactive':<9} {teams}")


def cmd_users_add(a):
    """Create or update an account."""
    _write(lambda con: auth.save_user(con, a.email, a.name, a.role, "cli", _memberships(a.nursery) or None))
    print(f"saved {a.email} as {a.role}")


def cmd_users_link(a):
    """Print a one-time sign-in link for an active account without sending any email."""
    def make(con):
        auth.ensure_superadmins(con)
        u = db.one(con, "select id from users where email=? and active=1", auth.norm_email(a.email))
        if not u:
            raise LookupError(f"no active user {a.email}")
        return auth.login_link(auth.issue_token(con, u["id"]))
    print(_write(make))


def cmd_users_deactivate(a):
    """Deactivate an account and end its sessions."""
    def off(con):
        u = db.one(con, "select id from users where email=?", auth.norm_email(a.email))
        if not u:
            raise LookupError(f"no user {a.email}")
        auth.set_active(con, u["id"], False)
    _write(off)
    print(f"deactivated {a.email}")


def cmd_t3_watch(a):
    """Run the T3 folder watcher."""
    from .jobs import t3_watch
    run, counts, _ = t3_watch.run_watch(run=a.run, snapshot=a.snapshot, apply=not a.dry_run, tree_only=a.tree_only or None)
    print(f"{counts} -> {run / 'LINK_AUDIT.md'}")


def cmd_link_check(a):
    """Check nursery websites and report links."""
    from .jobs import link_check
    run, total, bad = link_check.run_check(run=a.run)
    print(f"{total} links, {bad} not answering -> {run / 'LINK_CHECK.md'}")


def cmd_checkin(a):
    """Write the six-month check-in emails, and send them with --send."""
    from .jobs import checkin
    run, due, emails, nobody = checkin.run_checkin(run=a.run, send=a.send)
    print(f"{due} entries due, {emails} emails, {nobody} without a team account -> {run / 'CHECKIN.md'}")


def parser():
    """The argument parser for every command."""
    p = argparse.ArgumentParser(prog="python -m nursery", description="Cooperative Nursery Dashboard")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    sub.add_parser("init", help="create or upgrade the database and load data/directory.json into a new one").set_defaults(fn=cmd_init)
    sub.add_parser("migrate", help="upgrade the database schema").set_defaults(fn=lambda a: db.migrate())
    s = sub.add_parser("serve", help="run the web app")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true", help="restart on code changes (development)")
    s.set_defaults(fn=cmd_serve)
    e = sub.add_parser("export", help="write the directory to data/directory.json")
    e.add_argument("path", nargs="?", default=str(SNAPSHOT))
    e.set_defaults(fn=cmd_export)
    t = sub.add_parser("test-email", help="send a test email to check the SMTP settings")
    t.add_argument("address")
    t.set_defaults(fn=cmd_test_email)
    bk = sub.add_parser("backup", help="write a timestamped copy of the database (safe while the app runs)")
    bk.add_argument("dir", nargs="?", default=str(ROOT / "backups"))
    bk.add_argument("--keep", type=int, default=30, help="how many backups to keep (default 30)")
    bk.set_defaults(fn=cmd_backup)
    rs = sub.add_parser("restore", help="replace the database with a backup (stop the app first)")
    rs.add_argument("file")
    rs.set_defaults(fn=cmd_restore)
    b = sub.add_parser("site", help="build the static public site")
    b.add_argument("--out", default="_site")
    b.set_defaults(fn=cmd_site)

    users = sub.add_parser("users", help="manage accounts").add_subparsers(dest="users_cmd", required=True, metavar="action")
    users.add_parser("list").set_defaults(fn=cmd_users_list)
    add = users.add_parser("add", help="create or update an account")
    add.add_argument("email")
    add.add_argument("--name", default="")
    add.add_argument("--role", required=True, choices=auth.ROLES)
    add.add_argument("--nursery", action="append", metavar="ID[:TEAM_ROLE]",
                     help=f"nursery membership; team roles: {', '.join(TEAM_ROLES)} (default coordinator)")
    add.set_defaults(fn=cmd_users_add)
    link = users.add_parser("login-link", help="print a one-time sign-in link")
    link.add_argument("email")
    link.set_defaults(fn=cmd_users_link)
    off = users.add_parser("deactivate", help="remove access and end sessions")
    off.add_argument("email")
    off.set_defaults(fn=cmd_users_deactivate)

    jobs = sub.add_parser("jobs", help="scheduled checks").add_subparsers(dest="jobs_cmd", required=True, metavar="job")
    w = jobs.add_parser("t3-watch", help="re-check every linked T3 folder and write LINK_AUDIT.md")
    w.add_argument("--dry-run", action="store_true", help="report only")
    w.add_argument("--snapshot", help="compare against an inventory directory from the R collector instead of fetching")
    w.add_argument("--tree-only", action="store_true", help="with --snapshot, check only what the public tree shows")
    w.add_argument("--run", help="output directory (default runs/t3-watch-<UTC time>)")
    w.set_defaults(fn=cmd_t3_watch)
    lc = jobs.add_parser("link-check", help="check nursery websites and report links")
    lc.add_argument("--run")
    lc.set_defaults(fn=cmd_link_check)
    ci = jobs.add_parser("checkin", help="list entries due for their six-month check and the emails that would go out")
    ci.add_argument("--send", action="store_true", help="send the emails (needs SMTP settings)")
    ci.add_argument("--run")
    ci.set_defaults(fn=cmd_checkin)
    return p


def main(argv=None):
    """Entry point for python -m nursery. Expected errors exit with a one-line message instead of a traceback."""
    args = parser().parse_args(argv)
    try:
        args.fn(args)
    except (RuntimeError, ValueError, LookupError) as e:
        sys.exit(f"error: {e}")
