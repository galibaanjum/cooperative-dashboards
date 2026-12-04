"""Test fixtures. Every test gets its own copy of a database loaded from data/directory.json, and email is captured
instead of printed or sent."""
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nursery import auth, db, mail, web
from nursery.config import SNAPSHOT
from nursery.snapshot import load

OWNER = "owner@example.org"  # the super admin in tests
NRPN = "nursery-10"          # Northern Regional Performance Nursery; Jeff Boehm is its registry coordinator
OTHER = "nursery-11"


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    path = tmp_path_factory.mktemp("seed") / "seed.sqlite"
    db.migrate(path)
    load(SNAPSHOT, path)
    return path


@pytest.fixture
def database(seeded, tmp_path, monkeypatch):
    path = tmp_path / "app.sqlite"
    shutil.copyfile(seeded, path)
    for k, v in dict(DATABASE_PATH=str(path), SUPERADMIN_EMAILS=OWNER, REQUIRE_LOGIN="0", BASE_URL="http://testserver").items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    web._recent.clear()
    return path


@pytest.fixture
def raw(database):
    con = sqlite3.connect(database)
    con.row_factory = sqlite3.Row
    yield con
    con.close()


@pytest.fixture
def mailbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append(dict(to=to, subject=subject, body=body)))
    return sent


def sign_in(client, email, role="admin", memberships=None, name="Test user"):
    with db.connect(write=True) as con:
        auth.ensure_superadmins(con)
        user = db.one(con, "select id from users where email=?", email)
        uid = user["id"] if user and email == OWNER else auth.save_user(con, email, name, role, "test", memberships)
        token = auth.issue_token(con, uid)
        con.commit()
    r = client.post("/auth/confirm", data={"token": token}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return client


@pytest.fixture
def client(database):
    """client() is an anonymous visitor; client(email, role, memberships) is signed in as that user."""
    def make(email=None, role="admin", memberships=None, name="Test user"):
        c = TestClient(web.app)
        return sign_in(c, email, role, memberships, name) if email else c
    return make


def token_from(message, marker="#token="):
    return message["body"].split(marker, 1)[1].split()[0]
