"""Sign-in links, sessions, super admins, account management and request guards."""
import sqlite3

import pytest
from conftest import OWNER, token_from

from nursery import db, mail, web
from nursery.cli import main


def test_public_can_browse_without_signing_in(client):
    c = client()
    assert c.get("/api/me").json()["user"] is None
    assert c.get("/").status_code == 200
    nurseries = c.get("/api/nurseries").json()
    assert len(nurseries) == 59 and any(p["email"] for n in nurseries for p in n["people"])


def test_sign_in_request_looks_the_same_for_unknown_addresses(client, mailbox):
    c = client()
    known = c.post("/auth/request", json={"email": OWNER})
    unknown = c.post("/auth/request", json={"email": "nobody@example.org"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
    assert [m["to"] for m in mailbox] == [OWNER]  # the super admin account was created on first use


def test_link_works_once_and_opening_it_does_not_use_it(client, mailbox):
    c = client()
    c.post("/auth/request", json={"email": OWNER})
    token = token_from(mailbox[0])
    assert c.get("/auth/confirm").status_code == 200  # opening the page (as link scanners do) uses nothing
    r = c.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert r.status_code == 303 and c.get("/api/me").json()["user"]["superadmin"] is True
    again = client().post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert again.status_code == 200 and "expired" in again.text


def test_tokens_are_stored_hashed_and_expire(client, mailbox, raw):
    client().post("/auth/request", json={"email": OWNER})
    token = token_from(mailbox[0])
    stored = raw.execute("select token_hash from login_tokens").fetchone()[0]
    assert token not in stored and len(stored) == 64
    raw.execute("update login_tokens set expires_at='2000-01-01T00:00:00+00:00'")
    raw.commit()
    assert "expired" in client().post("/auth/confirm", data={"token": token}).text


def test_sign_out_and_deactivation_end_sessions(client, raw):
    member = client("member@example.org", "member", {"nursery-10": "coordinator"})
    assert member.get("/api/me").json()["user"]["memberships"] == {"nursery-10": "coordinator"}
    assert member.post("/auth/logout").status_code == 200
    assert member.get("/api/me").json()["user"] is None

    member = client("member@example.org", "member")
    admin = client(OWNER)
    uid = raw.execute("select id from users where email='member@example.org'").fetchone()[0]
    assert admin.post(f"/api/users/{uid}", json={"active": False}).status_code == 200
    assert member.get("/api/me").json()["user"] is None


def test_only_super_admins_manage_admin_accounts(client, raw):
    owner = client(OWNER)
    assert owner.post("/api/users", json={"email": "admin2@example.org", "role": "admin"}).status_code == 200
    admin2 = client("admin2@example.org", "admin")
    assert admin2.post("/api/users", json={"email": "admin3@example.org", "role": "admin"}).status_code == 403
    assert admin2.post("/api/users", json={"email": OWNER, "role": "member"}).status_code == 422
    assert admin2.post("/api/users", json={"email": "team@example.org", "role": "member",
                                           "memberships": {"nursery-10": "cooperator"}}).status_code == 200
    owner_id = raw.execute("select id from users where email=?", (OWNER,)).fetchone()[0]
    assert owner.post(f"/api/users/{owner_id}", json={"role": "viewer"}).status_code == 422
    assert owner.post(f"/api/users/{owner_id}", json={"name": "Galiba Anjum"}).status_code == 200
    assert owner.get("/api/me").json()["user"]["name"] == "Galiba Anjum"
    admin2_id = raw.execute("select id from users where email='admin2@example.org'").fetchone()[0]
    other = client("admin4@example.org", "admin")
    assert other.post(f"/api/users/{admin2_id}", json={"active": False}).status_code == 403


def test_cross_site_and_non_json_writes_are_refused(client):
    c = client(OWNER)
    assert c.post("/api/changes", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/changes", content="x", headers={"content-type": "text/plain"}).status_code == 415


def test_require_login_closes_everything_but_sign_in(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_LOGIN", "1")
    c = client()
    assert c.get("/api/nurseries").status_code == 401
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"
    for path in ("/login", "/request-access", "/access/options", "/healthz"):
        assert c.get(path).status_code == 200, path
    assert client(OWNER).get("/api/nurseries").status_code == 200


def test_pages_and_assets(client):
    c = client()
    assert "Welcome to The Cooperative Nursery Dashboard" in c.get("/").text
    login = c.get("/login").text
    assert "If you are a registered admin, please sign in with your email address, you will get a one-time link to set up." in login
    assert 'href="./"' in login
    r = c.get("/static/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    page = c.get("/")
    assert "default-src 'self'" in page.headers["content-security-policy"] and page.headers["x-frame-options"] == "DENY"


def test_database_holds_no_session_secrets(client, database):
    c = client(OWNER)
    sid = c.cookies.get("nursery_session")
    con = sqlite3.connect(database)
    assert sid and not con.execute("select 1 from sessions where id_hash=?", (sid,)).fetchone()


def test_test_email_explains_missing_smtp_settings(database):
    with pytest.raises(SystemExit) as e:
        main(["test-email", "someone@example.org"])
    assert "SMTP_HOST isn't set" in str(e.value)


def test_email_subjects_are_one_line(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setenv("SMTP_HOST", "smtp.example.org")
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    mail.deliver("a@example.org", "Access request: Pat\r\nBcc: x@example.org", "body")
    assert sent[0]["Subject"] == "Access request: Pat Bcc: x@example.org" and sent[0]["Bcc"] is None
    assert sent[0]["Reply-To"] == "ga324@cornell.edu"  # replies reach a person, not the sending account


def test_review_csv_cells_cannot_be_formulas():
    assert web.cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert web.cell("@SUM(A1)") == "'@SUM(A1)" and web.cell("plain") == "plain" and web.cell(None) == ""


def test_backup_and_restore_round_trip(database, tmp_path, raw):
    copy = db.backup(tmp_path / "backups" / "app-1.sqlite")
    raw.execute("delete from nursery_events")
    raw.commit()
    db.restore(copy)
    assert raw.execute("select count(*) from nursery_events").fetchone()[0] > 0
    with pytest.raises(RuntimeError):
        db.restore(tmp_path / "missing.sqlite")


def test_backup_command_keeps_the_newest(database, tmp_path):
    folder = tmp_path / "b"
    folder.mkdir()
    for i in range(3):
        (folder / f"app-2000010{i}T000000Z.sqlite").write_text("")
    main(["backup", str(folder), "--keep", "2"])
    kept = sorted(p.name for p in folder.glob("app-*.sqlite"))
    assert len(kept) == 2 and kept[0] == "app-20000102T000000Z.sqlite"


def test_correction_address_comes_from_the_setting(client, monkeypatch):
    assert client().get("/api/summary").json()["corrections_email"] == "ga324@cornell.edu"
    monkeypatch.setenv("CORRECTIONS_EMAIL", "t3-directory@example.org")
    assert client().get("/api/summary").json()["corrections_email"] == "t3-directory@example.org"
    monkeypatch.setenv("CORRECTIONS_EMAIL", "")
    assert client().get("/api/summary").json()["corrections_email"] == ""
