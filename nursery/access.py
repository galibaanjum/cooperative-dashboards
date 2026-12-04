"""Requests to join a nursery's team (coordinator, co-coordinator, cooperator, breeder or data contact).

1. Anyone submits the form. We email a verification link to the address they gave.
2. When they open it, the request is checked against the directory:
   - the address is a contact on record for one of the nursery's current coordinators -> approved for any team role
   - the address belongs to one of the nursery's cooperators -> approved for cooperator, breeder or data contact
   Only contacts and roles that come from the source registry, a cited source or an approved change count;
   unreviewed research candidates do not, and neither does an address whose account an admin deactivated.
3. Anything else waits for a person: super admins and admins for every request, and the nursery's coordinators for
   cooperators, breeders and data contacts. They are emailed and see the request on the Changes page.

Requesters can attach verification files (a photo or scan of an institutional ID or USDA card) for whoever reviews
the request. Only PDF, JPEG and PNG are accepted, recognized by their content rather than their name. The files are
deleted when the request is decided, or after a week if it is never confirmed.
"""
import base64
import binascii
import secrets

from . import mail
from .auth import add_membership, digest, later, norm_email, save_user
from .config import settings
from .db import new_id, now, one, q
from .policy import LEADS, TEAM_ROLES, can_decide_access

TRUSTED = ("inherited", "source_supported", "human_accepted", "directory_submitted", "directory_entered")
COORDINATOR_KINDS = ("registry", "coordinator", "co_coordinator", "trial_coordinator")
REQUESTS_PER_DAY = 3  # unconfirmed requests per address, so the form can't be used to flood someone's inbox
MAX_FILES, MAX_FILE_BYTES = 3, 5 * 1024 * 1024
FILE_TYPES = {b"%PDF-": "application/pdf", b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


class Forbidden(Exception):
    pass


def submit(con, email, name, institution, nursery_id, team_role, message="", files=()):
    """Store the request and its verification files, and email a verification link to the address given.

    files are (filename, base64 data) pairs from the form.
    """
    email = norm_email(email)
    name, institution = " ".join((name or "").split()), " ".join((institution or "").split())
    if not name or team_role not in TEAM_ROLES:
        raise ValueError("name and a team role are required")
    if len(name) > 200 or len(institution) > 200:
        raise ValueError("name and institution must be under 200 characters")
    if not one(con, "select 1 x from nurseries where id=?", nursery_id):
        raise LookupError("unknown nursery")
    files = [_file(filename, data) for filename, data in files]
    if len(files) > MAX_FILES:
        raise ValueError(f"attach at most {MAX_FILES} files")
    con.execute("""delete from access_request_files where request_id in
        (select id from access_requests where status='unverified' and created_at<?)""", (later(days=-7),))
    recent = one(con, "select count(*) n from access_requests where email=? and status='unverified' and created_at>?", email, later(days=-1))
    if recent["n"] >= REQUESTS_PER_DAY:
        return  # same answer as success, without another email
    token, request_id = secrets.token_urlsafe(32), new_id()
    con.execute("""insert into access_requests(id, email, name, institution, nursery_id, team_role, message, status, token_hash, created_at)
        values (?,?,?,?,?,?,?, 'unverified', ?, ?)""",
                (request_id, email, name, institution, nursery_id, team_role, (message or "").strip()[:2000], digest(token), now()))
    for filename, content_type, data in files:
        con.execute("""insert into access_request_files(id, request_id, filename, content_type, size, data, created_at)
            values (?,?,?,?,?,?,?)""", (new_id(), request_id, filename, content_type, len(data), data, now()))
    nursery = one(con, "select display_name from nursery_details where nursery_id=?", nursery_id)["display_name"]
    mail.send(email, "Confirm your request to join the Cooperative Nursery Dashboard",
              f"Hello {name},\n\nWe received a request to add you as {TEAM_ROLES[team_role]} for the {nursery}.\n"
              f"Open this link to confirm it's you:\n\n{settings().base_url}/access/verify#token={token}\n\n"
              "If you didn't ask for this, ignore this email and nothing will happen.\n")


def _file(filename, data):
    """Decode one uploaded file and check its size and type. Returns (filename, content type, bytes)."""
    try:
        raw = base64.b64decode(data or "", validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("a file could not be read; try attaching it again")
    filename = " ".join((filename or "file").split())[-200:]
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError(f"{filename} is empty or larger than {MAX_FILE_BYTES // 1024 // 1024} MB")
    content_type = next((t for magic, t in FILE_TYPES.items() if raw.startswith(magic)), None)
    if not content_type:
        raise ValueError(f"{filename} isn't a PDF, JPEG or PNG")
    return filename, content_type, raw


def files(con, request_id):
    """The verification files on a request, without their contents."""
    return q(con, "select id, filename, content_type, size from access_request_files where request_id=? order by created_at, filename",
             request_id)


def file(con, actor, request_id, file_id):
    """One verification file, for someone who can decide the request. LookupError if it's gone."""
    req = get(con, request_id)
    if not can_decide_access(actor, req["nursery_id"], req["team_role"]):
        raise Forbidden("you can't see this request's files")
    row = one(con, "select filename, content_type, data from access_request_files where id=? and request_id=?", file_id, request_id)
    if not row:
        raise LookupError("no such file")
    return row


def record_match(con, email, nursery_id, team_role):
    """What in the directory, if anything, vouches for this address on this nursery.

    A deactivated account never matches: an admin turned it off, so only a person may turn it back on.
    """
    if one(con, "select 1 x from users where email=? and active=0", email):
        return ""
    lead = one(con, f"""select d.display_name from contacts c join appointments a on a.person_id=c.person_id
        join person_details d on d.person_id=c.person_id
        where lower(c.value)=? and c.kind='email' and c.active=1 and c.evidence_status in {TRUSTED}
        and a.nursery_id=? and a.display_group='current' and a.role_kind in {COORDINATOR_KINDS}
        and a.evidence_status in {TRUSTED}""", email, nursery_id)
    if lead:
        return f"email on record for {lead['display_name']}, current coordinator"
    if team_role not in LEADS:
        coop = one(con, "select name from cooperators where lower(email)=? and nursery_id=? and active=1", email, nursery_id)
        if coop:
            return f"email on record for cooperator {coop['name']}"
    return ""


def verify(con, token):
    """Returns the request after verification (status 'approved' or 'pending'), or None for a bad or used token."""
    req = one(con, "select * from access_requests where token_hash=? and status='unverified'", digest(token or ""))
    if not req:
        return None
    match = record_match(con, req["email"], req["nursery_id"], req["team_role"])
    con.execute("update access_requests set status='pending', verified_at=?, matched_record=?, token_hash=null where id=?",
                (now(), match, req["id"]))
    if match:
        return _approve(con, req["id"], "auto-approved", f"Matched the directory: {match}")
    _notify_approvers(con, req)
    return get(con, req["id"])


def get(con, request_id):
    """One request, with the nursery's name. LookupError if it doesn't exist."""
    req = one(con, """select r.*, d.display_name nursery from access_requests r
        join nursery_details d on d.nursery_id=r.nursery_id where r.id=?""", request_id)
    if not req:
        raise LookupError("no such request")
    return req


def listing(con, actor, status="pending"):
    """Requests with the given status that this actor may decide."""
    rows = q(con, """select r.id, r.email, r.name, r.institution, r.nursery_id, r.team_role, r.message, r.status,
        r.matched_record, r.created_at, r.verified_at, r.decided_by, r.decided_at, r.decision_note, d.display_name nursery
        from access_requests r join nursery_details d on d.nursery_id=r.nursery_id
        where r.status=? order by r.created_at desc""", status)
    return [dict(r, files=files(con, r["id"])) for r in rows if can_decide_access(actor, r["nursery_id"], r["team_role"])]


def decide(con, actor, request_id, approve, note=""):
    """Approve or deny a pending request and email the requester. Forbidden if the actor can't decide it."""
    req = get(con, request_id)
    if req["status"] != "pending":
        raise ValueError(f"this request is {req['status']}")
    if not can_decide_access(actor, req["nursery_id"], req["team_role"]):
        raise Forbidden("you can't decide this request")
    if approve:
        return _approve(con, request_id, actor["id"], note)
    con.execute("update access_requests set status='denied', decided_by=?, decided_at=?, decision_note=? where id=?",
                (actor["id"], now(), note, request_id))
    con.execute("delete from access_request_files where request_id=?", (request_id,))
    mail.send(req["email"], "Your Cooperative Nursery Dashboard request",
              f"Hello {req['name']},\n\nYour request to join the {req['nursery']} team wasn't approved."
              + (f"\n\nNote from the reviewer: {note}" if note else "") + "\n\nReply to this email if you think this is a mistake.\n")
    return get(con, request_id)


def _approve(con, request_id, decided_by, note):
    """Give the requester a member account (an admin keeps theirs), add the team membership and email them."""
    req = get(con, request_id)
    user = one(con, "select id, role from users where email=?", req["email"])
    if user and user["role"] == "admin":
        uid = user["id"]
    else:
        uid = save_user(con, req["email"], req["name"], "member", by=decided_by)
    add_membership(con, uid, req["nursery_id"], req["team_role"], decided_by)
    con.execute("update access_requests set status='approved', decided_by=?, decided_at=?, decision_note=? where id=?",
                (decided_by, now(), note, request_id))
    con.execute("delete from access_request_files where request_id=?", (request_id,))
    mail.send(req["email"], "You're on the Cooperative Nursery Dashboard",
              f"Hello {req['name']},\n\nYou can now edit the {req['nursery']} entry as {TEAM_ROLES[req['team_role']]}.\n"
              f"Sign in at {settings().base_url}/login with this email address.\n")
    return get(con, request_id)


def _notify_approvers(con, req):
    """Email everyone who can decide the request: super admins, admins, and for cooperators, breeders and
    data contacts, the nursery's coordinators too.
    """
    nursery = one(con, "select display_name from nursery_details where nursery_id=?", req["nursery_id"])["display_name"]
    approvers = set(settings().superadmins) | {r["email"] for r in q(con, "select email from users where role='admin' and active=1")}
    if req["team_role"] not in LEADS:
        approvers |= {r["email"] for r in q(con, f"""select u.email from memberships m join users u on u.id=m.user_id
            where m.nursery_id=? and m.team_role in {LEADS} and u.active=1""", req["nursery_id"])}
    body = (f"{req['name']} ({req['email']}, {req['institution'] or 'no institution given'}) asked to join the {nursery} team "
            f"as {TEAM_ROLES[req['team_role']]}.\n\nNothing in the directory confirms this address for the nursery, so it needs a "
            f"person to decide.\n" + (f"\nTheir note: {req['message']}\n" if req["message"] else "")
            + (f"\nThey attached {n} verification file{'s' if n > 1 else ''}, which you can open on the Changes page.\n"
               if (n := len(files(con, req["id"]))) else "\nThey didn't attach any verification files.\n")
            + f"\nApprove or deny it at {settings().base_url}/changes\n")
    for email in sorted(approvers):
        mail.send(email, f"Access request: {req['name']} for {nursery}", body)
