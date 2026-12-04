"""Corrections suggested by visitors.

Anyone can send one from a nursery's page without an account. It is stored with the sender's name and email, and the
CORRECTIONS_EMAIL address is told. A suggestion changes nothing by itself: an admin makes the edit in the dashboard,
where it is recorded in the change log like any other, then marks the suggestion resolved, or dismisses it.
"""
from . import mail
from .auth import norm_email
from .config import settings
from .db import new_id, now, one, q


class Forbidden(Exception):
    pass


def submit(con, nursery_id, name, email, message):
    """Store a suggestion and tell CORRECTIONS_EMAIL. ValueError for missing or oversized fields."""
    name, message = " ".join((name or "").split()), (message or "").strip()
    email = norm_email(email)
    if not name or not message:
        raise ValueError("your name and the correction are required")
    if len(name) > 200 or len(message) > 4000:
        raise ValueError("the name must be under 200 characters and the correction under 4000")
    nursery = one(con, "select display_name from nursery_details where nursery_id=?", nursery_id)
    if not nursery:
        raise LookupError("unknown nursery")
    sid = new_id()
    con.execute("insert into suggestions(id, nursery_id, name, email, message, created_at) values (?,?,?,?,?,?)",
                (sid, nursery_id, name, email, message, now()))
    if settings().corrections_email:
        mail.send(settings().corrections_email, f"Suggested correction: {nursery['display_name']}",
                  f"{name} ({email}) suggests a correction to the {nursery['display_name']} entry:\n\n{message}\n\n"
                  f"Review it on the Changes page: {settings().base_url}/changes\n"
                  f"The entry: {settings().base_url}/#nursery/{nursery_id}\n")
    return sid


def listing(con, actor, status="open"):
    """Suggestions with the given status, newest first. Admins only."""
    _admin(actor)
    return q(con, """select s.*, d.display_name nursery from suggestions s join nursery_details d on d.nursery_id=s.nursery_id
        where s.status=? order by s.created_at desc""", status)


def decide(con, actor, suggestion_id, status, note=""):
    """Mark an open suggestion resolved (the edit was made) or dismissed."""
    _admin(actor)
    if status not in ("resolved", "dismissed"):
        raise ValueError("a suggestion is resolved or dismissed")
    if con.execute("update suggestions set status=?, decided_by=?, decided_at=?, decision_note=? where id=? and status='open'",
                   (status, actor["id"], now(), note or "", suggestion_id)).rowcount != 1:
        raise LookupError("no open suggestion with that id")


def _admin(actor):
    """Forbidden unless the actor is an admin."""
    if actor["role"] != "admin":
        raise Forbidden("only admins handle suggested corrections")
