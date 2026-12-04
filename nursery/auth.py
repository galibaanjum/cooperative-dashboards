"""Users, one-time sign-in links and sessions.

There are no passwords. A sign-in link carries a random 32-byte token that expires after 15 minutes and works once.
Only SHA-256 hashes of tokens and session ids are stored, so a copy of the database holds nothing usable.
Super admins are the addresses in SUPERADMIN_EMAILS; their accounts are created on first use.
"""
import datetime
import hashlib
import re
import secrets

from . import mail
from .config import settings
from .db import new_id, now, one, q
from .policy import TEAM_ROLES

ROLES = ("admin", "member", "viewer")
TOKEN_MINUTES = 15
TOKENS_PER_WINDOW = 5
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def digest(secret):
    """SHA-256 of a token or session id. Only the digest is stored."""
    return hashlib.sha256(secret.encode()).hexdigest()


def later(**delta):
    """A UTC time offset from now, formatted like db.now() so the two compare as strings."""
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**delta)).isoformat(timespec="microseconds")


def norm_email(email):
    """Trim and lower-case an address. ValueError if it isn't one."""
    email = (email or "").strip().lower()
    if not EMAIL.match(email):
        raise ValueError(f"not an email address: {email!r}")
    return email


def is_superadmin(user):
    """Whether the user's address is in SUPERADMIN_EMAILS."""
    return bool(user) and user["email"] in settings().superadmins


def ensure_superadmins(con):
    """Make sure every SUPERADMIN_EMAILS address has an active admin account, restoring one that was demoted
    or deactivated.
    """
    for email in settings().superadmins:
        user = one(con, "select id, role, active from users where email=?", email)
        if not user:
            con.execute("insert into users(id, email, name, role, active, created_at, created_by) values (?,?,?,?,1,?,?)",
                        (new_id(), email, email.split("@")[0], "admin", now(), "SUPERADMIN_EMAILS"))
        elif user["role"] != "admin" or not user["active"]:
            con.execute("update users set role='admin', active=1 where id=?", (user["id"],))


def save_user(con, email, name, role, by, memberships=None):
    """Create a user or update an existing one. memberships, when given, replaces {nursery_id: team_role}."""
    email = norm_email(email)
    if role not in ROLES:
        raise ValueError(f"role must be one of: {', '.join(ROLES)}")
    if memberships:
        bad = [r for r in memberships.values() if r not in TEAM_ROLES]
        if bad:
            raise ValueError(f"unknown team role: {bad[0]}")
        known = {r["id"] for r in q(con, "select id from nurseries")}
        missing = [n for n in memberships if n not in known]
        if missing:
            raise LookupError(f"unknown nursery: {missing[0]}")
    user = one(con, "select * from users where email=?", email)
    if user:
        con.execute("update users set name=?, role=?, active=1 where id=?", (name or user["name"], role, user["id"]))
        uid = user["id"]
    else:
        uid = new_id()
        con.execute("insert into users(id, email, name, role, active, created_at, created_by) values (?,?,?,?,1,?,?)",
                    (uid, email, name or email.split("@")[0], role, now(), by))
    if memberships is not None:
        con.execute("delete from memberships where user_id=?", (uid,))
        con.executemany("insert into memberships values (?,?,?,?,?)",
                        [(uid, nid, team, by, now()) for nid, team in memberships.items()])
    return uid


def add_membership(con, user_id, nursery_id, team_role, by):
    """Add the user to a nursery's team, or change their team role there."""
    con.execute("""insert into memberships values (?,?,?,?,?) on conflict(user_id, nursery_id)
        do update set team_role=excluded.team_role, granted_by=excluded.granted_by, granted_at=excluded.granted_at""",
                (user_id, nursery_id, team_role, by, now()))


def set_active(con, user_id, active):
    """Activate or deactivate an account. Deactivating also ends all of its sessions."""
    con.execute("update users set active=? where id=?", (int(active), user_id))
    if not active:
        con.execute("update sessions set revoked_at=? where user_id=? and revoked_at is null", (now(), user_id))


def list_users(con):
    """Every account with its nursery memberships, for the Accounts page and `users list`."""
    users = q(con, "select id, email, name, role, active, created_at, last_login_at from users order by role, email")
    teams = q(con, """select m.user_id, m.nursery_id, m.team_role, d.display_name nursery from memberships m
        join nursery_details d on d.nursery_id=m.nursery_id order by d.display_name""")
    for u in users:
        u["memberships"] = [t for t in teams if t["user_id"] == u["id"]]
        u["superadmin"] = is_superadmin(u)
    return users


def issue_token(con, user_id):
    """Store a new sign-in token for the user and return the token itself (only its digest is kept)."""
    token = secrets.token_urlsafe(32)
    con.execute("insert into login_tokens values (?,?,?,?,null)", (digest(token), user_id, now(), later(minutes=TOKEN_MINUTES)))
    return token


def login_link(token):
    """The emailed sign-in URL. The token rides in the #fragment, so it never reaches server or proxy logs."""
    return f"{settings().base_url}/auth/confirm#token={token}"


def request_link(con, email):
    """Email a sign-in link to an active user. Returns nothing either way, so callers can't reveal who has an account."""
    try:
        email = norm_email(email)
    except ValueError:
        return
    if email in settings().superadmins:
        ensure_superadmins(con)
    user = one(con, "select id, name from users where email=? and active=1", email)
    if not user:
        return
    window = later(minutes=-TOKEN_MINUTES)
    if one(con, "select count(*) n from login_tokens where user_id=? and created_at>?", user["id"], window)["n"] >= TOKENS_PER_WINDOW:
        return
    link = login_link(issue_token(con, user["id"]))
    mail.send(email, "Your sign-in link for the Cooperative Nursery Dashboard",
              f"Hello {user['name']},\n\nUse this link within {TOKEN_MINUTES} minutes to sign in. It works once.\n\n{link}\n\n"
              "If you didn't ask for it, you can ignore this email.\n")


def consume_token(con, token):
    """Use up a sign-in token. Returns its active user, or None if the token is unknown, used or expired."""
    h, t = digest(token or ""), now()
    if con.execute("update login_tokens set used_at=? where token_hash=? and used_at is null and expires_at>?", (t, h, t)).rowcount != 1:
        return None
    user = one(con, "select u.* from users u join login_tokens l on l.user_id=u.id where l.token_hash=? and u.active=1", h)
    if user:
        con.execute("update users set last_login_at=? where id=?", (t, user["id"]))
    return user


def create_session(con, user_id):
    """Start a session for the user and return the id that goes in the cookie."""
    sid = secrets.token_urlsafe(32)
    con.execute("insert into sessions values (?,?,?,?,null)", (digest(sid), user_id, now(), later(days=settings().session_days)))
    return sid


def session_user(con, sid):
    """The user behind a session cookie, with memberships and the super admin flag, or None."""
    if not sid:
        return None
    user = one(con, """select u.id, u.email, u.name, u.role from sessions s join users u on u.id=s.user_id
        where s.id_hash=? and s.revoked_at is null and s.expires_at>? and u.active=1""", digest(sid), now())
    if user:
        user["memberships"] = {r["nursery_id"]: r["team_role"] for r in
                               q(con, "select nursery_id, team_role from memberships where user_id=?", user["id"])}
        user["superadmin"] = is_superadmin(user)
    return user


def end_session(con, sid):
    """Revoke a session (sign out). Unknown ids are ignored."""
    con.execute("update sessions set revoked_at=? where id_hash=? and revoked_at is null", (now(), digest(sid or "")))
