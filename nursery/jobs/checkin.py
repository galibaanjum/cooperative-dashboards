"""Six-month check-ins: which nursery entries are due, and the email each nursery lead gets.

By default nothing is sent: the emails are written to a run directory for review. With send=True each lead with an
account gets the email with a one-time sign-in link, through the configured mail backend.
"""
import datetime
from pathlib import Path

from .. import auth, mail
from ..config import ROOT, settings
from ..db import connect, q
from ..directory import CHECK_DAYS
from ..policy import LEADS

SUBJECT = "Please check the {nursery} entry in the Cooperative Nursery Dashboard"
BODY = """Hello {name},

The Triticeae Toolbox keeps a directory of USDA cooperative small-grain nurseries. You are listed as a lead for the
{nursery}. Could you take two minutes to check its entry? {status}

Sign in here (the link works once, for 15 minutes; you can ask for a new one at {base}/login):
{link}

On the nursery's page you can correct the description, website, calendar dates and cooperators, or press
"Confirm still correct" if nothing has changed.

Thank you,
The Triticeae Toolbox team
"""


def due(con, today=None):
    """Nurseries never confirmed, or last confirmed CHECK_DAYS or more days ago."""
    today = today or datetime.date.today()
    rows = q(con, """select d.nursery_id, d.display_name, max(p.verified_at) verified_at from nursery_details d
        left join field_provenance p on p.entity_type='nursery' and p.entity_id=d.nursery_id
        group by d.nursery_id order by d.display_name""")
    out = []
    for r in rows:
        last = r["verified_at"] and datetime.datetime.fromisoformat(r["verified_at"]).date()
        if not last or (today - last).days >= CHECK_DAYS:
            out.append(dict(r, last=last))
    return out


def run_checkin(db=None, run=None, send=False):
    """Write the check-in emails and CHECKIN.md to a new run directory.

    Nothing is sent unless send=True; each email then carries a fresh sign-in link. Returns the run directory and
    the counts of entries due, emails, and due entries with no lead account.
    """
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = Path(run or ROOT / "runs" / f"checkin-{stamp}")
    run.mkdir(parents=True, exist_ok=True)
    with connect(write=send, db=db) as con:
        entries = due(con)
        leads = q(con, f"""select u.id, u.email, u.name, m.nursery_id from users u join memberships m on m.user_id=u.id
            where u.active=1 and m.team_role in {LEADS}""")
        emails, nobody = [], []
        for e in entries:
            who = [c for c in leads if c["nursery_id"] == e["nursery_id"]]
            if not who:
                nobody.append(e["display_name"])
            status = f"It was last confirmed on {e['last'].isoformat()}." if e["last"] else "It hasn't been confirmed yet."
            for c in who:
                link = auth.login_link(auth.issue_token(con, c["id"])) if send else "(sign-in link added when sent)"
                subject = SUBJECT.format(nursery=e["display_name"])
                body = BODY.format(name=c["name"] or c["email"], nursery=e["display_name"], status=status,
                                   base=settings().base_url, link=link)
                if send:
                    mail.send(c["email"], subject, body)
                emails.append(f"To: {c['email']}\nSubject: {subject}\n\n{body}")
        if send:
            con.commit()
    (run / "emails.txt").write_text(("\n" + "-" * 72 + "\n").join(emails) or "No nursery leads are due for a check-in.\n")
    (run / "CHECKIN.md").write_text("\n".join([
        f"# Check-in · {run.name}", "", "Emails were sent." if send else "Nothing was sent; the emails are in emails.txt.", "",
        f"- Entries due (never confirmed, or confirmed {CHECK_DAYS}+ days ago): {len(entries)}",
        f"- Emails to nursery leads: {len(emails)}",
        f"- Due, but no lead has an account yet: {len(nobody)}", ""] + [f"  - {n}" for n in nobody]) + "\n")
    return run, len(entries), len(emails), len(nobody)
