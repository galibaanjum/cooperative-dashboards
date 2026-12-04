"""HTTP layer: pages, the JSON API, sign-in and access requests. Business rules live in the modules it calls."""
import contextvars
import csv
import html
import io
import json
import time
import urllib.parse
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import access, auth, changes, directory, suggestions
from .config import PACKAGE, settings
from .db import connect, new_id, now, one, q
from .policy import TEAM_ROLES

STATIC = PACKAGE / "static"
COOKIE = "nursery_session"
OPEN_PATHS = {"/login", "/request-access", "/auth/request", "/auth/confirm", "/auth/logout", "/access/options",
              "/access/request", "/access/verify", "/healthz", "/favicon.ico", "/api/me", "/api/suggestions"}
DECISIONS = {"accept", "reject", "needs more evidence", "note"}
MAX_BODY = 24 * 1024 * 1024  # room for three 5 MB verification files, base64-encoded, on an access request
# The front end loads nothing from other sites and has no inline scripts or styles, so the policy can be strict.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}

USER = contextvars.ContextVar("user", default=None)

app = FastAPI(title="Cooperative Nursery Dashboard", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def user():
    """The signed-in user for this request, or None."""
    return USER.get()


def require(*roles):
    """The signed-in user. 401 if nobody is signed in, 403 if their role isn't one of roles."""
    u = USER.get()
    if not u:
        raise HTTPException(401, "Sign in first.")
    if roles and u["role"] not in roles:
        raise HTTPException(403, "Your account can't do this.")
    return u


def write(fn, *args, **kwargs):
    """Run fn(con, ...) in a transaction and turn domain errors into HTTP status codes."""
    with connect(write=True) as con:
        try:
            out = fn(con, *args, **kwargs)
        except (changes.Forbidden, access.Forbidden, suggestions.Forbidden) as e:
            raise HTTPException(403, str(e))
        except changes.Conflict as e:
            raise HTTPException(409, str(e))
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        con.commit()
    return out


def read(fn, *args):
    """Run fn(con, ...) on a read-only connection."""
    with connect() as con:
        return fn(con, *args)


@app.middleware("http")
async def identify(request: Request, call_next):
    """Resolve the session, refuse cross-site writes, apply REQUIRE_LOGIN when it is set, and add security headers."""
    path = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin not in (f"{request.url.scheme}://{request.headers.get('host', '')}", settings().base_url):
            return JSONResponse({"detail": "Cross-site request refused."}, 403)
        if path.startswith("/api/") and not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "Send JSON."}, 415)
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return JSONResponse({"detail": "That's too large to send. Attach smaller files."}, 413)
    sid = request.cookies.get(COOKIE)
    u = read(auth.session_user, sid) if sid else None
    token = USER.set(u)
    try:
        if not u and settings().require_login and path not in OPEN_PATHS and not path.startswith("/static/"):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Sign in first."}, 401)
            return Response(status_code=303, headers={"location": "/login"})
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if settings().cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"  # revalidate, so a deploy shows up without a hard refresh
        return response
    finally:
        USER.reset(token)


# Pages ---------------------------------------------------------------------------------------------------------------

def page(name):
    """Serve one of the static HTML pages."""
    return HTMLResponse((STATIC / name).read_text())


@app.get("/", response_class=HTMLResponse)
@app.get("/changes", response_class=HTMLResponse)
@app.get("/review", response_class=HTMLResponse)
@app.get("/admin", response_class=HTMLResponse)
def index():
    """The dashboard page. The front end picks the view from the path."""
    return page("index.html")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    """The sign-in form."""
    return page("login.html")


@app.get("/request-access", response_class=HTMLResponse)
def request_page():
    """The team access request form."""
    return page("request.html")


@app.get("/favicon.ico")
def favicon():
    """No icon; answer at once so browsers stop asking."""
    return Response(status_code=204)


@app.get("/healthz")
def healthz():
    """Health check used by Docker: the app is up and the database answers."""
    read(lambda con: con.execute("select 1 from alembic_version").fetchone())
    return {"ok": True}


def token_page(title, intro, action, button):
    """A page that posts a token from the URL fragment, so link scanners that open emails don't use it up."""
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<link rel="stylesheet" href="/static/style.css"></head><body class="auth"><main class="auth-card">
<a class="back" href="/">&larr; Back to the dashboard</a><h1>{html.escape(title)}</h1><p>{intro}</p>
<form method="post" action="{action}"><input type="hidden" name="token" id="token">
<button type="submit" class="primary">{html.escape(button)}</button></form>
<script src="/static/token.js"></script></main></body></html>""")


def message_page(title, body):
    """A short page with a title and an HTML body, styled like the sign-in pages."""
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<link rel="stylesheet" href="/static/style.css"></head><body class="auth"><main class="auth-card">
<a class="back" href="/">&larr; Back to the dashboard</a><h1>{html.escape(title)}</h1>{body}</main></body></html>""")


async def form_token(request):
    """The token field of a form post."""
    return urllib.parse.parse_qs((await request.body()).decode()).get("token", [""])[0]


# Sign-in ---------------------------------------------------------------------------------------------------------------

class EmailIn(BaseModel):
    email: str


_recent = {}


def throttle(request, limit=10, window=900):
    """Allow at most `limit` requests per client address in `window` seconds. Kept in memory, per process.

    Behind a reverse proxy the client address comes from X-Forwarded-For, which uvicorn only trusts from
    FORWARDED_ALLOW_IPS (see docker-compose.yml); otherwise every visitor would share the proxy's limit.
    """
    ip = request.client.host if request.client else "?"
    cutoff = time.time() - window
    if len(_recent) > 10000:
        for k in [k for k, v in _recent.items() if v[-1] < cutoff]:
            del _recent[k]
    hits = [t for t in _recent.get(ip, []) if t > cutoff]
    _recent[ip] = hits + [time.time()]
    if len(hits) >= limit:
        raise HTTPException(429, "Too many requests. Try again in 15 minutes.")


@app.post("/auth/request")
def auth_request(body: EmailIn, request: Request):
    """Email a sign-in link. The answer is the same whether or not the address has an account."""
    throttle(request)
    write(auth.request_link, body.email)
    return {"message": "If that address is registered, a one-time sign-in link is on its way."}


@app.get("/auth/confirm", response_class=HTMLResponse)
def auth_confirm_page():
    """Landing page for the emailed sign-in link."""
    return token_page("Sign in", "Continue to sign in to the Cooperative Nursery Dashboard.", "/auth/confirm", "Sign in")


@app.post("/auth/confirm")
async def auth_confirm(request: Request):
    """Use up the sign-in token and set the session cookie."""
    token = await form_token(request)

    def sign_in(con):
        u = auth.consume_token(con, token)
        return u and auth.create_session(con, u["id"])
    sid = write(sign_in)
    if not sid:
        return message_page("Link expired", '<p>This sign-in link has expired or was already used.</p>'
                                            '<p><a class="btn primary" href="/login">Get a new link</a></p>')
    response = Response(status_code=303, headers={"location": "/"})
    s = settings()
    response.set_cookie(COOKIE, sid, max_age=s.session_days * 86400, httponly=True, samesite="lax", secure=s.cookie_secure)
    return response


@app.post("/auth/logout")
def logout(request: Request):
    """End the session and clear the cookie."""
    write(auth.end_session, request.cookies.get(COOKIE))
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE)
    return response


@app.get("/api/me")
def me():
    """Who is signed in, for the front end."""
    u = user()
    return dict(user=u and dict(id=u["id"], email=u["email"], name=u["name"], role=u["role"], superadmin=u["superadmin"],
                                memberships=u["memberships"]),
                require_login=settings().require_login)


# Access requests -------------------------------------------------------------------------------------------------------

class FileIn(BaseModel):
    name: str
    data: str  # base64


class AccessIn(BaseModel):
    email: str
    name: str
    institution: str = ""
    nursery_id: str
    team_role: str
    message: str = ""
    files: list[FileIn] = []


@app.get("/access/options")
def access_options():
    """Nurseries and team roles for the access request form."""
    nurseries = read(lambda con: q(con, """select n.id, d.display_name name, d.acronym_display acronym from nurseries n
        join nursery_details d on d.nursery_id=n.id order by d.display_name"""))
    return dict(nurseries=nurseries, team_roles=TEAM_ROLES)


@app.post("/access/request")
def access_request(body: AccessIn, request: Request):
    """Store a team access request and email the confirmation link."""
    throttle(request)
    write(access.submit, body.email, body.name, body.institution, body.nursery_id, body.team_role, body.message,
          [(f.name, f.data) for f in body.files])
    return {"message": "Thanks. We sent a confirmation link to that address; open it to finish your request."}


@app.get("/access/verify", response_class=HTMLResponse)
def access_verify_page():
    """Landing page for the emailed confirmation link."""
    return token_page("Confirm your request", "Confirm that this is your email address to finish your request.",
                      "/access/verify", "Confirm")


@app.post("/access/verify")
async def access_verify(request: Request):
    """Confirm the requester's address. The request is then approved automatically or sent for review."""
    req = write(access.verify, await form_token(request))
    if not req:
        return message_page("Link already used", "<p>This confirmation link has already been used or isn't valid.</p>")
    if req["status"] == "approved":
        return message_page("You're all set", f"<p>Your email matches our records for the {html.escape(req['nursery'])}, "
                                              'so your access is ready.</p><p><a class="btn primary" href="/login">Sign in</a></p>')
    return message_page("Request received", f"<p>Thanks, {html.escape(req['name'])}. Your request for the "
                                            f"{html.escape(req['nursery'])} has been sent for review. We'll email you when it's decided.</p>")


@app.get("/api/access-requests")
def list_access_requests(status: str = "pending"):
    """Access requests the signed-in user may decide."""
    u = require()
    return read(access.listing, u, status)


@app.get("/api/access-requests/{request_id}/files/{file_id}")
def access_file(request_id: str, file_id: str):
    """A verification file, for the people who can decide the request. Images open in the browser; PDFs download."""
    u = require()
    f = write(access.file, u, request_id, file_id)
    disposition = "inline" if f["content_type"].startswith("image/") else "attachment"
    return Response(f["data"], media_type=f["content_type"], headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{urllib.parse.quote(f['filename'])}",
        "Cache-Control": "no-store"})


class DecisionIn(BaseModel):
    note: str = ""


@app.post("/api/access-requests/{request_id}/{action}")
def decide_access(request_id: str, action: str, body: DecisionIn):
    """Approve or deny an access request."""
    u = require()
    if action not in ("approve", "deny"):
        raise HTTPException(404)
    return write(access.decide, u, request_id, action == "approve", body.note)


# Directory ------------------------------------------------------------------------------------------------------------

@app.get("/api/summary")
def summary():
    """Header counts and the address for correction emails. Admins also get the number of items waiting for them."""
    u = user()
    out = read(directory.summary, u)
    out["corrections_email"] = settings().corrections_email
    if u and u["role"] == "admin":
        out["attention"] = read(lambda con: con.execute("""select (select count(*) from changes where status='pending' or needs_review=1)
            + (select count(*) from access_requests where status='pending')
            + (select count(*) from suggestions where status='open')""").fetchone()[0])
    return out


@app.get("/api/nurseries")
def nurseries():
    """Every nursery for the list view."""
    return read(directory.nurseries, user())


@app.get("/api/nurseries/{nid}")
def nursery(nid: str):
    """One nursery's page."""
    found = read(directory.nursery, user(), nid)
    if not found:
        raise HTTPException(404)
    return found


@app.get("/api/people")
def people():
    """Every person."""
    return read(directory.people, user())


@app.get("/api/people/{pid}")
def person(pid: str):
    """One person's page."""
    found = read(directory.person, user(), pid)
    if not found:
        raise HTTPException(404)
    return found


# Suggested corrections ------------------------------------------------------------------------------------------------

class SuggestionIn(BaseModel):
    nursery_id: str
    name: str
    email: str
    message: str


@app.post("/api/suggestions")
def suggest(body: SuggestionIn, request: Request):
    """Store a correction suggested from a nursery's page. Open to everyone, rate limited."""
    throttle(request)
    write(suggestions.submit, body.nursery_id, body.name, body.email, body.message)
    return {"message": "Thank you. Your correction was sent to the dashboard's maintainers."}


@app.get("/api/suggestions")
def list_suggestions(status: str = "open"):
    """Suggested corrections, for admins."""
    return read(suggestions.listing, require("admin"), status)


@app.post("/api/suggestions/{suggestion_id}/{action}")
def decide_suggestion(suggestion_id: str, action: str, body: DecisionIn):
    """Mark a suggestion resolved (the edit was made) or dismiss it."""
    status = {"resolve": "resolved", "dismiss": "dismissed"}.get(action)
    if not status:
        raise HTTPException(404)
    write(suggestions.decide, require("admin"), suggestion_id, status, body.note)
    return {"ok": True}


# Changes --------------------------------------------------------------------------------------------------------------

class ChangeIn(BaseModel):
    entity_type: str
    entity_id: str = ""
    field: str
    old_value: Any = None
    new_value: Any = None
    note: str = ""
    source: str = ""
    nursery_id: Optional[str] = None


MESSAGES = {"auto": "Saved.", "notify": "Saved. An admin will look it over.",
            "approve": "Sent for approval. It will show once it's approved."}


@app.get("/api/changes")
def list_changes(status: str = "", nursery_id: str = "", actor_role: str = "", needs_review: Optional[int] = None):
    """The change log, filtered, for admins and nursery teams."""
    u = require("admin", "member")
    return read(changes.listing, u, status or None, nursery_id or None, actor_role or None, needs_review)


@app.post("/api/changes")
def submit_change(body: ChangeIn):
    """Submit one edit, addition or confirmation. The policy decides whether it applies now or waits."""
    u = require()
    c = write(changes.submit, u, body.entity_type, body.entity_id, body.field, body.old_value, body.new_value,
              note=body.note, source=body.source, context_nursery=body.nursery_id)
    return dict(change=c, message=MESSAGES[c["policy"]])


@app.post("/api/changes/{change_id}/{action}")
def decide_change(change_id: str, action: str, body: DecisionIn):
    """Approve, reject, undo or acknowledge a change."""
    u = require()
    fn = {"approve": changes.approve, "reject": changes.reject, "undo": changes.undo,
          "ack": lambda con, a, cid, note="": changes.ack(con, a, cid)}.get(action)
    if not fn:
        raise HTTPException(404)
    return dict(ok=True, result=write(fn, u, change_id, note=body.note))


# Users ----------------------------------------------------------------------------------------------------------------

class UserIn(BaseModel):
    email: str
    name: str = ""
    role: str
    memberships: Optional[dict] = None


class UserUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    active: Optional[bool] = None


def guard_admin_accounts(u, role, target=None):
    """Only super admins create admins or change other admins' accounts."""
    if not u["superadmin"] and (role == "admin" or (target and target["role"] == "admin")):
        raise HTTPException(403, "Only a super admin can manage admin accounts.")


@app.get("/api/users")
def users():
    """Every account. Admins only."""
    require("admin")
    return read(auth.list_users)


@app.post("/api/users")
def save_user(body: UserIn):
    """Create or update an account by email. Super admins come from SUPERADMIN_EMAILS and can't be changed here."""
    u = require("admin")

    def apply(con):
        target = one(con, "select * from users where email=?", auth.norm_email(body.email))
        if target and target["email"] in settings().superadmins:
            raise ValueError("super admins are set by SUPERADMIN_EMAILS")
        guard_admin_accounts(u, body.role, target)
        return auth.save_user(con, body.email, body.name, body.role, u["id"], body.memberships)
    return {"id": write(apply)}


@app.post("/api/users/{user_id}")
def update_user(user_id: str, body: UserUpdate):
    """Rename an account, change its role, or activate or deactivate it."""
    u = require("admin")

    def apply(con):
        target = one(con, "select * from users where id=?", user_id)
        if not target:
            raise LookupError("no such user")
        if target["email"] in settings().superadmins and (body.role or body.active is not None):
            raise ValueError("super admins are set by SUPERADMIN_EMAILS")
        if target["id"] != u["id"]:
            guard_admin_accounts(u, body.role, target)
        if body.name is not None:
            con.execute("update users set name=? where id=?", (body.name.strip()[:200], user_id))
        if body.role:
            if body.role not in auth.ROLES:
                raise ValueError("unknown role")
            con.execute("update users set role=? where id=?", (body.role, user_id))
        if body.active is not None:
            auth.set_active(con, user_id, body.active)
    write(apply)
    return {"ok": True}


# Research review ------------------------------------------------------------------------------------------------------

@app.get("/api/review")
def review():
    """The research review items, for any signed-in user."""
    require()
    return read(directory.review_items)


@app.get("/api/review.csv")
def review_csv():
    """The research review as a CSV download."""
    rows = review()
    cols = ["category", "record_label", "field", "original_value", "researched_value", "source_url", "source_title",
            "source_date", "date_checked", "assessment", "role_period", "limitation", "next_action"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols + ["decisions"])
    for r in rows:
        w.writerow([cell(r[c]) for c in cols] + [cell("; ".join(f"{d['decision']} by {d['reviewer']} {d['created_at']}" for d in r["decisions"]))])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=research-review.csv"})


def cell(value):
    """A CSV value that Excel won't run as a formula: text starting with = + - or @ gets a leading apostrophe."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


class ReviewDecision(BaseModel):
    decision: str
    note: str = ""


@app.post("/api/review/{item_id}/decision")
def review_decision(item_id: str, body: ReviewDecision):
    """Record a reviewer's decision. Accepting or rejecting a proposal also updates the role it proposed;
    other decisions are kept as notes.
    """
    u = require("admin")
    decision = body.decision.strip().lower()
    if decision not in DECISIONS:
        raise HTTPException(422, "Decision must be one of: " + ", ".join(sorted(DECISIONS)))

    def record(con):
        item = one(con, "select * from review_items where id=?", item_id)
        if not item:
            raise LookupError("no such review item")
        t = now()
        if item["proposal_id"] and decision in ("accept", "reject"):
            p = one(con, "select * from proposals where id=?", item["proposal_id"])
            con.execute("insert into revisions values (?,?,?,?,?,?,?,?)",
                        (new_id(), p["id"], u["name"], decision, body.note, json.dumps(item["original_value"]),
                         p["proposed_value"] if decision == "accept" else None, t))
            con.execute("update proposals set status=? where id=?", ("accepted" if decision == "accept" else "rejected", p["id"]))
            appointment = json.loads(p["proposed_value"]).get("appointment_id")
            if appointment:
                con.execute("update appointments set evidence_status=?, basis=? where id=?",
                            ("human_accepted" if decision == "accept" else "rejected",
                             f"Reviewed by {u['name']} {t[:10]}: {decision}", appointment))
                if decision == "reject":
                    con.execute("update appointments set display_group='history' where id=?", (appointment,))
        else:
            con.execute("insert into review_notes values (?,?,?,?,?,?)", (new_id(), item_id, u["name"], decision, body.note, t))
        return t
    return {"recorded_at": write(record)}
